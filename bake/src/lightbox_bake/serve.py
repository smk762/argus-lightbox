"""Serve the static gallery with a baked data directory mounted over ``/data``.

The Next export and the bake output live in different directories so a folder
bake can replace the committed fixture without rebuilding the HTML.
"""

from __future__ import annotations

import argparse
import html
import ipaddress
import json
import mimetypes
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from lightbox_bake.folder import remember_caption_choice
from lightbox_bake.index import CaptionChoiceError, choose_final_caption

mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("application/javascript", ".js")


def _url_path(target: str) -> str | None:
    """The path of a request target, or ``None`` when ``urlsplit`` refuses it (an unclosed ``[`` in the host)."""
    try:
        return urlsplit(target).path
    except ValueError:
        return None


def _under(root: Path, rel: str) -> Path | None:
    """Resolve *rel* inside *root*, or ``None`` when it escapes or is missing."""
    try:
        return _contained_file(root, rel)
    except (OSError, ValueError, RuntimeError):
        # Missing, or a name the filesystem will not look up: a NUL in it, too long, a link that loops.
        return None


def _settled(path: Path) -> Path:
    """*path* resolved until it stops changing, so no link is left in it. Raises ``OSError`` when it never does.

    The containment check that follows compares this path with the root, so it has to be the file's real one.
    """
    for _ in range(8):
        resolved = path.resolve(strict=True)
        if resolved == path:
            return resolved
        path = resolved
    raise OSError(f"{path} does not settle")


def _contained_file(root: Path, rel: str) -> Path | None:
    if rel.endswith("/"):
        rel = rel + "index.html"
    root_resolved = _settled(root)
    candidate = _settled(root / rel)
    if candidate != root_resolved and root_resolved not in candidate.parents:
        return None
    if candidate.is_dir():
        # index.html may itself be a symlink, so check containment again after resolving it.
        candidate = _settled(candidate / "index.html")
        if root_resolved not in candidate.parents:
            return None
    return candidate if candidate.is_file() else None


def _resolve(html_root: Path, data_root: Path, url_path: str) -> Path | None:
    path = _url_path(url_path)
    if path is None:
        return None
    rel = unquote(path).lstrip("/")
    if rel == "data" or rel.startswith("data/"):
        inner = rel[len("data") :].lstrip("/")
        return _under(data_root, inner)
    return _under(html_root, rel or "index.html")


_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Lightbox</title>
{refresh}
<style>
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center;
         background: #10141c; color: #ece7df; font-family: sans-serif; }}
  main {{ max-width: 36rem; padding: 2rem; }}
  p {{ color: #b7b1a6; line-height: 1.5; }}
</style>
</head>
<body>
<main>
  <h1>Lightbox</h1>
  <p>{message}</p>
</main>
</body>
</html>
"""


def _status_page(data_root: Path) -> bytes:
    """A page shown until the bake has written ``index.json``."""
    error = data_root / "error.txt"
    error_text: str | None = None
    try:
        if error.is_file():
            error_text = error.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        error_text = None
    if error_text is not None:
        # The error text can quote filenames and lens responses; it is shown as text, never markup.
        message = html.escape(error_text or "Captioning failed.")
        refresh = ""
    else:
        message = "Captioning photos. This page refreshes on its own, and the gallery opens here when that finishes."
        refresh = '<meta http-equiv="refresh" content="3">'
    return _PAGE.format(refresh=refresh, message=message).encode()


def _host_name(value: str | None) -> str | None:
    """Lowercase hostname from a ``Host`` header value, or ``None`` if malformed."""
    if not value:
        return None
    try:
        parsed = urlsplit(f"//{value.strip()}")
        _ = parsed.port
    except ValueError:
        return None
    return (parsed.hostname or "").lower() or None


_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
TRUSTED_HOSTS_ENV = "LIGHTBOX_TRUSTED_HOSTS"


def trusted_hosts(value: str | None) -> frozenset[str]:
    """Host names (no port) from a comma-separated setting."""
    return frozenset(name.strip().lower() for name in (value or "").split(",") if name.strip())


def _is_ip(host: str) -> bool:
    """Whether *host* is an IP address. DNS rebinding needs a name, so an address is always safe to answer."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def make_handler(
    html_root: Path,
    data_root: Path,
    cache_root: Path | None = None,
    *,
    allowed_hosts: frozenset[str] | None = None,
) -> type[BaseHTTPRequestHandler]:
    """Build a request handler closed over the two roots."""
    extra_hosts = frozenset(h.lower() for h in (allowed_hosts or frozenset()))
    hosts_allow = _LOOPBACK_HOSTS | extra_hosts

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, mime: str, body: bytes, *, cache: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            if cache:
                self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def _host_allowed(self) -> bool:
            """Reject unexpected ``Host`` headers to block DNS rebinding.

            An IP address passes, so the gallery opens from the LAN; a name passes only when it is
            ``localhost``, the bound host or listed in ``LIGHTBOX_TRUSTED_HOSTS``."""
            raw_host = self.headers.get("Host")
            if raw_host is None:
                # HTTP/1.0 clients (and raw socket tests) may omit Host; browsers always send it.
                return self.request_version == "HTTP/1.0"
            host = _host_name(raw_host)
            if host is None:
                return False
            if host in hosts_allow or _is_ip(host):
                return True
            bound = self.server.server_address[0] if getattr(self, "server", None) is not None else None
            return bool(bound and bound not in ("", "0.0.0.0", "::") and host == bound.lower())

        def do_GET(self) -> None:
            if not self._host_allowed():
                self._send(421, "text/plain; charset=utf-8", b"misdirected request\n")
                return
            url_path = _url_path(self.path)
            if url_path is None:
                self._send(404, "text/plain; charset=utf-8", b"not found\n")
                return
            if url_path == "/health":
                # Up as soon as the port is open, before the bake has written index.json.
                self._json(200, {"ok": True, "ready": (data_root / "index.json").is_file()})
                return
            # index.json appears once the folder has been counted. Until then
            # the port is already open, so a browser gets a status page instead
            # of a connection reset.
            if not (data_root / "index.json").is_file():
                if unquote(url_path) in ("/", "/index.html"):
                    self._send(200, "text/html; charset=utf-8", _status_page(data_root))
                    return
                self._send(404, "text/plain; charset=utf-8", b"not found\n")
                return
            path = _resolve(html_root, data_root, self.path)
            if path is None:
                self._send(404, "text/plain; charset=utf-8", b"not found\n")
                return
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            # index.json and status.json change while a folder is captioning.
            cache = "no-store" if path.suffix == ".json" else None
            try:
                body = path.read_bytes()
            except OSError:
                self._send(404, "text/plain; charset=utf-8", b"not found\n")
                return
            self._send(200, mime, body, cache=cache)

        def do_POST(self) -> None:
            if not self._host_allowed():
                self._json(421, {"error": "misdirected request"})
                return
            # Choosing a variant rewrites the index. It is not a static file.
            if _url_path(self.path) != "/api/caption-choice":
                self._send(404, "text/plain; charset=utf-8", b"not found\n")
                return
            if not self._same_origin():
                self._json(403, {"error": "cross-origin request refused"})
                return
            # Only JSON is accepted. A cross-site page cannot send that without a CORS preflight,
            # which this server never answers.
            if self.headers.get_content_type() != "application/json":
                self._json(415, {"error": "expected Content-Type: application/json"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > 64_000:
                self._json(400, {"error": "expected a small JSON body"})
                return
            try:
                body = json.loads(self.rfile.read(length))
            except ValueError:  # JSONDecodeError, or bytes that are not UTF-8/16/32
                self._json(400, {"error": "expected JSON"})
                return
            if not isinstance(body, dict):
                self._json(400, {"error": "expected a JSON object"})
                return
            ids = body.get("ids")
            category = body.get("category")
            if not isinstance(ids, list) or not isinstance(category, str):
                self._json(400, {"error": "expected ids and category"})
                return
            try:
                result = choose_final_caption(data_root, ids, category)
            except CaptionChoiceError as exc:
                self._json(exc.status, {"error": str(exc)})
                return
            if cache_root is not None:
                for choice in result["cache"]:
                    try:
                        remember_caption_choice(
                            cache_root,
                            choice["sha256"],
                            final_caption=choice["final_caption"],
                            selected_category=choice["selected_category"],
                        )
                    except OSError as exc:
                        print(
                            f"warning: could not cache caption choice for {choice['sha256']}: {exc}",
                            file=sys.stderr,
                        )
            self._json(200, {"updated": result["updated"], "skipped": result["skipped"]})

        def _same_origin(self) -> bool:
            """False for a browser request sent from another site (Origin or Sec-Fetch-Site says so)."""
            # The browser sets Sec-Fetch-Site from the URL the user is on, so it holds behind a reverse proxy
            # that rewrites Host. Only a browser without it falls back to comparing Origin with Host.
            fetch_site = self.headers.get("Sec-Fetch-Site")
            if fetch_site is not None:
                return fetch_site in ("same-origin", "none")
            origin = self.headers.get("Origin")
            if origin is None:
                return True  # not a browser cross-site request (curl, or an old browser's same-origin POST)
            hosts = {(self.headers.get("Host") or "").lower()}
            return urlsplit(origin).netloc.lower() in hosts - {""}

        def _json(self, status: int, payload: dict) -> None:
            self._send(status, "application/json", json.dumps(payload).encode(), cache="no-store")

        def log_message(self, fmt: str, *args: object) -> None:
            print(f"{self.address_string()} {fmt % args}", flush=True)

    return Handler


def serve(html_root: Path, data_root: Path, host: str, port: int, cache_root: Path | None = None) -> None:
    """Serve until the process is killed."""
    names = trusted_hosts(os.environ.get(TRUSTED_HOSTS_ENV))
    server = ThreadingHTTPServer((host, port), make_handler(html_root, data_root, cache_root, allowed_hosts=names))
    print(f"gallery at http://{host}:{port}/  (data from {data_root})", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    """CLI entry point (``python -m lightbox_bake.serve``)."""
    parser = argparse.ArgumentParser(description="Serve a baked lightbox gallery")
    parser.add_argument("--html", type=Path, required=True, help="Next static export (web/out)")
    parser.add_argument("--data", type=Path, required=True, help="Baked data directory (index.json, images, thumbs)")
    parser.add_argument("--cache", type=Path, help="caption cache, updated when a final caption is chosen")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args(argv)
    if not (args.html / "index.html").is_file():
        parser.error(f"no index.html in {args.html}")
    args.data.mkdir(parents=True, exist_ok=True)
    serve(args.html, args.data, args.host, args.port, args.cache)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
