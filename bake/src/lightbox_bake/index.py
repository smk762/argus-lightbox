"""Assemble ``index.json`` — the static data contract the web app reads.

Shape (``version`` 1.x)::

    {
      "version": "1.5", "generated_at": ISO-8601, "source": "fixture" | "tape" | "folder",
      "lens_version": "0.7.0", "categories": ["identity", ...],
      "queue": 12,   # optional; folder bakes only. Images not yet captioned. 0 when the bake finished.
      "caption_params": {...},  # optional (1.1); the run settings every photo's caption was recorded with
                                # (e.g. prose_model, prose_prompt), present only when all photos agree.
      "photos": [{
        "id", "sha256", "image", "thumb", "xmp", "width", "height", "color",
        "thumbs": [{"src", "width"}],  # optional (1.2); grid thumbnails narrowest first, for srcset.
                                       # The last is ``thumb``. ``width``/``height`` above are the display image's.
        "caption":  CaptionResult fields (final_caption, caption_variants, raw_tags, raw_prose,
                    backend_name, selected_category) + profile, version,
                    optional refine {model, accepted, skipped}             # as recorded
                    optional backends {tag, tag_model, prose, prose_model, prompt_preset}
                                       # (1.3) lens 0.17+'s metadata.backends, null sides left out
                    optional monochrome                                    # (1.4) true when lens found no colour
                    optional lens_version                                  # (1.5) the lens that wrote the caption;
                                       # the top-level lens_version is the one that recomposed it
        "explain":  {buckets, compaction_notes, subjects, drift},          # recomposed
        "compare":  {tags|prose|hybrid: {final_caption, caption_variants}} # when both raw outputs exist
        "facets":   {category: [terms], "people": [...]},
        "exif":     display-ready EXIF (never GPS),
        "provenance": {license, source, author, ...}
      }]
    }

``caption`` keeps lens's wire field names so a live lens ``/caption`` response
can be dropped into the same shape.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import argus_lens
from argus_lens.connectors.xmp import XmpSink
from PIL import Image

from lightbox_bake import INDEX_VERSION
from lightbox_bake.explain import CATEGORIES, explain
from lightbox_bake.images import THUMB_WIDTHS, decode, render, thumb_set
from lightbox_bake.sources import SourceRecord


@dataclass
class BakeStats:
    """Counts reported at the end of a bake."""

    baked: int = 0
    skipped: list[str] = field(default_factory=list)
    drifted: int = 0


def build_index(records: Iterable[SourceRecord], out_dir: Path, *, source: str) -> BakeStats:
    """Render every record's images into *out_dir* and write ``index.json`` beside them."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stats = BakeStats()
    photos: list[dict] = []
    seen: set[str] = set()
    params: list[dict] = []
    prior = {str(photo["id"]): photo for photo in read_photos(out_dir)}
    kept_ids: set[str] = set()  # previous entries standing in for a failed record; a fresh render replaces them
    for record in records:
        photo, reason = render_photo(record, out_dir)
        if photo is None or reason is not None:
            stats.skipped.append(reason or f"{record.uri}: skipped")
            # A record that is still in the source but failed this time (blob store down, file locked) keeps
            # its previous entry and renditions, so a transient failure does not unpublish it.
            kept = prior.get(record_id(record) or "")
            if kept is not None and kept["id"] not in seen and renditions_present(out_dir, kept):
                seen.add(kept["id"])
                kept_ids.add(kept["id"])
                photos.append(kept)
            continue
        if photo["id"] in kept_ids:
            kept_ids.discard(photo["id"])
            seen.discard(photo["id"])
            photos = [item for item in photos if item["id"] != photo["id"]]
        if photo["id"] in seen:
            stats.skipped.append(f"{record.uri}: duplicate of {photo['id']}")
            continue
        seen.add(photo["id"])
        stats.drifted += bool(photo["explain"]["drift"])
        photos.append(photo)
        params.append(record.params)
        stats.baked += 1

    if stats.baked == 0 and prior:
        # Nothing rendered (an empty query, or every record failed): leave the published gallery as it is.
        stats.skipped.append(f"{out_dir}: nothing baked; the existing gallery was left in place")
        return stats
    # Publish first, prune after: a failed write leaves the old index with every file it names.
    write_gallery(out_dir, photos, source=source, caption_params=shared_params(params))
    _prune(out_dir, photos)
    return stats


_SHA256 = re.compile(r"[0-9a-f]{64}")


def record_id(record: SourceRecord) -> str | None:
    """The photo id a record declares through its sha256, or ``None`` when it declares no valid one."""
    declared = (record.sha256 or "").lower()
    return declared[:16] if _SHA256.fullmatch(declared) else None


def renditions_present(out_dir: Path, photo: dict) -> bool:
    """True when the display image and thumbnail an index entry points at are on disk."""
    image, thumb = photo.get("image"), photo.get("thumb")
    return (
        isinstance(image, str)
        and isinstance(thumb, str)
        and (out_dir / image).is_file()
        and (out_dir / thumb).is_file()
    )


def shared_params(params: list[dict]) -> dict | None:
    """The recorded run settings when every photo has the same non-empty ones, else ``None``."""
    if not params or not params[0] or any(item != params[0] for item in params[1:]):
        return None
    return params[0]


def read_photos(out_dir: Path) -> list[dict]:
    """Photos already written to ``index.json``, or an empty list."""
    path = out_dir / "index.json"
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # ValueError covers JSONDecodeError and UnicodeDecodeError
        return []
    photos = payload.get("photos") if isinstance(payload, dict) else None
    return (
        [photo for photo in photos if isinstance(photo, dict) and photo.get("id")] if isinstance(photos, list) else []
    )


def render_photo(record: SourceRecord, out_dir: Path) -> tuple[dict | None, str | None]:
    """Render one record. ``(photo, None)`` on success, ``(None, reason)`` when it cannot be shown."""
    raw = record.load_bytes()
    if raw is None:
        return None, f"{record.uri}: image bytes not found"
    # The id names files on disk, so it always comes from the bytes. A declared hash is only checked.
    sha256 = hashlib.sha256(raw).hexdigest()
    if record.sha256 and record.sha256.lower() != sha256:
        return None, f"{record.uri}: image bytes do not match the recorded sha256 {record.sha256[:16]}"
    photo_id = sha256[:16]
    try:
        rendition = render(raw, out_dir, photo_id)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        # UnidentifiedImageError is an OSError; malformed files can also raise ValueError or SyntaxError.
        return None, f"{record.uri}: unreadable image ({exc})"
    derived = explain(record.caption)
    return {
        "id": photo_id,
        "sha256": sha256,
        "image": rendition.image,
        "thumb": rendition.thumb,
        "thumbs": rendition.thumbs,
        "xmp": _write_xmp(out_dir, photo_id, record.caption),
        "width": rendition.width,
        "height": rendition.height,
        "color": rendition.color,
        "caption": record.caption,
        **derived,
        "exif": rendition.exif,
        "provenance": record.provenance,
    }, None


@contextmanager
def _index_lock(out_dir: Path) -> Iterator[None]:
    """Serialize live gallery read-modify-write calls on ``.index.lock``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    lock_path = out_dir / ".index.lock"
    with lock_path.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _write_gallery_locked(
    out_dir: Path, photos: list[dict], *, source: str, queue: int | None = None, caption_params: dict | None = None
) -> None:
    """Atomically rewrite ``index.json``. Caller holds ``_index_lock``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    index = {
        "version": INDEX_VERSION,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": source,
        "lens_version": argus_lens.__version__,
        "categories": CATEGORIES,
        "photos": photos,
    }
    if caption_params:
        index["caption_params"] = caption_params
    if queue is not None:
        index["queue"] = max(queue, 0)
    atomic_json(out_dir / "index.json", index)
    # A tiny sibling the gallery polls. The photo list stays put until the
    # reader asks for it, so a long caption run does not re-download index.json.
    if queue is not None:
        atomic_json(
            out_dir / "status.json",
            {"queue": index["queue"], "count": len(photos), "generated_at": index["generated_at"]},
        )
    else:
        # A bake without a queue has nothing to poll; a status.json left by an earlier folder run would be stale.
        (out_dir / "status.json").unlink(missing_ok=True)


def write_gallery(
    out_dir: Path, photos: list[dict], *, source: str, queue: int | None = None, caption_params: dict | None = None
) -> None:
    """Atomically rewrite ``index.json``. ``queue`` is how many folder images are still uncaptioned."""
    with _index_lock(out_dir):
        _write_gallery_locked(out_dir, photos, source=source, queue=queue, caption_params=caption_params)


def atomic_json(dest: Path, payload: dict) -> None:
    """Write *payload* to *dest* through a temp file of its own, so two writers of one file never share a temp file.

    The temp name ends in ``.tmp``, so ``folder.prune_cache`` never mistakes a leftover one for a caption.
    ``os.open`` with ``0o666`` keeps the normal process umask instead of ``mkstemp``'s ``0o600``.
    """
    # A lone surrogate (half an emoji from a cut-off model reply) cannot be UTF-8. backslashreplace writes it as
    # the JSON escape \udXXX, which reads back as the same string.
    text = json.dumps(payload, indent=1, ensure_ascii=False) + "\n"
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
        with os.fdopen(fd, "w", encoding="utf-8", errors="backslashreplace") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def upsert_photo(out_dir: Path, record: SourceRecord, *, source: str, queue: int) -> str | None:
    """Render *record* into the live gallery index. A skip reason means it was not added."""
    photo, reason = render_photo(record, out_dir)
    # The id comes from the record, so a failed re-render still replaces the record's old entry.
    replaced = {photo["id"]} if photo is not None else set()
    if (declared := record_id(record)) is not None:
        replaced.add(declared)
    with _index_lock(out_dir):
        photos = [item for item in read_photos(out_dir) if item["id"] not in replaced]
        if photo is None:
            _write_gallery_locked(out_dir, photos, source=source, queue=queue)
            return reason
        photos.append(photo)
        _write_gallery_locked(out_dir, photos, source=source, queue=queue)
    return None


def finish_gallery(out_dir: Path, *, source: str) -> None:
    """Mark the folder bake finished and drop renditions no longer in the index."""
    with _index_lock(out_dir):
        photos = read_photos(out_dir)
        _write_gallery_locked(out_dir, photos, source=source, queue=0)
        _prune(out_dir, photos)


# Variants lens writes beside the six categories. A chosen final caption has to be one of these.
_EXTRA_CAPTIONS = ("training", "training_prose", "zeroshot")
_PHOTO_ID = re.compile(r"[0-9a-f]{16}")


class CaptionChoiceError(Exception):
    """The gallery refused a final-caption change. ``status`` is the HTTP status to report."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def choose_final_caption(out_dir: Path, ids: list[str], category: str) -> dict[str, list]:
    """Make an already-written variant the recorded final caption for *ids*.

    Lens stores one caption per category on every photo. ``target_category`` only
    decides which of those strings is ``final_caption``; this writes that choice
    into the index and the XMP sidecar. It does not call the model.

    Returns ``{"updated", "skipped", "cache"}``. ``cache`` is the chosen caption
    for each updated photo, so the caption cache can be kept in step.
    """
    chosen = category.strip().lower().replace("-", "_").replace(" ", "_")
    if chosen not in {*CATEGORIES, *_EXTRA_CAPTIONS}:
        raise CaptionChoiceError(400, f"unknown caption option: {category}")
    wanted = [photo_id for photo_id in ids if isinstance(photo_id, str) and _PHOTO_ID.fullmatch(photo_id)]
    if not wanted:
        raise CaptionChoiceError(400, "no photos selected")

    with _index_lock(out_dir):
        return _choose_locked(out_dir, wanted, chosen)


def _choose_locked(out_dir: Path, ids: list[str], category: str) -> dict[str, list]:
    path = out_dir / "index.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CaptionChoiceError(404, "gallery index is not ready") from exc
    photos = payload.get("photos") if isinstance(payload, dict) else None
    if not isinstance(photos, list):
        raise CaptionChoiceError(404, "gallery index is not ready")
    queue = payload.get("queue")
    if isinstance(queue, int) and queue > 0:
        raise CaptionChoiceError(409, "captions are still being written; try again when the queue is empty")

    by_id = {str(photo.get("id")): photo for photo in photos if isinstance(photo, dict)}
    updated: list[str] = []
    skipped: list[dict[str, str]] = []
    cache: list[dict[str, str]] = []
    for photo_id in dict.fromkeys(ids):
        photo = by_id.get(photo_id)
        if photo is None:
            skipped.append({"id": photo_id, "reason": "not in this gallery"})
            continue
        caption = photo.get("caption")
        variants = caption.get("caption_variants") if isinstance(caption, dict) else None
        text = variants.get(category) if isinstance(variants, dict) else None
        if not isinstance(text, str) or not text.strip():
            skipped.append({"id": photo_id, "reason": f"no {category} caption"})
            continue
        profile = dict(caption.get("profile") or {})
        profile["target_category"] = category
        caption = {**caption, "final_caption": text, "selected_category": category, "profile": profile}
        photo["caption"] = caption
        derived = explain(caption)
        photo["explain"] = derived["explain"]
        photo["compare"] = derived["compare"]
        photo["facets"] = derived["facets"]
        photo["xmp"] = _write_xmp(out_dir, photo_id, caption)
        updated.append(photo_id)
        sha = photo.get("sha256")
        if isinstance(sha, str) and sha:
            cache.append({"sha256": sha, "final_caption": text, "selected_category": category})

    source = str(payload.get("source") or "folder")
    caption_params = payload.get("caption_params")
    _write_gallery_locked(
        out_dir,
        [photo for photo in photos if isinstance(photo, dict)],
        source=source,
        queue=queue if isinstance(queue, int) else None,
        caption_params=caption_params if isinstance(caption_params, dict) else None,
    )
    return {"updated": updated, "skipped": skipped, "cache": cache}


def _write_xmp(out_dir: Path, photo_id: str, caption: dict) -> str:
    """Render the XMP sidecar lens's ``write_xmp`` would write for this caption (same keywords, same writer)."""
    keywords = [t.strip() for t in (caption.get("raw_tags") or "").split(",") if t.strip()]
    path = out_dir / "xmp" / f"{photo_id}.xmp"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(XmpSink().render(keywords=keywords, description=caption.get("final_caption", "")), encoding="utf-8")
    return f"xmp/{photo_id}.xmp"


def regenerate_thumbs(out_dir: Path, blobs: Path) -> tuple[int, list[str]]:
    """Write the narrower grid thumbnails for an existing bake and record them as ``thumbs`` in its index.

    The source image of each photo is ``<blobs>/<sha256>``, checked against its hash. Nothing else in
    ``index.json`` changes apart from ``version`` (raised to this bake's 1.x when lower): captions, explain
    data, ``generated_at`` and the XMP sidecars are left as they are, so a new thumbnail width does not mean
    re-captioning. Returns ``(updated, skipped reasons)``.
    """
    path = out_dir / "index.json"
    index = json.loads(path.read_text(encoding="utf-8"))
    blobs_root = blobs.resolve()
    out_root = out_dir.resolve()
    skipped: list[str] = []
    thumbs_by_id: dict[str, list[dict]] = {}
    for photo in index["photos"]:
        photo_id, sha256 = str(photo["id"]), str(photo.get("sha256") or "")
        if not _PHOTO_ID.fullmatch(photo_id):
            skipped.append(f"{photo_id}: invalid photo id")
            continue
        raw = None
        if _SHA256.fullmatch(sha256):
            try:
                source = (blobs / sha256).resolve()
                source.relative_to(blobs_root)
                if source.is_file():
                    raw = source.read_bytes()
            except (OSError, ValueError):
                raw = None
        if raw is None or hashlib.sha256(raw).hexdigest() != sha256:
            skipped.append(f"{photo_id}: no source image matching sha256 {sha256[:16]}")
            continue
        thumb_path = photo.get("thumb")
        try:
            if not isinstance(thumb_path, str) or not thumb_path:
                raise OSError("no thumb in the index entry")
            thumb_file = (out_dir / thumb_path).resolve()
            thumb_file.relative_to(out_root)
            with Image.open(thumb_file) as thumb:
                thumb_width = thumb.width
            img, _ = decode(raw)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            skipped.append(f"{photo_id}: cannot read its thumbnail or source image ({exc})")
            continue
        thumbs_by_id[photo_id] = thumb_set(img, out_dir, photo_id, thumb_width)
    # Re-read under _index_lock and merge only thumbs/version so concurrent caption choices or added photos survive.
    with _index_lock(out_dir):
        fresh = json.loads(path.read_text(encoding="utf-8"))
        photos: list[dict] = []
        updated = 0
        for photo in fresh["photos"]:
            photo_id = str(photo.get("id", ""))
            thumbs = thumbs_by_id.get(photo_id)
            if thumbs is None:
                photos.append(photo)
                continue
            if "thumb" not in photo:
                photos.append(photo)
                continue
            rebuilt: dict = {}
            for key, value in photo.items():
                if key != "thumbs":
                    rebuilt[key] = value
                if key == "thumb":
                    rebuilt["thumbs"] = thumbs
            photos.append(rebuilt)
            updated += 1
        fresh["photos"] = photos
        if _version_key(str(fresh.get("version", ""))) < _version_key(INDEX_VERSION):
            fresh["version"] = INDEX_VERSION
        atomic_json(path, fresh)
        _prune(out_dir, photos)
    return updated, skipped


def _version_key(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in version.split("."))
    except ValueError:
        return ()


def _prune(out_dir: Path, photos: list[dict]) -> None:
    """Drop renditions left over from a previous bake (only inside our own subdirs).

    A narrower thumbnail is kept only while its photo's ``thumbs`` lists it, so a width the current bake no
    longer writes (the main thumbnail got narrower than it) goes too.
    """
    keep = {str(photo["id"]) for photo in photos}
    for sub, pattern in (("images", "*.webp"), ("thumbs", "*.webp"), ("xmp", "*.xmp")):
        for path in (out_dir / sub).glob(pattern):
            if path.stem not in keep:
                path.unlink()
    listed = {
        str(entry.get("src")) for photo in photos for entry in photo.get("thumbs") or [] if isinstance(entry, dict)
    }
    thumbs = out_dir / "thumbs"
    for width in THUMB_WIDTHS:
        for path in (thumbs / str(width)).glob("*.webp"):
            if path.relative_to(out_dir).as_posix() not in listed:
                path.unlink()
