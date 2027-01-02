"""Checks for the must-never rules in INVARIANTS.md that no behaviour test covered."""

from __future__ import annotations

import ast
import dataclasses
import io
import json
import re
import shutil
import struct
import sys
import tomllib
from pathlib import Path

import pytest
from PIL import Image, ImageCms, IptcImagePlugin

from lightbox_bake.fixture import fixture_records
from lightbox_bake.fixture_check import compare
from lightbox_bake.images import render
from lightbox_bake.index import build_index

SRC = Path(__file__).resolve().parents[1] / "src" / "lightbox_bake"
REPO = Path(__file__).resolve().parents[2]
COMMITTED_FIXTURE = REPO / "web" / "public" / "data"


def _webp_chunks(data: bytes) -> list[bytes]:
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    chunks, pos = [], 12
    while pos + 8 <= len(data):
        fourcc, size = data[pos : pos + 4], struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        chunks.append(fourcc)
        pos += 8 + size + (size & 1)
    return chunks


def _tagged_jpeg() -> bytes:
    """A JPEG carrying EXIF (with GPS), XMP, an ICC profile and an IPTC (Photoshop APP13) block."""
    exif = Image.Exif()
    exif[0x010F], exif[0x0110] = "Canon", "Canon EOS R6"
    exif.get_ifd(0x8825).update({1: "N", 2: (51.0, 30.0, 0.0)})
    xmp = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF/>secret-xmp</x:xmpmeta>'
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    buf = io.BytesIO()
    Image.new("RGB", (96, 64), "#336699").save(buf, "JPEG", exif=exif, xmp=xmp, icc_profile=icc)
    raw = buf.getvalue()
    value = b"secret-iptc"
    record = b"\x1c\x02\x78" + struct.pack(">H", len(value)) + value
    resource = b"8BIM\x04\x04\x00\x00" + struct.pack(">I", len(record)) + record + b"\x00" * (len(record) & 1)
    iptc = b"Photoshop 3.0\x00" + resource
    app13 = b"\xff\xed" + struct.pack(">H", len(iptc) + 2) + iptc
    return raw[:2] + app13 + raw[2:]


def test_renditions_carry_no_source_metadata(tmp_path) -> None:
    raw = _tagged_jpeg()
    with Image.open(io.BytesIO(raw)) as src:  # the source really does carry all of it
        assert src.getexif() and "xmp" in src.info and "icc_profile" in src.info
    assert b"secret-i" in raw
    with Image.open(io.BytesIO(raw)) as src:  # and the IPTC block parses whole
        assert IptcImagePlugin.getiptcinfo(src) == {(2, 120): b"secret-iptc"}

    rendition = render(raw, tmp_path, "abc123")
    files = sorted((tmp_path / "images").glob("*.webp")) + sorted((tmp_path / "thumbs").rglob("*.webp"))
    assert len(files) >= 2
    for path in files:
        data = path.read_bytes()
        assert not {b"EXIF", b"XMP ", b"ICCP"} & set(_webp_chunks(data)), path
        for marker in (b"Canon", b"secret-xmp", b"secret-i", b"Photoshop"):
            assert marker not in data, (path, marker)
        with Image.open(path) as img:
            assert not {"exif", "xmp", "icc_profile"} & set(img.info), path
    assert "gps" not in json.dumps(rendition.exif).lower()


def test_bake_imports_no_lens_server_internals_and_only_cortex_blobs() -> None:
    allowed_cortex = {"argus_cortex.store", "argus_cortex.peers"}
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [f"{node.module}.{alias.name}" for alias in node.names]
            for name in names:
                if name in ("argus_lens.server", "argus_lens.cli") or name.startswith(
                    ("argus_lens.server.", "argus_lens.cli.")
                ):
                    offenders.append(f"{path.name}: {name}")
                if name.startswith("argus_cortex") and not any(
                    name == ok or name.startswith(f"{ok}.") for ok in allowed_cortex
                ):
                    offenders.append(f"{path.name}: {name}")
    assert offenders == []


def test_the_fixture_stays_obviously_synthetic() -> None:
    for record in fixture_records():
        assert record.provenance["source"] == "synthetic fixture"
        assert record.uri.startswith("fixture://")
    index = json.loads((COMMITTED_FIXTURE / "index.json").read_text(encoding="utf-8"))
    assert index["source"] == "fixture"
    assert index["photos"] and all(p["provenance"]["source"] == "synthetic fixture" for p in index["photos"])


def _package(name: str) -> str:
    """*name* as uv.lock spells it (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _pins(constraints: str) -> dict[str, str]:
    """The ``name==version`` lines, without comments, extras or environment markers. Never empty."""
    pins = {}
    for line in constraints.splitlines():
        if match := re.match(r"\s*([\w.-]+)\s*(?:\[[^]]*\])?\s*==\s*([^\s;#]+)", line):
            pins[_package(match[1])] = match[2]
    assert pins, "no name==version pin found"
    return pins


def test_pins_are_read_past_comments_markers_options_and_name_spelling() -> None:
    text = "# note\n  \n-r other.txt\nFoo_Bar==1.0  # why\nbaz.qux[x] == 2.1 ; python_version > '3.9'\nloose>=3\n"
    assert _pins(text) == {"foo-bar": "1.0", "baz-qux": "2.1"}
    with pytest.raises(AssertionError, match="no name==version pin"):
        _pins("# only a comment\n-r other.txt\n")


def test_ci_and_make_install_the_pinned_versions_and_compose_runs_the_same_lens() -> None:
    pins = _pins((REPO / "bake" / "constraints.txt").read_text(encoding="utf-8"))
    assert pins.keys() == {"argus-lens", "argus-cortex", "pillow"}
    for path in ("Makefile", ".github/workflows/ci.yml"):
        installs = [line for line in (REPO / path).read_text(encoding="utf-8").splitlines() if "pip install" in line]
        assert installs and all("-c constraints.txt" in line for line in installs), path
    image = f"image: ghcr.io/smk762/argus-lens:${{LENS_TAG:-{pins['argus-lens']}}}"
    assert image in _compose_lines(), "compose.yaml and bake/constraints.txt name different argus-lens versions"


def test_bake_lockfile_exists_and_matches_the_fixture_pins() -> None:
    lock_path = REPO / "bake" / "uv.lock"
    assert lock_path.is_file(), "bake/uv.lock is missing"
    versions = {
        _package(pkg["name"]): pkg["version"] for pkg in tomllib.loads(lock_path.read_text(encoding="utf-8"))["package"]
    }
    pins = _pins((REPO / "bake" / "constraints.txt").read_text(encoding="utf-8"))
    for name, version in pins.items():
        assert versions.get(name) == version, f"uv.lock has {name}=={versions.get(name)}, constraints.txt has {version}"


def test_fixture_check_ignores_run_noise_and_flags_real_drift(tmp_path) -> None:
    fresh = tmp_path / "fresh"
    build_index(fixture_records(), fresh, source="fixture")
    committed = tmp_path / "committed"
    shutil.copytree(fresh, committed)
    assert compare(fresh, committed) == []

    index_path = committed / "index.json"
    index = json.loads(index_path.read_text())
    index["generated_at"] = "2000-01-01T00:00:00+00:00"
    index["photos"][0]["caption"]["caption_variants"]["training"] = "shuffled, differently"
    index_path.write_text(json.dumps(index))
    assert compare(fresh, committed) == []

    index["photos"][0]["caption"]["final_caption"] = "stale"
    index_path.write_text(json.dumps(index))
    (committed / "thumbs" / "orphan.webp").write_bytes(b"old")
    problems = compare(fresh, committed)
    assert any("index.json differs" in p for p in problems)
    assert "not written by the bake: thumbs/orphan.webp" in problems


def test_a_thumbnail_width_the_bake_no_longer_writes_is_pruned(tmp_path) -> None:
    build_index(fixture_records(), tmp_path, source="fixture")
    index = json.loads((tmp_path / "index.json").read_text())
    photo = next(p for p in index["photos"] if not any("/360/" in t["src"] for t in p["thumbs"]))
    stale = tmp_path / "thumbs" / "360" / f"{photo['id']}.webp"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(b"old")
    build_index(fixture_records(), tmp_path, source="fixture")
    assert not stale.exists()
    index = json.loads((tmp_path / "index.json").read_text())  # the rebuilt index, not the first one
    rebuilt = next(p for p in index["photos"] if p["id"] == photo["id"])
    assert not any("/360/" in t["src"] for t in rebuilt["thumbs"])
    listed = [t["src"] for p in index["photos"] for t in p["thumbs"]]
    assert all((tmp_path / src).is_file() for src in listed)


def test_the_recorded_caption_is_published_even_when_recomposition_disagrees(tmp_path) -> None:
    record = next(iter(fixture_records()))
    recorded = {**record.caption, "final_caption": "an older lens wrote this"}
    build_index([dataclasses.replace(record, caption=recorded)], tmp_path, source="fixture")
    photo = json.loads((tmp_path / "index.json").read_text())["photos"][0]
    assert photo["caption"]["final_caption"] == "an older lens wrote this"
    assert photo["caption"]["caption_variants"] == recorded["caption_variants"]
    assert photo["explain"]["drift"] is True


# nosemgrep: dockerfile-user-copy checks bake RUN/ENTRYPOINT order and uid 1000 against USER lightbox
def test_the_lightbox_image_runs_as_a_non_root_user_that_owns_its_cache() -> None:
    """The bake and server run after USER lightbox (uid 1000), and compose hands the cache and model volumes to it."""
    lines = [line.strip() for line in (REPO / "Dockerfile").read_text().splitlines()]
    runtime = lines[max(i for i, line in enumerate(lines) if line.upper().startswith("FROM ")) :]
    user_indices = [i for i, line in enumerate(runtime) if line.upper().startswith("USER ")]
    assert user_indices, "the runtime stage sets no USER, so the bake and the server run as root"
    last_user_idx = user_indices[-1]
    assert runtime[last_user_idx].split(None, 1)[1] == "lightbox"
    # Join backslash-continued lines into logical instructions so multi-line RUNs cannot hide lightbox-bake.
    logical_runtime: list[str] = []
    buf = ""
    for line in runtime:
        if line.endswith("\\"):
            buf += line[:-1] + " "
        else:
            logical_runtime.append((buf + line).strip())
            buf = ""
    if buf:
        logical_runtime.append(buf.strip())
    last_logical_user_idx = [i for i, line in enumerate(logical_runtime) if line.upper().startswith("USER ")][-1]
    assert not any(
        line.upper().startswith("RUN ") and "lightbox-bake" in line for line in logical_runtime[:last_logical_user_idx]
    ), "a RUN step invokes lightbox-bake before USER lightbox"
    assert any(
        line.upper().startswith("ENTRYPOINT ") and "/entrypoint.sh" in line for line in runtime[last_user_idx + 1 :]
    ), "ENTRYPOINT /entrypoint.sh must appear after USER lightbox"
    entrypoint = (REPO / "docker" / "entrypoint.sh").read_text()
    assert "lightbox_bake.serve" in entrypoint and "lightbox-bake folder" in entrypoint
    assert any("useradd --uid 1000 " in line and line.endswith("lightbox \\") for line in runtime)
    assert any("chown lightbox:lightbox /var/lib/lightbox" in line for line in runtime)

    compose = (REPO / "compose.yaml").read_text()
    assert "find /var/lib/lightbox /var/lib/lens-models ! -user 1000 -exec chown -h 1000:1000 {} +" in compose
    # lens (uid 1000, and no /cache in its image), lightbox, and lightbox-bake all wait for the volumes.
    assert compose.count("lightbox-cache-owner:\n        condition: service_completed_successfully") == 3
    assert "docker compose run --rm --no-deps lightbox-cache-owner" in (REPO / "Makefile").read_text()


def _compose_lines() -> list[str]:
    return [line.split("#", 1)[0].strip() for line in (REPO / "compose.yaml").read_text().splitlines()]


def _strip_yaml_comment(raw: str) -> str:
    quote: str | None = None
    escaped = False
    for i, ch in enumerate(raw):
        if quote == '"':
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                quote = None
        elif quote == "'":
            if ch == "'":
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (i == 0 or raw[i - 1] in (" ", "\t")):
            return raw[:i]
    return raw


def _unquote_yaml_scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _compose_ports(text: str) -> list[str | dict[str, str]]:
    """Collect every port mapping under ``services.<name>.ports`` in short or long syntax."""
    entries: list[str | dict[str, str]] = []
    in_services = False
    services_indent = 0
    ports_indent: int | None = None
    current_dict: dict[str, str] | None = None
    dict_indent: int | None = None

    for raw in text.splitlines():
        line = _strip_yaml_comment(raw).rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()

        if indent == 0:
            in_services = stripped == "services:"
            services_indent = indent
            ports_indent = None
            current_dict = None
            dict_indent = None
            continue
        if not in_services or indent <= services_indent:
            continue

        is_seq_item = stripped == "-" or stripped.startswith("- ")
        if ports_indent is not None and (indent < ports_indent or (indent == ports_indent and not is_seq_item)):
            ports_indent = None
            current_dict = None
            dict_indent = None

        if ports_indent is None:
            if stripped == "ports:":
                ports_indent = indent
            continue

        if is_seq_item:
            item = stripped[1:].strip()
            if not item:
                current_dict = {}
                dict_indent = indent
                entries.append(current_dict)
            elif (": " in item or item.endswith(":")) and not item.startswith(("'", '"')):
                key, val = item.split(":", 1)
                current_dict = {key.strip(): _unquote_yaml_scalar(val)}
                dict_indent = indent
                entries.append(current_dict)
            else:
                current_dict = None
                dict_indent = None
                entries.append(_unquote_yaml_scalar(item))
        elif current_dict is not None and dict_indent is not None and indent > dict_indent and ":" in stripped:
            key, val = stripped.split(":", 1)
            current_dict[key.strip()] = _unquote_yaml_scalar(val)
    return entries


def test_compose_publishes_lens_and_the_gallery_on_loopback_unless_told_otherwise() -> None:
    """Neither port is reachable from the LAN by default: the gallery has no login and POST /caption spends keys."""
    published = _compose_ports((REPO / "compose.yaml").read_text(encoding="utf-8"))
    assert all(isinstance(entry, str) for entry in published), f"unexpected long-syntax port mapping: {published}"
    assert sorted(published) == [
        "${LENS_BIND:-127.0.0.1}:${LENS_PORT:-8100}:8100",
        "${LIGHTBOX_BIND:-127.0.0.1}:${PORT:-3000}:3000",
    ]


# Every setting that lens 0.20 renamed and compose.yaml passes on: old name -> ARGUS_LENS_ name.
_RENAMED = {
    old: f"ARGUS_LENS_{old.removeprefix('ARGUS_').removeprefix('LENS_')}"
    for old in (
        "ARGUS_BACKEND", "ARGUS_REFINE", "ARGUS_REFINE_BASE_URL", "ARGUS_REFINE_MODEL", "ARGUS_REFINE_API_KEY",
        "ARGUS_REFINE_VARIANTS", "ARGUS_REFINE_IMAGE", "ARGUS_OPENAI_COMPAT_BASE_URL", "ARGUS_OPENAI_COMPAT_MODEL",
        "ARGUS_OPENAI_COMPAT_API_KEY", "ARGUS_OPENAI_COMPAT_PROMPT", "WD14_MODEL_REPO", "RAM_VOCAB_PACKS",
        "LENS_OCR_URL", "LENS_POSE_URL", "LENS_API_TOKEN",
    )
}  # fmt: skip


# Lens environment variables intentionally excluded from CAPTION_CACHE_KEY:
# - API keys and service tokens authenticate requests without changing caption settings.
# - Non-refinement peer URLs (COMFYUI_URL, ARGUS_COMFYUI_URL, ARGUS_OPENAI_COMPAT_BASE_URL, OCR/pose)
#   do not change captions on their own (ComfyUI/openai-compat require a model name; OCR/pose are auxiliary).
#   By contrast, OLLAMA_URL, ARGUS_OLLAMA_URL, and ARGUS_REFINE_BASE_URL enable or select refinement in
#   docker/lens-backend.sh, so they ARE required in CAPTION_CACHE_KEY.
# - Model-loading / optional runtime overrides not keyed by Compose.
_NON_CACHE_NAMES = (
    "OPENAI_API_KEY",
    "REPLICATE_API_TOKEN",
    "HF_TOKEN",
    "NVIDIA_API_KEY",
    "ARGUS_OPENAI_COMPAT_API_KEY",
    "ARGUS_REFINE_API_KEY",
    "ARGUS_LENS_API_TOKEN",
    "LENS_API_TOKEN",
    "COMFYUI_URL",
    "ARGUS_COMFYUI_URL",
    "ARGUS_OPENAI_COMPAT_BASE_URL",
    "LENS_OCR_URL",
    "ARGUS_OCR_URL",
    "LENS_POSE_URL",
    "ARGUS_PUPPET_URL",
    "HF_TRUST_REMOTE_CODE",
    "WD14_MODEL_REPO",
    "RAM_VOCAB_PACKS",
)
# A renamed setting is excluded under both names: compose.yaml reads the new one, then the old one.
_NON_CACHE_LENS_SETTINGS = frozenset(_NON_CACHE_NAMES) | {_RENAMED[n] for n in _NON_CACHE_NAMES if n in _RENAMED}


def _lens_env_vars(compose_text: str) -> set[str]:
    """Extract every ``${VAR...}`` name referenced in ``services.lens.environment``."""
    import re

    in_services = False
    in_lens = False
    lens_indent = 0
    env_indent: int | None = None
    found: set[str] = set()
    for raw in compose_text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        if indent == 0:
            in_services = stripped == "services:"
            in_lens = False
            env_indent = None
            continue
        if not in_services:
            continue
        if in_lens and indent <= lens_indent:
            in_lens = False
            env_indent = None
        if not in_lens:
            if stripped == "lens:":
                in_lens = True
                lens_indent = indent
            continue
        if env_indent is not None and indent <= env_indent:
            env_indent = None
        if env_indent is None:
            if stripped == "environment:":
                env_indent = indent
            continue
        for braced, bare in re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)|\$([A-Za-z_][A-Za-z0-9_]*)", stripped):
            found.add(braced or bare)
    return found


def test_compose_port_check_rejects_unquoted_single_quoted_and_long_syntax_ports(tmp_path, monkeypatch) -> None:
    import sys

    import pytest

    base = (REPO / "compose.yaml").read_text(encoding="utf-8")
    anchor = '      - "${LENS_BIND:-127.0.0.1}:${LENS_PORT:-8100}:8100"\n'
    assert anchor in base
    for extra in (
        "      - 8100:8100\n",
        "      - '3000:3000'\n",
        '      - target: 8100\n        published: "8100"\n',
    ):
        (tmp_path / "compose.yaml").write_text(base.replace(anchor, anchor + extra, 1), encoding="utf-8")
        monkeypatch.setattr(sys.modules[__name__], "REPO", tmp_path)
        with pytest.raises(AssertionError):
            test_compose_publishes_lens_and_the_gallery_on_loopback_unless_told_otherwise()


def test_strip_yaml_comment_preserves_mid_token_and_escaped_hashes() -> None:
    assert _strip_yaml_comment("pattern: foo#bar # comment") == "pattern: foo#bar "
    assert _strip_yaml_comment('val: "a\\"#b" # note') == 'val: "a\\"#b" '
    assert _strip_yaml_comment('val: "a\\\\" # note') == 'val: "a\\\\" '
    assert _strip_yaml_comment("# full comment") == ""
    assert _strip_yaml_comment("color: #fff") == "color: "


def test_compose_ports_parses_indentless_sequences() -> None:
    compose = (
        "services:\n"
        "  web:\n"
        "    ports:\n"
        '    - "8100:8100"\n'
        "    - 3000:3000\n"
        "    environment:\n"
        "      FOO: bar\n"
        "  api:\n"
        "    ports:\n"
        "    - target: 8100\n"
        '      published: "8100"\n'
        "    -\n"
        "      target: 3000\n"
        '      published: "3000"\n'
        "    environment:\n"
        "      BAR: baz\n"
    )
    assert _compose_ports(compose) == [
        "8100:8100",
        "3000:3000",
        {"target": "8100", "published": "8100"},
        {"target": "3000", "published": "3000"},
    ]


def test_caption_cache_key_default_does_not_collide_with_ram_or_hybrid() -> None:
    import os
    import subprocess

    lines = _compose_lines()
    key = next(line for line in lines if line.startswith("CAPTION_CACHE_KEY:"))
    expr = key.split(":", 1)[1].strip().strip('"')
    assert "${ARGUS_LENS_BACKEND:-${ARGUS_BACKEND:-hybrid:ram+florence2}}" in expr
    base_env = {k: v for k, v in os.environ.items() if k not in ("ARGUS_LENS_BACKEND", "ARGUS_BACKEND")}

    def _eval(extra: dict[str, str]) -> str:
        return subprocess.check_output(
            ["bash", "-c", f'printf "%s" "{expr}"'],
            env={**base_env, **extra},
            text=True,
        )

    default_key = _eval({})
    ram_key = _eval({"ARGUS_LENS_BACKEND": "ram"})
    hybrid_key = _eval({"ARGUS_LENS_BACKEND": "hybrid"})
    assert default_key != ram_key
    assert default_key != hybrid_key


def test_the_caption_cache_key_covers_every_caption_setting_compose_passes_to_lens() -> None:
    """Every caption-shaping env var passed to lens in compose.yaml must appear in CAPTION_CACHE_KEY."""
    compose_text = (REPO / "compose.yaml").read_text(encoding="utf-8")
    lines = _compose_lines()
    key = next(line for line in lines if line.startswith("CAPTION_CACHE_KEY:"))
    lens_vars = _lens_env_vars(compose_text)
    assert lens_vars, "could not parse services.lens.environment from compose.yaml"
    caption_settings = sorted(lens_vars - _NON_CACHE_LENS_SETTINGS)
    assert len(caption_settings) >= 13
    for name in caption_settings:
        assert f"${{{name}:" in key, f"{name} reaches lens but not CAPTION_CACHE_KEY"
    # Settings that shape the caption. Keys, tokens, peer URLs and model directories do not.
    for name in ("OLLAMA_MODEL", "OLLAMA_REFINE_MODEL", "COMFYUI_MODEL"):
        assert f"${{{name}:" in key, f"{name} reaches lens but not CAPTION_CACHE_KEY"
    for old in (
        "ARGUS_REFINE", "ARGUS_REFINE_BASE_URL", "ARGUS_REFINE_MODEL", "ARGUS_REFINE_VARIANTS", "ARGUS_REFINE_IMAGE",
        "ARGUS_OPENAI_COMPAT_MODEL", "ARGUS_OPENAI_COMPAT_PROMPT",
    ):  # fmt: skip
        # The old name inside the new one: renaming a setting in .env keeps the key, so nothing is captioned again.
        assert f"${{{_RENAMED[old]}:-${{{old}:-}}}}" in key, f"{old} reaches lens but not CAPTION_CACHE_KEY"


def test_import_rule_allows_from_cortex_store_and_lens_client_but_rejects_cli_and_other_cortex(
    tmp_path, monkeypatch
) -> None:
    import sys

    import pytest

    ok = tmp_path / "ok.py"
    ok.write_text("from argus_cortex import store\nimport argus_lens.client\n", encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "SRC", tmp_path)
    test_bake_imports_no_lens_server_internals_and_only_cortex_blobs()

    for bad_code in (
        "from argus_cortex import db\n",
        "import argus_cortex\n",
        "import argus_lens.cli\n",
        "from argus_lens.cli import main\n",
        "from argus_lens import server\n",
    ):
        ok.write_text(bad_code, encoding="utf-8")
        with pytest.raises(AssertionError, match="ok\\.py:"):
            test_bake_imports_no_lens_server_internals_and_only_cortex_blobs()


def test_dockerfile_user_rule_rejects_bake_run_before_user_lightbox(tmp_path, monkeypatch) -> None:
    import shutil
    import sys

    import pytest

    dockerfile = (REPO / "Dockerfile").read_text(encoding="utf-8")
    bad = dockerfile.replace("USER lightbox", "RUN lightbox-bake fixture\nUSER lightbox", 1)
    assert bad != dockerfile
    (tmp_path / "Dockerfile").write_text(bad, encoding="utf-8")
    (tmp_path / "compose.yaml").write_text((REPO / "compose.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "Makefile").write_text((REPO / "Makefile").read_text(encoding="utf-8"), encoding="utf-8")
    shutil.copytree(REPO / "docker", tmp_path / "docker")
    monkeypatch.setattr(sys.modules[__name__], "REPO", tmp_path)
    with pytest.raises(AssertionError, match="lightbox-bake before USER lightbox"):
        test_the_lightbox_image_runs_as_a_non_root_user_that_owns_its_cache()


def test_caption_cache_key_rule_fails_on_unlisted_lens_env_setting(tmp_path, monkeypatch) -> None:
    import sys

    import pytest

    compose = (REPO / "compose.yaml").read_text(encoding="utf-8")
    anchor = "      ARGUS_LENS_BACKEND: ${ARGUS_LENS_BACKEND:-${ARGUS_BACKEND:-}}\n"
    assert anchor in compose
    patched = compose.replace(anchor, anchor + "      NEW_CAPTION_SETTING: ${NEW_CAPTION_SETTING:-}\n", 1)
    (tmp_path / "compose.yaml").write_text(patched, encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "REPO", tmp_path)
    with pytest.raises(AssertionError, match="NEW_CAPTION_SETTING"):
        test_the_caption_cache_key_covers_every_caption_setting_compose_passes_to_lens()


def test_compose_passes_lens_its_new_setting_names_and_still_reads_the_old_ones() -> None:
    """Lens reads the new name first, so an old name passed beside a blank or different new one could disagree."""
    lines = _compose_lines()
    for old, new in _RENAMED.items():
        assert f"{new}: ${{{new}:-${{{old}:-}}}}" in lines, f"{new} does not fall back to {old}"
        assert not any(line.startswith(f"{old}:") for line in lines), f"{old} is still passed to a container"


def test_gitignore_ignores_nextjs_env_files_but_keeps_example() -> None:
    import subprocess

    for path in (".env", ".env.local", "web/.env.local", "web/.env.development.local", "web/.env.production.local"):
        res = subprocess.run(
            ["git", "check-ignore", "--no-index", path], cwd=REPO, capture_output=True, text=True, timeout=10
        )
        assert res.returncode == 0, f"{path} should be ignored by .gitignore"
    example = subprocess.run(
        ["git", "check-ignore", "--no-index", ".env.example"], cwd=REPO, capture_output=True, text=True, timeout=10
    )
    assert example.returncode == 1, ".env.example must remain tracked"


def test_compose_photo_mount_does_not_relabel_host_directory_by_default() -> None:
    """The host photo bind mount must not recursively relabel user files with :z/:Z unless opted in."""
    photo_mounts = [line for line in _compose_lines() if ":/photos:" in line]
    assert len(photo_mounts) == 1, photo_mounts
    mount = photo_mounts[0]
    opts = mount.split(":/photos:", 1)[1]
    assert opts == "${PHOTOS_MOUNT_OPTS:-ro}", f"unexpected photo mount options: {mount}"


def _compose_service_lines(service_name: str) -> list[str]:
    lines = (REPO / "compose.yaml").read_text(encoding="utf-8").splitlines()
    in_services = False
    services_indent = 0
    service_indent: int | None = None
    in_service = False
    service_lines: list[str] = []
    header = f"{service_name}:"
    for raw in lines:
        code = raw.split("#", 1)[0].rstrip()
        if not code.strip():
            continue
        indent = len(code) - len(code.lstrip())
        stripped = code.strip()
        if not in_services:
            if indent == 0 and stripped == "services:":
                in_services = True
                services_indent = indent
            continue
        if indent <= services_indent:
            break
        if service_indent is None:
            service_indent = indent
        if in_service and indent <= service_indent:
            break
        if not in_service and indent == service_indent and stripped == header:
            in_service = True
            continue
        if in_service:
            service_lines.append(stripped)
    return service_lines


def test_compose_service_lookup_ignores_same_named_top_level_key(tmp_path, monkeypatch) -> None:
    (tmp_path / "compose.yaml").write_text(
        "volumes:\n  lightbox:\n    name: unrelated\nservices:\n  lightbox:\n    environment:\n      LIGHTBOX_MODE: serve\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "REPO", tmp_path)

    assert _compose_service_lines("lightbox") == ["environment:", "LIGHTBOX_MODE: serve"]


def test_compose_lightbox_does_not_mount_suite_secrets_directory() -> None:
    """Neither lightbox nor lightbox-bake may mount /etc/argus."""
    for service in ("lightbox", "lightbox-bake"):
        service_lines = _compose_service_lines(service)
        assert service_lines, f"{service} service not found in compose.yaml"
        assert not any("/etc/argus" in line for line in service_lines), f"{service} must not mount /etc/argus"


def test_compose_lightbox_does_not_receive_lens_api_token() -> None:
    """The web-facing lightbox container must not receive the lens write token; only one-shot lightbox-bake does."""
    lightbox_lines = _compose_service_lines("lightbox")
    assert lightbox_lines, "lightbox service not found in compose.yaml"
    assert not any("ARGUS_LENS_API_TOKEN" in line or "LENS_API_TOKEN" in line for line in lightbox_lines), (
        "web-facing lightbox container must not receive lens API token"
    )
    assert "LIGHTBOX_MODE: serve" in lightbox_lines

    bake_lines = _compose_service_lines("lightbox-bake")
    assert bake_lines, "lightbox-bake service not found in compose.yaml"
    assert any("ARGUS_LENS_API_TOKEN:" in line for line in bake_lines), (
        "lightbox-bake must receive ARGUS_LENS_API_TOKEN"
    )
    assert not any(line == "ports:" for line in bake_lines), "lightbox-bake must not publish ports"
    assert 'restart: "no"' in bake_lines
    assert "LIGHTBOX_MODE: bake" in bake_lines

    entrypoint = (REPO / "docker" / "entrypoint.sh").read_text(encoding="utf-8")
    assert "env -u ARGUS_LENS_API_TOKEN -u LENS_API_TOKEN" in entrypoint
