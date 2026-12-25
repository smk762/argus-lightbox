"""Where baked photos come from: the cortex tape (real) or the synthetic fixture.

Both produce :class:`SourceRecord`s, so the index builder never knows which it
is reading. The tape reader queries the documented lineage schema directly (the
same ``source_asset`` ⋈ ``caption`` join lens's replay backend uses) and pulls
image bytes from the cortex blob store by sha256, falling back to a local
``uri``.
"""

from __future__ import annotations

import html
import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import url2pathname


@dataclass
class SourceRecord:
    """One captioned image, as recorded."""

    uri: str
    caption: dict[str, Any]  # CaptionResult-shaped: final_caption, caption_variants, raw_tags, raw_prose, ...
    load_bytes: Callable[[], bytes | None]
    sha256: str | None = None
    provenance: dict[str, Any] = field(default_factory=dict)
    # The run settings recorded with the caption (lens version, models, prose prompt, ...), when the source has them.
    params: dict[str, Any] = field(default_factory=dict)


# Latest caption per asset; optionally restricted to one curated dataset. A constant query: the dataset and the
# limit are bind parameters, and a NULL dataset or LIMIT means "all".
_TAPE_SQL = """
    SELECT DISTINCT ON (a.id)
           a.uri, a.sha256, a.metadata,
           c.final_caption, c.variants, c.raw_tags, c.raw_prose,
           c.backend, c.profile, c.version, c.metadata, c.params
    FROM source_asset a
    JOIN caption c ON c.asset_id = a.id
    WHERE %(dataset)s::text IS NULL
       OR c.id IN (SELECT caption_id FROM dataset_membership WHERE dataset = %(dataset)s::text)
    ORDER BY a.id, c.version DESC, c.created_at DESC
    LIMIT %(limit)s
"""

# Provenance keys worth showing (quarry records licence/source/author on the asset).
_PROVENANCE_KEYS = ("license", "license_url", "source", "source_url", "author", "author_url", "title", "dataset")
# argus-quarry writes British "licence" and "attribution"; map them onto the keys the web app reads.
_PROVENANCE_ALIASES = {"licence": "license", "licence_url": "license_url", "attribution": "author"}


def _is_http_url(value: object) -> bool:
    """Whether *value* is an absolute http(s) URL, the only kind the gallery may link to."""
    if not isinstance(value, str):
        return False
    try:
        parsed = urlparse(value)
        return parsed.scheme in ("http", "https") and bool(parsed.hostname)
    except ValueError:  # e.g. an unclosed IPv6 bracket
        return False


def _provenance(asset_meta: dict[str, Any] | None, uri: str) -> dict[str, Any]:
    meta = dict(asset_meta or {})
    for alias, key in _PROVENANCE_ALIASES.items():
        if meta.get(alias) and not meta.get(key):
            meta[key] = meta[alias]
    # Commons attribution strings arrive HTML-escaped ("EN NOIR &amp; BLANC"); React escapes again.
    shown = {k: html.unescape(v) if isinstance(v, str) else v for k in _PROVENANCE_KEYS if (v := meta.get(k))}
    # Scraped third-party metadata: a URL that isn't http(s), say javascript:, never reaches index.json. Checked
    # after unescaping, which can turn "javascript&#58;" into a scheme.
    shown = {k: v for k, v in shown.items() if not k.endswith("_url") or _is_http_url(v)}
    if "source_url" not in shown and _is_http_url(uri):
        shown["source_url"] = uri  # e.g. the Wikimedia Commons file page quarry fetched it from
    return shown


_BACKENDS_KEYS = ("tag", "tag_model", "prose", "prose_model", "prompt_preset")


def backends_record(payload: dict[str, Any]) -> dict[str, str] | None:
    """Which models made the caption: lens 0.17's ``metadata.backends``, on the wire or from our cache.

    Only lens's five string fields are kept; a ``null`` side is left out. Lens never records a base URL,
    a key or custom prompt text here, and nothing else from the payload is copied.
    """
    raw = payload.get("backends")
    if not isinstance(raw, dict):
        metadata = payload.get("metadata")
        raw = metadata.get("backends") if isinstance(metadata, dict) else None
    if not isinstance(raw, dict):
        return None
    record = {key: value for key in _BACKENDS_KEYS if isinstance(value := raw.get(key), str) and value}
    return record or None


def monochrome_record(payload: dict[str, Any]) -> bool:
    """Whether lens found no colour in the pixels (``metadata.monochrome``), on the wire or from our cache.

    Assembly folds the bare colour tags into ``monochrome`` when it is set. The raw tags and prose don't say so,
    so recomposing without it would report a false ``drift``.
    """
    metadata = payload.get("metadata")
    return payload.get("monochrome") is True or (isinstance(metadata, dict) and metadata.get("monochrome") is True)


def lens_version_record(payload: dict[str, Any]) -> str | None:
    """The lens release that wrote the caption (``lens_version``): the tape's run settings, or our cache."""
    value = payload.get("lens_version")
    return value.strip() or None if isinstance(value, str) else None


def refine_record(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Keep the rewrite lens recorded, whether it arrived on the wire or from our cache.

    A checked rewrite changes ``final_caption`` after assembly. The explain view
    needs that fact so the difference is not reported as ``drift``.
    """
    raw = payload.get("refine")
    if not isinstance(raw, dict):
        metadata = payload.get("metadata")
        raw = metadata.get("refine") if isinstance(metadata, dict) else None
    if not isinstance(raw, dict):
        return None
    record: dict[str, Any] = {}
    model = raw.get("model")
    if isinstance(model, str) and model:
        record["model"] = model
    accepted = raw.get("accepted")
    if isinstance(accepted, list):
        names = [item for item in accepted if isinstance(item, str) and item]
        if names:
            record["accepted"] = names
    skipped = raw.get("skipped")
    if isinstance(skipped, str) and skipped:
        record["skipped"] = skipped
    return record or None


_DRIVE = re.compile(r"[A-Za-z]:[\\/]")


def _local_path(uri: str) -> Path | None:
    """The local file *uri* names: a plain path (``C:\\x.jpg`` included) or a ``file://`` URI."""
    parsed = urlparse(uri)
    if parsed.scheme == "file":
        if parsed.netloc not in ("", "localhost"):
            return None  # a file on another host
        path = Path(url2pathname(parsed.path))  # percent-decodes, as Path.as_uri() encoded it
    elif parsed.scheme == "" or _DRIVE.match(uri):  # urlparse reads a Windows drive letter as a scheme
        path = Path(uri)
    else:
        return None
    return path if path.is_file() else None


def tape_records(pg_url: str, *, dataset: str | None = None, limit: int | None = None) -> Iterator[SourceRecord]:
    """Yield the latest recorded caption for every asset in the cortex lineage store."""
    try:
        import psycopg
        from argus_cortex.store import open_blob_store
    except ImportError as exc:  # pragma: no cover - exercised only without the extra
        raise SystemExit("reading the tape needs the [tape] extra: uv pip install -e 'bake[tape]'") from exc

    blobs = open_blob_store()  # no-op store when CORTEX_S3_* is unset; then local uris are the only source
    if limit is not None and limit < 0:
        raise ValueError("limit must not be negative")
    params = {"dataset": dataset or None, "limit": None if limit is None else int(limit)}

    with psycopg.connect(pg_url) as conn, conn.cursor() as cur:
        cur.execute(_TAPE_SQL, params)
        rows = cur.fetchall()

    for (
        uri,
        sha256,
        asset_meta,
        final,
        variants,
        raw_tags,
        raw_prose,
        backend,
        profile,
        version,
        caption_meta,
        run_params,
    ) in rows:

        def load(sha256=sha256, uri=uri) -> bytes | None:
            if sha256 and (data := blobs.get(sha256)) is not None:
                return data
            path = _local_path(uri)
            return path.read_bytes() if path else None

        profile = profile or {}
        caption: dict[str, Any] = {
            "final_caption": final,
            "caption_variants": variants or {},
            "selected_category": profile.get("target_category", "identity"),
            "raw_tags": raw_tags or "",
            "raw_prose": raw_prose or "",
            "backend_name": backend or "",
            "profile": profile,
            "version": version,
        }
        # Lens records a checked rewrite in CaptionResult.metadata["refine"]; cortex keeps it in caption.metadata.
        if (refine := refine_record({"metadata": caption_meta})) is not None:
            caption["refine"] = refine
        if (backends := backends_record({"metadata": caption_meta})) is not None:
            caption["backends"] = backends
        if monochrome_record({"metadata": caption_meta}):
            caption["monochrome"] = True
        run_params = run_params if isinstance(run_params, dict) else {}
        if (lens_version := lens_version_record(run_params)) is not None:
            caption["lens_version"] = lens_version
        yield SourceRecord(
            uri=uri,
            sha256=sha256,
            provenance=_provenance(asset_meta, uri),
            load_bytes=load,
            caption=caption,
            params=run_params,
        )


def default_pg_url() -> str | None:
    """The lineage store URL, from the same env var cortex and lens's replay backend read."""
    return os.environ.get("CORTEX_PG_URL")
