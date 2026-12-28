"""Caption a folder of photos through a running lens server, then bake them.

The folder is the gallery input: a local directory, a NAS share, or a USB
drive mounted into the container. Bytes are uploaded to ``POST /caption``
(the folder endpoint only returns the final string, and the explain view
needs the raw tags and prose). Nothing is written back next to the originals.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from lightbox_bake.index import (
    BakeStats,
    finish_gallery,
    read_photos,
    render_photo,
    renditions_present,
    write_gallery,
)
from lightbox_bake.sources import SourceRecord, backends_record, lens_version_record, monochrome_record, refine_record

# Same set lens's filesystem connector walks, plus ``.tif`` (common on cameras;
# the upload endpoint captions bytes, so the suffix only decides what we send).
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif"}

# Sent with every request and stored on the caption so explain recomposes
# with the same profile the server was asked to use.
_PROFILE = {"target_style": "photo", "target_category": "identity", "target_backend": "sdxl"}
_CAPTION_FIELDS = ("final_caption", "caption_variants", "selected_category", "raw_tags", "raw_prose", "backend_name")

_READY_TIMEOUT_S = 180
_CAPTION_TIMEOUT_S = 900
_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}


class LensError(Exception):
    """Lens responded, but not with a caption for this image."""


class _SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow redirects only within the same http(s) host and port (or http:80 -> https:443 on the same host)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        orig = urlparse(req.full_url)
        dest = urlparse(newurl)
        if dest.scheme not in ("http", "https"):
            raise urllib.error.URLError(f"refused redirect to non-http URL: {newurl}")
        try:
            orig_port = orig.port
            dest_port = dest.port
        except ValueError as exc:
            raise urllib.error.URLError(f"refused redirect with invalid port: {newurl}") from exc
        if orig_port is None:
            orig_port = 443 if orig.scheme == "https" else 80
        if dest_port is None:
            dest_port = 443 if dest.scheme == "https" else 80
        same_host = (dest.hostname or "").lower() == (orig.hostname or "").lower()
        same_scheme_and_port = (orig.scheme == dest.scheme and dest_port == orig_port) or (
            orig.scheme == "http" and dest.scheme == "https" and orig_port == 80 and dest_port == 443
        )
        if not same_host or not same_scheme_and_port:
            raise urllib.error.URLError(f"refused redirect to another host or port: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _http_only_opener() -> urllib.request.OpenerDirector:
    """An opener with only the http(s) handlers and same-host redirect checking.

    The default opener also opens ``file://``, ``ftp://`` and ``data:`` URLs, and follows redirects to any
    scheme or host. ``_lens_endpoint`` checks the URL we start from; ``_SameHostRedirectHandler`` keeps
    redirects on the same host and port (preventing SSRF to link-local/metadata or other internal services).
    """
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.ProxyHandler(),
        urllib.request.HTTPHandler(),
        urllib.request.HTTPSHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        _SameHostRedirectHandler(),
        urllib.request.HTTPErrorProcessor(),
        urllib.request.UnknownHandler(),  # without it, an unhandled scheme returns None rather than raising
    ):
        opener.add_handler(handler)
    return opener


_OPENER = _http_only_opener()


def iter_images(root: Path, *, recursive: bool = True) -> list[Path]:
    """Image files under *root*, skipping dotfiles, dot-directories, and symlinks leaving *root*."""
    if not root.is_dir():
        raise SystemExit(f"photo folder is not a directory: {root}")
    root_resolved = root.resolve()
    paths = root.rglob("*") if recursive else root.iterdir()
    found: list[Path] = []
    for path in paths:
        if not path.is_file():
            continue
        try:
            resolved = path.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if not resolved.is_relative_to(root_resolved):
            continue
        rel = path.relative_to(root)
        resolved_rel = resolved.relative_to(root_resolved)
        if any(part.startswith(".") for part in rel.parts) or any(part.startswith(".") for part in resolved_rel.parts):
            continue
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        found.append(path)
    return sorted(found, key=lambda p: p.relative_to(root).as_posix())


def caption_record(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep the CaptionResult fields the index stores, plus the profile we requested."""
    final = payload.get("final_caption")
    if not isinstance(final, str):
        raise ValueError("lens response has no final_caption")
    raw_variants = payload.get("caption_variants") or {}
    variants = (
        {str(key): value for key, value in raw_variants.items() if isinstance(value, str)}
        if isinstance(raw_variants, dict)
        else {}
    )
    record = {
        "final_caption": final,
        "caption_variants": variants,
        "selected_category": str(payload.get("selected_category") or "identity"),
        "raw_tags": str(payload.get("raw_tags") or ""),
        "raw_prose": str(payload.get("raw_prose") or ""),
        "backend_name": str(payload.get("backend_name") or ""),
        "profile": dict(_PROFILE),
        "version": 1,
    }
    refine = refine_record(payload)
    if refine is not None:
        record["refine"] = refine
    backends = backends_record(payload)
    if backends is not None:
        record["backends"] = backends
    if monochrome_record(payload):
        record["monochrome"] = True
    if (lens_version := lens_version_record(payload)) is not None:
        record["lens_version"] = lens_version
    return record


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _cache_file(cache: Path, sha256: str) -> Path:
    """Cache file for one image. A non-default caption profile gets its own file, so hybrid hits are not reused."""
    profile = os.environ.get("CAPTION_CACHE_KEY", "").strip()
    if not profile:
        return cache / f"{sha256}.json"
    # The readable prefix is lossy ("a/b" and "a:b" both read "a_b"), so a hash of the raw key keeps them apart.
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in profile)[:40].strip("._")
    digest = hashlib.sha256(profile.encode("utf-8", "surrogatepass")).hexdigest()[:16]
    return cache / f"{sha256}.{safe or 'profile'}-{digest}.json"


def _stored_cache_file(cache: Path, sha256: str) -> Path:
    """The cache file to read for one image, moving one 0.1.0 wrote (``<sha256>.<key>.json``) to the current name.

    Without that, upgrading would re-caption every photo of a gallery that sets ``CAPTION_CACHE_KEY``. The old name
    keeps no hash of the key, so keys that read the same share it: the first one to read the file takes it.
    """
    current = _cache_file(cache, sha256)
    profile = os.environ.get("CAPTION_CACHE_KEY", "").strip()
    if current.is_file() or not profile:
        return current
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in profile)[:120].strip("._")
    legacy = cache / f"{sha256}.{safe or 'profile'}.json"
    if not legacy.is_file():
        return current
    try:
        legacy.replace(current)
    except OSError:  # a cache this user cannot write is still worth reading
        return legacy
    return current


def _read_cache(cache: Path | None, sha256: str, *, lens_backend: str | None = None) -> dict[str, Any] | None:
    """The cached caption for one image, or ``None``.

    With *lens_backend*, a caption recorded under another backend is a miss. One a person chose, or one that
    records no backend (written before 0.6, or while lens did not say), is still used.
    """
    if cache is None:
        return None
    try:
        payload = json.loads(_stored_cache_file(cache, sha256).read_text(encoding="utf-8"))
    except (OSError, ValueError):  # ValueError covers JSONDecodeError and UnicodeDecodeError
        return None
    if not isinstance(payload, dict):
        return None
    recorded = payload.get("lens_backend")
    if lens_backend and recorded and recorded != lens_backend and payload.get("caption_chosen") is not True:
        return None
    try:
        return caption_record(payload)
    except ValueError:
        return None


def _has_chosen_caption(path: Path) -> bool:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(payload, dict) and payload.get("caption_chosen") is True


def prune_cache(cache: Path | None, keep: set[str]) -> int:
    """Delete caption files whose sha256 is not in *keep*, keeping user-chosen captions. Returns how many were removed."""
    if cache is None or not cache.is_dir():
        return 0
    removed = 0
    for path in cache.iterdir():
        if not path.is_file() or not path.name.endswith(".json"):
            continue
        if path.name.split(".", 1)[0] not in keep:
            if _has_chosen_caption(path):
                continue
            path.unlink()
            removed += 1
    return removed


def purge_store(root: Path) -> None:
    """Remove a baked gallery and its caption cache. Recreates the two directories empty.

    ``data/`` holds ``index.json``, renditions, and sidecars. ``cache/`` holds caption JSON.
    The photo folder and lens's downloaded models live elsewhere and are not touched.
    """
    for name in ("data", "cache"):
        target = root / name
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True, exist_ok=True)


def remember_caption_choice(cache: Path, sha256: str, *, final_caption: str, selected_category: str) -> bool:
    """Keep a chosen final caption in the cache file, when that file already exists."""
    path = _stored_cache_file(cache, sha256)
    if not path.is_file():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(payload, dict):
        return False
    payload["final_caption"] = final_caption
    payload["selected_category"] = selected_category
    payload["caption_chosen"] = True
    _replace_json(path, payload)
    return True


def _replace_json(dest: Path, payload: dict[str, Any]) -> None:
    """Write *payload* to *dest* through a temp file of its own, so two writers of one hash never share a temp file.

    The temp name ends in ``.tmp``, so :func:`prune_cache` never mistakes a leftover one for a caption.
    Using ``os.open`` with ``0o666`` preserves the normal process umask instead of ``mkstemp``'s ``0o600``.
    """
    for _ in range(10):
        tmp = dest.parent / f".{dest.name}.{uuid.uuid4().hex}.tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            break
        except FileExistsError:
            continue
    else:
        raise FileExistsError(f"could not create a unique temp file for {dest}")
    try:
        # backslashreplace: a lone surrogate is written as its JSON escape (see index._atomic_json).
        with os.fdopen(fd, "w", encoding="utf-8", errors="backslashreplace") as handle:
            json.dump(payload, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _write_cache(cache: Path | None, sha256: str, caption: dict[str, Any], *, lens_backend: str | None = None) -> None:
    if cache is None:
        return
    cache.mkdir(parents=True, exist_ok=True)
    dest = _cache_file(cache, sha256)
    stored = {k: caption[k] for k in _CAPTION_FIELDS}
    if isinstance(caption.get("refine"), dict):
        stored["refine"] = caption["refine"]
    if isinstance(caption.get("backends"), dict):
        stored["backends"] = caption["backends"]
    if caption.get("monochrome") is True:
        stored["monochrome"] = True
    if caption.get("lens_version"):
        stored["lens_version"] = caption["lens_version"]
    if lens_backend:
        stored["lens_backend"] = lens_backend
    _replace_json(dest, stored)


def _lens_endpoint(lens_url: str, path: str) -> str:
    """``lens_url`` + ``path``, refusing non-http(s) URLs, missing hosts, or query/fragment components."""
    parsed = urlparse(lens_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise LensError(f"the lens URL must start with http:// or https://, not {lens_url!r}")
    if parsed.query or parsed.fragment or "?" in lens_url or "#" in lens_url:
        raise LensError(f"the lens URL must not include a query or fragment: {lens_url!r}")
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}{path}"


def wait_until_ready(lens_url: str, *, timeout_s: float = _READY_TIMEOUT_S) -> str | None:
    """Block until ``GET /health`` succeeds, and return the version lens reports there, if any.

    The first caption is what loads the model.

    Stops at once when lens says its write routes need a token and there is none to send: every upload would fail.
    """
    try:
        health = _lens_endpoint(lens_url, "/health")
    except LensError as exc:
        raise SystemExit(str(exc)) from exc
    deadline = time.monotonic() + timeout_s
    last = "no response"
    while time.monotonic() < deadline:
        try:
            with _OPENER.open(health, timeout=5) as response:
                if response.status == 200:
                    body = _health_body(response)
                    if body.get("api_token_required") is True and not lens_auth_headers(lens_url):
                        raise SystemExit(
                            f"lens at {lens_url} needs its service token: set ARGUS_LENS_API_TOKEN (or LENS_API_TOKEN) for lens and for "
                            "the bake (over plain http, list the lens host:port in ARGUS_PLAIN_HTTP_KEY_HOSTS)"
                        )
                    return lens_version_record({"lens_version": body.get("version")})
                last = f"HTTP {response.status}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = str(exc)
        time.sleep(2)
    raise SystemExit(f"lens at {lens_url} did not become ready ({last})")


def _health_body(health: Any) -> dict[str, Any]:
    """The ``/health`` body, or ``{}`` when it isn't a JSON object."""
    try:
        body = json.load(health)
    except (ValueError, http.client.HTTPException):
        return {}
    return body if isinstance(body, dict) else {}


def lens_default_backend(lens_url: str) -> str | None:
    """The backend lens captions with, from one ``GET /health``; ``None`` when lens is down or does not say."""
    try:
        with _OPENER.open(_lens_endpoint(lens_url, "/health"), timeout=5) as response:
            backend = _health_body(response).get("backend")
    except (LensError, OSError, http.client.HTTPException):
        return None
    return backend if isinstance(backend, str) and backend else None


def _header_filename(name: str) -> str:
    """*name* made safe for a quoted ``filename=""`` parameter.

    Quotes, backslashes and control characters (CR/LF included) could end the parameter or the header, and
    undecodable bytes from the folder scan (surrogate escapes) cannot be sent as UTF-8; all become ``_``.
    """
    safe = "".join(ch if ch.isprintable() and ch not in '"\\' else "_" for ch in name).strip()
    return safe or "image"


def _multipart(filename: str, content: bytes, mime: str) -> tuple[bytes, str]:
    filename = _header_filename(filename)
    boundary = "----lightbox-" + uuid.uuid4().hex
    while boundary.encode() in content:
        boundary = "----lightbox-" + uuid.uuid4().hex
    fields = "".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
        for key, value in _PROFILE.items()
    )
    head = (
        f'{fields}--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode()
    body = head + content + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def lens_auth_headers(lens_url: str) -> dict[str, str]:
    """The ``Authorization`` header for lens's write routes, or ``{}`` (argus-cortex ADR-0012, ADR-0015).

    Cortex's ``peer_auth_headers`` reads ``ARGUS_LENS_API_TOKEN``, then the old ``LENS_API_TOKEN`` (the order lens 0.20
    uses), each from the environment and then the suite file, and keeps the token back over plain ``http://`` to a host that is neither loopback nor in
    ``ARGUS_PLAIN_HTTP_KEY_HOSTS``. Cortex before 0.20 has no ``peer_auth_headers``. Only lens releases that predate
    service tokens install it, so nothing is sent then.
    """
    try:
        from argus_cortex.peers import peer_auth_headers
    except ImportError:
        return {}
    return peer_auth_headers("lens", lens_url, "ARGUS_LENS_API_TOKEN", "LENS_API_TOKEN")


def caption_file(lens_url: str, path: Path, data: bytes) -> dict[str, Any]:
    """Upload one image to ``POST /caption`` and return the index caption record."""
    body, content_type = _multipart(path.name, data, _MIME.get(path.suffix.lower(), "application/octet-stream"))
    request = urllib.request.Request(
        _lens_endpoint(lens_url, "/caption"),
        data=body,
        headers={"Content-Type": content_type},
        method="POST",
    )
    # Unredirected: urllib copies ordinary headers onto a redirect, wherever it points; the token goes to lens only.
    for name, value in lens_auth_headers(lens_url).items():
        request.add_unredirected_header(name, value)
    try:
        with _OPENER.open(request, timeout=_CAPTION_TIMEOUT_S) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        if exc.code in (401, 503):
            detail += " (lens may want its service token: set ARGUS_LENS_API_TOKEN (or LENS_API_TOKEN) for lens and for the bake)"
        raise LensError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise LensError(f"could not reach lens: {exc.reason}") from exc
    except OSError as exc:  # TimeoutError, connection reset while reading the body
        raise LensError(f"lens connection failed: {exc}") from exc
    except ValueError as exc:  # a 200 that is not JSON (a proxy error page)
        raise LensError(f"lens response was not JSON: {exc}") from exc
    except http.client.HTTPException as exc:  # a malformed status line, or a body cut short (IncompleteRead)
        raise LensError(f"lens sent a broken HTTP response: {exc!r}") from exc
    if not isinstance(payload, dict):
        raise LensError("lens response was not a JSON object")
    return caption_record(payload)


def _record(path: Path, sha256: str, caption: dict[str, Any]) -> SourceRecord:
    def load(path: Path = path) -> bytes | None:
        try:
            return path.read_bytes()
        except OSError:
            return None

    # The absolute path stays out of the published index. build_index keeps
    # provenance and the content hash, and renditions are re-encoded.
    return SourceRecord(
        uri=path.name,
        sha256=sha256,
        caption=caption,
        load_bytes=load,
        provenance={"source": "local folder", "title": path.stem.replace("-", " ").replace("_", " ")},
    )


def stream_folder(
    root: Path,
    lens_url: str,
    out: Path,
    *,
    cache: Path | None = None,
    limit: int | None = None,
    recursive: bool = True,
    recaption: bool = False,
) -> BakeStats:
    """Caption *root* and publish the gallery as each photo becomes ready.

    ``index.json`` is written before the first lens call, with ``queue`` set to
    how many images are not in the gallery yet. Cached captions are published
    in one batch. Each new caption is added on its own. ``status.json`` carries
    the queue and the count so the page can wait for a click before fetching
    the photo list again.
    """
    if limit is not None and limit < 1:
        raise SystemExit("--limit must be a positive number")
    images = iter_images(root, recursive=recursive)
    if limit is not None:
        images = images[:limit]
    if not images:
        suffixes = ", ".join(sorted(IMAGE_SUFFIXES))
        raise SystemExit(f"no captionable images under {root} (looking for {suffixes}; dot-folders are skipped)")

    stats = BakeStats()
    photos: list[dict] = []
    seen: set[str] = set()
    pending: list[tuple[Path, str]] = []
    cached: list[tuple[Path, str, dict[str, Any]]] = []
    kept_sha: set[str] = set()
    unhashed = False  # a file that could not be read now; its cached caption must survive the prune
    existing = read_photos(out)
    prior = {} if recaption else {str(photo["id"]): photo for photo in existing}

    # Without a profile name in the cache file's name, the entry records lens's backend and is checked against it.
    unkeyed = cache is not None and not os.environ.get("CAPTION_CACHE_KEY", "").strip()
    lens_backend = lens_default_backend(lens_url) if unkeyed else None
    # True once this run has replaced a gallery that was already published. finish_gallery must not
    # seal that file if lens never becomes ready: it would prune renditions and zero the queue.
    overwrote_existing = False

    def published_photos() -> list[dict]:
        """Rebakes from this run, plus prior entries it did not successfully replace.

        A caption or render failure, a file past ``--limit``, and a photo still waiting on lens are
        not rebakes. Their previous entry stays while its renditions are on disk and recaption is
        off (``prior`` is empty when recaption is on). A full walk that never saw an id dropped that
        file; do not resurrect it.
        """
        baked_ids = {str(photo["id"]) for photo in photos}
        incomplete = limit is not None or unhashed
        kept = [
            entry
            for photo_id, entry in prior.items()
            if photo_id not in baked_ids and (photo_id in seen or incomplete) and renditions_present(out, entry)
        ]
        return [*photos, *kept]

    def publish(queue: int) -> None:
        nonlocal overwrote_existing
        # Never replace a published gallery before this run has a photo of its own to show.
        if stats.baked or not existing:
            write_gallery(out, published_photos(), source="folder", queue=queue)
            if existing:
                overwrote_existing = True

    # Open the gallery before hashing when none is published yet, so a large folder is not a blank port.
    publish(len(images))
    for path in images:
        rel = path.relative_to(root).as_posix()
        try:
            sha256 = file_sha256(path)
        except OSError as exc:
            unhashed = True
            stats.skipped.append(f"{rel}: {exc}")
            print(f"  skipped {rel}: {exc}", file=sys.stderr)
            continue
        kept_sha.add(sha256)
        photo_id = sha256[:16]
        if photo_id in seen:
            stats.skipped.append(f"{rel}: duplicate of {photo_id}")
            print(f"  skipped {rel}: duplicate of {photo_id}", file=sys.stderr)
            continue
        seen.add(photo_id)
        hit = None if recaption else _read_cache(cache, sha256, lens_backend=lens_backend)
        if hit is None:
            pending.append((path, sha256))
            continue
        print(f"cached {rel}", flush=True)
        cached.append((path, sha256, hit))

    for path, sha256, hit in cached:
        _add_photo(_record(path, sha256, hit), out, photos, stats)
    publish(len(pending))

    if pending:
        print(f"captioning {len(pending)} image(s) via {lens_url} ({stats.baked} cached)", flush=True)
        try:
            lens_version = wait_until_ready(lens_url)
        except BaseException:
            # Only seal the gallery if index.json is still the previous complete one (or this run
            # had nothing published to preserve). A partial publish already merged priors; finishing
            # here would mark that in-progress index done and prune anything it does not name.
            if (out / "index.json").is_file() and not overwrote_existing:
                finish_gallery(out, source="folder")
            raise
        if unkeyed and lens_backend is None:  # lens may have been starting when it was first asked
            lens_backend = lens_default_backend(lens_url)
        for waiting, (path, sha256) in zip(range(len(pending) - 1, -1, -1), pending, strict=True):
            rel = path.relative_to(root).as_posix()
            print(f"captioning {rel}", flush=True)
            try:
                caption = caption_file(lens_url, path, path.read_bytes())
            except (OSError, LensError, ValueError, json.JSONDecodeError) as exc:
                stats.skipped.append(f"{rel}: {exc}")
                print(f"  skipped {rel}: {exc}", file=sys.stderr)
                publish(waiting)
                continue
            if lens_version:
                caption["lens_version"] = lens_version
            try:
                _write_cache(cache, sha256, caption, lens_backend=lens_backend)
            except OSError as exc:
                print(f"  warning: could not cache {rel}: {exc}", file=sys.stderr)
            _add_photo(_record(path, sha256, caption), out, photos, stats)
            publish(waiting)
    elif stats.baked:
        print(f"{stats.baked} cached caption(s); lens was not called", flush=True)

    if stats.baked == 0 and existing:
        # Nothing baked (every caption failed): leave the published gallery and its renditions in place.
        stats.skipped.append(f"{out}: nothing baked; the existing gallery was left in place")
        return stats
    finish_gallery(out, source="folder")
    # A capped walk, or one that could not read every file, must not throw away captions for files it never hashed.
    if limit is None and not unhashed:
        removed = prune_cache(cache, kept_sha)
        if removed:
            print(f"dropped {removed} cached caption(s) that are not in this folder", flush=True)
    return stats


def _add_photo(record: SourceRecord, out: Path, photos: list[dict], stats: BakeStats) -> bool:
    """Render *record* onto *photos*. False means it was skipped and already recorded."""
    photo, reason = render_photo(record, out)
    if photo is None:
        stats.skipped.append(reason or f"{record.uri}: skipped")
        print(f"  skipped {reason}", file=sys.stderr)
        return False
    stats.drifted += bool(photo["explain"]["drift"])
    stats.baked += 1
    photos.append(photo)
    return True
