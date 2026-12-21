"""Property tests for the bake code that reads input it does not control (#84): request paths, photo filenames
and bytes, EXIF tags, tagger output, and an ``index.json`` someone else may have written. Example tests pin the
cases someone thought of; these generate the rest.

Where there is a second implementation to compare against (the standard library's MIME parser, an XML parser),
the property is agreement with it. Elsewhere it is what must hold for any input: nothing outside the roots is
served, nothing but the documented error is raised, a refused change changes nothing.

``HYPOTHESIS_PROFILE=deep`` runs thousands of examples per test (see ``conftest.py``).
"""

from __future__ import annotations

import email
import email.message
import email.policy
import json
import math
import os
import re
import socket
import tempfile
import threading
import unicodedata
import xml.etree.ElementTree as ET
from fractions import Fraction
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from PIL import Image
from PIL.TiffImagePlugin import IFDRational

import lightbox_bake.explain as explain_mod
from lightbox_bake.exif import _shutter, read_exif
from lightbox_bake.explain import CATEGORIES, FacetLists, explain, load_facet_lists, promote_unclassified
from lightbox_bake.fixture_check import RANDOM_KEYS, _stable
from lightbox_bake.folder import (
    _MIME,
    _PROFILE,
    _header_filename,
    _multipart,
    _read_cache,
    _write_cache,
    caption_record,
)
from lightbox_bake.index import CaptionChoiceError, choose_final_caption
from lightbox_bake.serve import _resolve, make_handler

# Any character, lone surrogates included: a JSON reply can carry one as an escape, and a folder scan hands
# undecodable filename bytes over as surrogate escapes.
any_char = st.characters()


# ── served paths ────────────────────────────────────────────────────────────

OUTSIDE = b"outside the served roots\n"


@pytest.fixture(scope="module")
def tree(tmp_path_factory) -> SimpleNamespace:
    """Two served roots and a directory beside them, with links that stay inside, leave, cross over and loop."""
    base = Path(os.path.realpath(tmp_path_factory.mktemp("served")))
    html, data, outside = base / "html", base / "data", base / "outside"
    inside = [
        html / "index.html",
        html / "app.js",
        html / "about" / "index.html",
        html / "about" / "team.txt",
        html / "data" / "shadow.txt",
        data / "index.json",
        data / "images" / "a.webp",
    ]
    for path in inside:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(path.relative_to(base).as_posix().encode())
    for path in (outside / "secret.txt", outside / "index.html"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(OUTSIDE)
    (html / "inside").symlink_to("about")  # a directory link that stays in the root
    (html / "alias.txt").symlink_to("app.js")  # a file link that stays in the root
    (html / "out").symlink_to("../outside")  # a directory link that leaves
    (html / "leak.txt").symlink_to("../outside/secret.txt")  # a file link that leaves
    (html / "escape").mkdir()
    (html / "escape" / "index.html").symlink_to("../../outside/secret.txt")  # a directory index that leaves
    (html / "loop").symlink_to("loop")
    (html / "todata").symlink_to("../data")  # into the other root: still outside this one
    (data / "out").symlink_to("../outside")
    (data / "leak.json").symlink_to("../outside/secret.txt")
    (data / "tohtml").symlink_to("../html")
    (data / "loop").symlink_to("loop")
    return SimpleNamespace(html=html, data=data, outside=outside, bodies={path.read_bytes() for path in inside})


SEGMENTS = [
    *("", ".", "..", "data", "index.html", "about", "team.txt", "app.js", "inside", "alias.txt", "out"),
    *("leak.txt", "escape", "loop", "todata", "tohtml", "images", "a.webp", "index.json", "leak.json"),
    *("secret.txt", "outside", "html", "shadow.txt", "%2e%2e", "..%2f..", "%2fetc", "%00", "a%00b", "%5c.."),
    *("%252e%252e", "x" * 300, "@OUTSIDE@"),
]
segments = st.one_of(st.sampled_from(SEGMENTS), st.text(any_char, max_size=6))
url_paths = st.builds(
    lambda lead, parts, tail, suffix: "/" * lead + "/".join(parts) + tail + suffix,
    st.integers(0, 3),
    st.lists(segments, max_size=6),
    st.sampled_from(["", "/"]),
    st.sampled_from(["", "?v=1", "#top", "?next=/../outside/secret.txt"]),
)
# surrogatepass: a lone surrogate in a generated segment is percent-encoded like any other character.
urls = st.one_of(
    url_paths, url_paths.map(lambda url: quote(url, errors="surrogatepass")), st.text(any_char, max_size=40)
)


@given(url=urls)
@example(url="/%00")  # a NUL in the name: was a ValueError out of Path.resolve()
@example(url="/data/%00")
@example(url="/a%00b/")
@example(url="/" + "a" * 5000)  # a name longer than the filesystem allows: was an OSError out of is_dir()
@example(url="//[")  # urlsplit refuses an unclosed bracket in the host: was a ValueError
@example(url="http://[::1/index.html")
@example(url="/loop/x")
@example(url="loop/../out")  # the path is resolved until it stops changing
@example(url="loop/../out/secret.txt")
@example(url="/loop/../out/")
@example(url="/loop/../leak.txt")
@example(url="/data/loop/../out/secret.txt")
@example(url="/escape/")
@example(url="/escape")
@example(url="/out/secret.txt")
@example(url="/leak.txt")
@example(url="/todata/index.json")
@example(url="/data/tohtml/index.html")
@example(url="/data/../../outside/secret.txt")
@example(url="/%2e%2e/outside/secret.txt")
@example(url="/@OUTSIDE@/secret.txt")
def test_resolve_returns_nothing_or_a_file_inside_a_served_root(tree, url: str) -> None:
    found = _resolve(tree.html, tree.data, url.replace("@OUTSIDE@", str(tree.outside)))
    if found is None:
        return
    assert found.is_file()
    # The file itself, not a link to it, so being under a root means its bytes are.
    assert Path(os.path.realpath(found)) == found
    assert tree.html in found.parents or tree.data in found.parents
    assert found.read_bytes() != OUTSIDE


SERVED = {
    "/": "html/index.html",
    "/index.html": "html/index.html",
    "/app.js": "html/app.js",
    "/about": "html/about/index.html",
    "/about/": "html/about/index.html",
    "/about/team.txt": "html/about/team.txt",
    "/inside/team.txt": "html/about/team.txt",
    "/alias.txt": "html/app.js",
    "/data/index.json": "data/index.json",
    "/data/images/a.webp": "data/images/a.webp",
}


@given(
    path=st.sampled_from(sorted(SERVED)),
    encoded=st.booleans(),
    suffix=st.sampled_from(["", "?v=1", "#top"]),
)
def test_every_file_in_a_root_is_served_at_its_own_path(tree, path: str, encoded: bool, suffix: str) -> None:
    """The other half of the property above, so refusing everything would not pass."""
    url = "".join(ch if ch == "/" else f"%{ord(ch):02X}" for ch in path) if encoded else path
    assert _resolve(tree.html, tree.data, url + suffix) == tree.html.parent / SERVED[path]


@pytest.fixture(scope="module")
def gallery(tree):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(tree.html, tree.data))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address
    server.shutdown()
    server.server_close()


def _get(address, target: str) -> tuple[bytes, bytes]:
    """The status line and body of ``GET target``, sent as written (no client-side URL checks)."""
    with socket.create_connection(address, timeout=10) as sock:
        sock.sendall(f"GET {target} HTTP/1.0\r\n\r\n".encode("ascii"))
        chunks = []
        while chunk := sock.recv(65536):
            chunks.append(chunk)
    head, _, body = b"".join(chunks).partition(b"\r\n\r\n")
    return head.split(b"\r\n", 1)[0], body


# A request target as a client can put it on the request line: visible ASCII, no spaces.
targets = st.one_of(
    url_paths.map(lambda url: quote(url, safe="/?#=%[]:@", errors="surrogatepass") or "/"),
    st.text(st.characters(min_codepoint=0x21, max_codepoint=0x7E), min_size=1, max_size=40),
)


@given(target=targets)
@example(target="/%00")
@example(target="/data/%00")
@example(target="http://[::1/index.html")  # absolute form with a host urlsplit refuses
@example(target="/" + "a" * 5000)
@example(target="/loop/")
@example(target="/loop/../out/")
@example(target="loop/../out/secret.txt")
@example(target="/data/loop/../leak.json")
@example(target="/out/secret.txt")
@example(target="/data/leak.json")
def test_every_get_is_answered_with_a_file_from_the_roots_or_not_found(tree, gallery, target: str) -> None:
    status, body = _get(gallery, target.replace("@OUTSIDE@", str(tree.outside)))
    assert status.split(b" ")[:2] in ([b"HTTP/1.0", b"200"], [b"HTTP/1.0", b"404"]), status
    if status.split(b" ")[1] == b"200":
        assert body in tree.bodies or body.startswith(b'{"ok": true')  # /health
    else:
        assert body == b"not found\n"


# ── multipart upload ────────────────────────────────────────────────────────

filenames = st.text(st.one_of(any_char, st.sampled_from('"\\\r\n\x00;=% \udcff')), max_size=40)
file_bytes = st.one_of(
    st.binary(max_size=200),
    # Bytes that look like the framing around them.
    st.lists(
        st.sampled_from(
            [
                *(b"\r\n", b"\r", b"\n", b"--", b"----lightbox-", b"\r\n--", b"\r\n------lightbox-", b"--\r\n"),
                *(b'Content-Disposition: form-data; name="target_style"\r\n\r\nx', b"a", b"\x00\xff"),
            ]
        ),
        max_size=8,
    ).map(b"".join),
)


def _printable(ch: str) -> bool:
    """A character that shows as itself in a header: a plain space, or anything that is not a control, format,
    surrogate, private-use or unassigned character or another kind of space or separator."""
    return ch == " " or unicodedata.category(ch)[0] not in "CZ"


@given(name=filenames)
@example(name='a"\r\nContent-Type: text/html\r\n\r\n\\x\udcff.jpg')
@example(name="")
@example(name=" \t ")
def test_header_filename_is_safe_inside_a_quoted_parameter(name: str) -> None:
    safe = _header_filename(name)
    assert safe and safe == safe.strip()
    assert all(_printable(ch) and ch not in '"\\' for ch in safe)
    safe.encode("utf-8")  # sendable: no surrogate left
    assert _header_filename(safe) == safe
    if name and name == name.strip() and all(_printable(ch) and ch not in '"\\' for ch in name):
        assert safe == name  # a name that needs no change gets none


@given(name=filenames, content=file_bytes, mime=st.sampled_from(sorted({*_MIME.values(), "application/octet-stream"})))
@example(name='a"\r\nContent-Type: text/html\r\n\r\n\\x\udcff.jpg', content=b"DATA", mime="image/jpeg")
@example(name="photo.jpg", content=b"\r\n------lightbox-", mime="image/jpeg")
@example(name="photo.jpg", content=b"", mime="image/png")
def test_multipart_body_reads_back_as_the_profile_fields_and_the_file(name: str, content: bytes, mime: str) -> None:
    body, content_type = _multipart(name, content, mime)
    # The standard library's MIME parser, which shares no code with the writer.
    message = email.message_from_bytes(
        b"Content-Type: " + content_type.encode("ascii") + b"\r\n\r\n" + body, policy=email.policy.compat32
    )
    assert message.is_multipart() and not message.defects
    parts = message.get_payload()
    assert all(not part.defects and not part.is_multipart() for part in parts)
    assert all(part.get_content_disposition() == "form-data" for part in parts)
    *fields, upload = parts
    read = [(part.get_param("name", header="content-disposition"), part.get_payload(decode=True)) for part in fields]
    assert read == [(key, value.encode()) for key, value in _PROFILE.items()]
    assert all(part.get_param("filename", header="content-disposition") is None for part in fields)
    # compat32 keeps the header's raw UTF-8 bytes as surrogate escapes; decode them before reading the parameters.
    (raw_disposition,) = [value for key, value in upload.raw_items() if key.lower() == "content-disposition"]
    disposition = email.message.Message()
    disposition["Content-Disposition"] = raw_disposition.encode("ascii", "surrogateescape").decode("utf-8")
    assert disposition.get_params(header="content-disposition") == [
        ("form-data", ""),
        ("name", "file"),
        ("filename", _header_filename(name)),
    ]
    assert upload.get_content_type() == mime
    assert upload.get_payload(decode=True) == content


# ── caption cache ───────────────────────────────────────────────────────────

caption_text = st.text(any_char, max_size=30)


@given(final=caption_text, tags=caption_text)
@example(final="a cut-off reply \ud83d", tags="")  # half an emoji: was a UnicodeEncodeError that ended the bake
def test_a_cached_caption_reads_back_as_it_was_written(final: str, tags: str) -> None:
    caption = caption_record({"final_caption": final, "caption_variants": {"identity": final}, "raw_tags": tags})
    with tempfile.TemporaryDirectory(prefix="cache-") as tmp:
        _write_cache(Path(tmp), "ab" * 32, caption)
        assert _read_cache(Path(tmp), "ab" * 32) == caption


# ── caption choice ──────────────────────────────────────────────────────────

IDS = ["0123456789abcdef", "abc123def4567890", "ffffffffffffffff", "0000000000000000"]
# The test's own copy of the rule: lens's six categories plus the three variants it writes beside them.
OPTIONS = [*CATEGORIES, "training", "training_prose", "zeroshot"]
DERIVED = ("caption", "explain", "compare", "facets", "xmp")

blank = st.sampled_from(["", " ", "\n\t"])
variant_values = st.one_of(caption_text, blank, st.none(), st.integers(), st.just(["a list"]))
variant_maps = st.one_of(
    st.dictionaries(st.sampled_from([*OPTIONS, "other"]), variant_values, max_size=5),
    st.none(),
    st.just("identity"),
    st.just([]),
)
profiles = st.one_of(
    st.none(),
    st.fixed_dictionaries(
        {},
        optional={
            "target_style": st.just("photo"),
            "target_backend": st.just("sdxl"),
            "target_category": st.sampled_from(OPTIONS),
            "checkpoint": st.text(max_size=5),
            "unknown": st.integers(),
        },
    ),
)
refines = st.one_of(
    st.none(),
    st.fixed_dictionaries(
        {},
        optional={
            "model": st.text(max_size=5),
            "accepted": st.one_of(st.lists(st.sampled_from(OPTIONS), max_size=2), st.sampled_from(OPTIONS)),
            "skipped": st.text(max_size=5),
        },
    ),
)


def _captions(variants: st.SearchStrategy) -> st.SearchStrategy[dict]:
    """A caption as the bake records one (``caption_record`` and the tape reader fix the field types), with any text."""
    return st.fixed_dictionaries(
        {"final_caption": caption_text, "caption_variants": variants},
        optional={
            "selected_category": st.sampled_from(OPTIONS),
            "raw_tags": st.one_of(caption_text, st.just("red dress, tree, golden hour, 1girl"), st.none()),
            "raw_prose": st.one_of(caption_text, st.just("A woman in a red dress under a tree."), st.none()),
            "backend_name": st.sampled_from(["", "wd14", "hybrid"]),
            "profile": profiles,
            "version": st.just(1),
            "refine": refines,
        },
    )


captions = _captions(variant_maps)
# What the bake wrote beside a caption. A choice replaces the first three and keeps the last.
_BESIDE_THE_CAPTION = {
    "explain": st.just({"from": "the bake"}),
    "facets": st.just({"detail": ["kept"]}),
    "xmp": st.just("xmp/old.xmp"),
    "provenance": st.just({"title": "kept"}),
}
gallery_photos = st.fixed_dictionaries(
    {},
    optional={
        "id": st.one_of(st.sampled_from(IDS), st.none(), st.just(1234567890123456), st.just("not-an-id")),
        "sha256": st.one_of(st.just("ab" * 32), st.just(""), st.none(), st.integers()),
        "caption": st.one_of(captions, st.none(), st.just("a string"), st.just([])),
        **_BESIDE_THE_CAPTION,
    },
)
entries = st.one_of(gallery_photos, st.none(), st.integers(), st.text(max_size=3), st.just([]))
payloads = st.fixed_dictionaries(
    {"photos": st.one_of(st.lists(entries, max_size=6), st.none(), st.just({}), st.just("photos"))},
    optional={
        "queue": st.one_of(st.none(), st.integers(-2, 3), st.booleans(), st.just("3"), st.just(1.5)),
        "source": st.one_of(st.sampled_from(["folder", "tape", "fixture", ""]), st.none(), st.integers()),
        "version": st.just("1.3"),
    },
)


def _as_file(payload: dict) -> tuple[bytes, dict]:
    """The bytes of an ``index.json`` holding *payload*, and *payload* as a reader of those bytes gets it: the same,
    except that a high and a low surrogate side by side are the one character they spell."""
    raw = json.dumps(payload).encode()
    return raw, json.loads(raw)


# (the bytes of index.json or None for no file, the parsed object or None when there is nothing usable)
index_files = st.one_of(
    payloads.map(_as_file),
    st.sampled_from([None, b"", b"{", b"\xff\xfe", b"[]", b"null", b"3", b'"photos"', b"{}"]).map(
        lambda raw: (raw, None)
    ),
)
id_lists = st.lists(
    st.one_of(
        st.sampled_from(IDS),
        st.sampled_from(["deadbeefdeadbeef", "ABCDEF0123456789", "0123456789abcde", "0123456789abcdef0"]),
        st.sampled_from(["0123456789abcdef\n", "", "../../etc/passwd", "None", "not-an-id"]),
        st.none(),
        st.integers(),
        st.just(["0123456789abcdef"]),
        st.text(max_size=5),
    ),
    max_size=8,
)
SPELLINGS = [
    lambda name: name,
    str.upper,
    str.title,
    lambda name: name.replace("_", "-"),
    lambda name: name.replace("_", " "),
    lambda name: f"  {name}\n",
]
# (what the request says, the option it means or None when it names none)
named_options = st.tuples(st.sampled_from(OPTIONS), st.sampled_from(SPELLINGS)).map(
    lambda pair: (pair[1](pair[0]), pair[0])
)
options = st.one_of(
    named_options,
    st.sampled_from(
        ["", "nope", "final", "identity2", "pose__composition", "identity\x00", "__class__", "zero shot"]
    ).map(lambda text: (text, None)),
)

# A gallery as the bake writes one, asked for photos it may hold. The strategies above are nearly always refused
# (about 3 draws in 10,000 get as far as a changed photo), so half the draws are these, and they reach the checks
# on a changed photo. Each photo has most of the variants; up to two entries of any shape sit among the photos.
written_photos = st.fixed_dictionaries(
    {
        "id": st.sampled_from(IDS),
        "caption": _captions(st.dictionaries(st.sampled_from(OPTIONS), caption_text, min_size=6)),
    },
    optional={"sha256": st.sampled_from(["ab" * 32, "cd" * 32]), **_BESIDE_THE_CAPTION},
)
written_payloads = st.fixed_dictionaries(
    {
        "photos": st.tuples(st.lists(written_photos, min_size=1, max_size=4), st.lists(entries, max_size=2)).flatmap(
            lambda lists: st.permutations(lists[0] + lists[1])
        )
    },
    optional={
        "queue": st.sampled_from([0, -1, 2]),
        "source": st.sampled_from(["folder", "tape"]),
        "version": st.just("1.3"),
    },
)
# (the index file, the ids asked for, the option)
choices = st.one_of(
    st.tuples(index_files, id_lists, options),
    st.tuples(written_payloads.map(_as_file), st.lists(st.sampled_from(IDS), min_size=1, max_size=6), named_options),
)

_XML_CHARS = re.compile("[^\\t\\n\\r\\x20-\\ud7ff\\ue000-\\ufffd\\U00010000-\\U0010ffff]")


def xml_text(text: str) -> str:
    """*text* as an XML 1.0 document can carry it: no other control characters, line ends read back as ``\\n``."""
    return _XML_CHARS.sub("", text).replace("\r\n", "\n").replace("\r", "\n")


def xmp_description(path: Path) -> str:
    """The ``dc:description`` text of a sidecar, read with an XML parser."""
    root = ET.fromstring(path.read_text(encoding="utf-8"))
    (description,) = root.iter("{http://purl.org/dc/elements/1.1/}description")
    (item,) = description.iter("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}li")
    return item.text or ""


def _variant(photo: dict, option: str) -> str | None:
    caption = photo.get("caption")
    variants = caption.get("caption_variants") if isinstance(caption, dict) else None
    text = variants.get(option) if isinstance(variants, dict) else None
    return text if isinstance(text, str) and text.strip() else None


def _repeatable(derived: dict, chosen: str) -> dict:
    """*derived* (``explain()``'s result) without what differs between two calls for one caption.

    Lens assembles the ``training`` variants with random tag dropout and an unseeded shuffle. When one of them is
    the chosen caption, the recomposed final caption is random too, and so is whether it matches the recorded one.
    """
    out = _stable(derived)
    if chosen in RANDOM_KEYS:
        out["explain"] = {key: value for key, value in out["explain"].items() if key != "drift"}
        out["compare"] = {
            mode: {key: value for key, value in entry.items() if key != "final_caption"}
            for mode, entry in out["compare"].items()
        }
    return out


def _two_photos(option: str) -> dict:
    """An index of two photos, each with a hash, both raw outputs and its own caption for *option*."""
    caption = {"final_caption": "a", "raw_tags": "red dress, tree, golden hour, 1girl", "raw_prose": "A woman."}
    return {
        "photos": [
            {"id": IDS[0], "sha256": "ab" * 32, "caption": {**caption, "caption_variants": {option: "tree, 1girl"}}},
            {"id": IDS[1], "sha256": "cd" * 32, "caption": {**caption, "caption_variants": {option: "1girl, tree"}}},
        ]
    }


@given(choice=choices)
@example(  # half an emoji in a caption: was a UnicodeEncodeError when the index was written back
    choice=(
        _as_file(
            {"photos": [{"id": IDS[0], "caption": {"final_caption": "a", "caption_variants": {"setting": "b \ud83d"}}}]}
        ),
        [IDS[0]],
        ("setting", "setting"),
    )
)
# Two photos asked for in the reverse of their order in the index, each with tags and prose to recompose.
@example(choice=(_as_file(_two_photos("setting")), [IDS[1], IDS[0]], ("setting", "setting")))
@example(choice=(_as_file(_two_photos("training")), [IDS[1], IDS[0]], ("training", "training")))
def test_caption_choice_changes_only_the_named_photos_or_refuses_with_its_own_error(choice) -> None:
    (raw, payload), ids, (spelled, chosen) = choice
    wanted = list(dict.fromkeys(item for item in ids if isinstance(item, str) and re.fullmatch("[0-9a-f]{16}", item)))
    queue = payload.get("queue") if isinstance(payload, dict) else None
    if chosen is None or not wanted:
        refusal = 400
    elif not isinstance(payload, dict) or not isinstance(payload.get("photos"), list):
        refusal = 404
    elif isinstance(queue, int) and queue > 0:
        refusal = 409
    else:
        refusal = None

    with tempfile.TemporaryDirectory(prefix="choice-") as tmp:
        out = Path(tmp)
        path = out / "index.json"
        if raw is not None:
            path.write_bytes(raw)
        try:
            # Anything but CaptionChoiceError fails the test: the server only answers that one.
            result = choose_final_caption(out, ids, spelled)
        except CaptionChoiceError as exc:
            assert exc.status == refusal
            # A refused choice changes nothing.
            assert (path.read_bytes() if path.exists() else None) == raw
            assert not (out / "xmp").exists()
            return
        assert refusal is None

        before = [photo for photo in payload["photos"] if isinstance(photo, dict)]
        last = {str(photo.get("id")): position for position, photo in enumerate(before)}
        updated = [item for item in wanted if item in last and _variant(before[last[item]], chosen) is not None]
        # Updated plus skipped is every valid id once, each in the order asked.
        assert result["updated"] == updated
        assert [entry["id"] for entry in result["skipped"]] == [item for item in wanted if item not in updated]
        assert all(entry["reason"] for entry in result["skipped"])

        saved = json.loads(path.read_text(encoding="utf-8"))
        assert saved["source"] == str(payload.get("source") or "folder")
        # The queue is still there (a negative count reads as none left); an index without one gets none.
        assert saved.get("queue") == (max(queue, 0) if isinstance(queue, int) else None)
        assert len(saved["photos"]) == len(before)
        cached: dict[str, dict] = {}
        for position, (old, new) in enumerate(zip(before, saved["photos"], strict=True)):
            photo_id = str(old.get("id"))
            if photo_id not in updated or last[photo_id] != position:
                assert new == old  # not named, skipped, or an earlier entry with a repeated id
                continue
            text = _variant(old, chosen)
            profile = {**(old["caption"].get("profile") or {}), "target_category": chosen}
            caption = {**old["caption"], "final_caption": text, "selected_category": chosen, "profile": profile}
            assert new["caption"] == caption
            assert {key: value for key, value in new.items() if key not in DERIVED} == {
                key: value for key, value in old.items() if key not in DERIVED
            }
            # What depends on the caption is what a bake of the new caption writes, sidecar included.
            derived = json.loads(json.dumps(explain(caption)))
            written = {key: new[key] for key in ("explain", "compare", "facets")}
            assert _repeatable(written, chosen) == _repeatable(derived, chosen)
            assert new["xmp"] == f"xmp/{photo_id}.xmp"
            assert xmp_description(out / new["xmp"]) == xml_text(text)
            if isinstance(old.get("sha256"), str) and old["sha256"]:
                cached[photo_id] = {"sha256": old["sha256"], "final_caption": text, "selected_category": chosen}
        # One cache entry for each changed photo that has a hash, in the order asked.
        assert result["cache"] == [cached[item] for item in updated if item in cached]


# ── facet promotion ─────────────────────────────────────────────────────────

EXAMPLE_LISTS = load_facet_lists(Path(explain_mod.__file__).with_name("facet_lists.example.json"))
WORDS = [
    *("red", "dress", "tree", "art", "golden", "hour", "scar", "open", "mouth", "barefoot"),  # ordinary
    *("nude", "sex", "toy", "spread", "legs", "completely", "photo", "watermark", "loli"),  # in the example lists
]
SEPARATORS = [" ", "_", "  ", "__", " _ ", "\t", "\n", "\xa0", "\u2003"]
EDGES = ["", "", " ", "_", "\t", "\xa0"]
CASES = [str.lower, str.upper, str.title]


def _join(words: list[str], seps: list[str]) -> str:
    out = words[0]
    for word, sep in zip(words[1:], seps, strict=False):
        out += sep + word
    return out


spelled_tags = st.builds(
    lambda words, seps, lead, trail, case: case(lead + _join(words, seps) + trail),
    st.lists(st.sampled_from(WORDS), min_size=1, max_size=3),
    st.lists(st.sampled_from(SEPARATORS), min_size=2, max_size=2),
    st.sampled_from(EDGES),
    st.sampled_from(EDGES),
    st.sampled_from(CASES),
)


tag_lists = st.lists(
    st.one_of(spelled_tags, st.text(any_char, max_size=12), st.sampled_from(["", " ", "_", "semi-nude", "analysis"])),
    max_size=10,
)
tag_keys = st.lists(st.sampled_from(WORDS), min_size=1, max_size=3).map("_".join)
facet_lists = st.one_of(
    st.just(EXAMPLE_LISTS),
    st.builds(
        FacetLists,
        meta_tags=st.frozensets(tag_keys, max_size=3),
        blocked_tags=st.frozensets(tag_keys, max_size=3),
        blocked_parts=st.frozensets(st.sampled_from(WORDS), max_size=4),
        extra_category=st.dictionaries(tag_keys, st.sampled_from([*CATEGORIES, "detail"]), max_size=3),
    ),
)


def _words(tag: str) -> list[str]:
    """The words of a tag as a reader sees them: lower case, split at any whitespace or underscore."""
    return [word for word in re.split(r"[\s_]+", tag.lower()) if word]


def _left_out(tag: str, lists: FacetLists) -> bool:
    words = _words(tag)
    name = "_".join(words)
    return (
        not words
        or name in lists.meta_tags
        or name in lists.blocked_tags
        or any(word in lists.blocked_parts for word in words)
    )


@given(tags=tag_lists, lists=facet_lists)
@example(tags=["spread  legs"], lists=EXAMPLE_LISTS)  # a doubled space: was promoted as a new tag
@example(tags=["spread\xa0legs"], lists=EXAMPLE_LISTS)  # a non-breaking space: the same
@example(tags=["red dress", "Red_Dress", " red  dress "], lists=EXAMPLE_LISTS)  # one tag, three spellings
@example(tags=["art\tnude"], lists=EXAMPLE_LISTS)
@example(tags=["analysis", "semi-nude"], lists=EXAMPLE_LISTS)  # whole words only: neither is listed
def test_promoted_facets_leave_out_listed_tags_and_repeat_nothing(tags: list[str], lists: FacetLists) -> None:
    grouped = promote_unclassified(tags, lists)
    assert set(grouped) <= {*CATEGORIES, "detail"}
    terms = [term for group in grouped.values() for term in group]
    # No term is a listed tag or has a listed word in it, however the tag was spaced or cased.
    assert not [term for term in terms if _left_out(term, lists)]
    # Each term is spelled one way (single spaces), so two spellings of a tag cannot both be listed.
    assert all(term == " ".join(_words(term)) for term in terms)
    assert len(set(terms)) == len(terms)
    # Nothing else is dropped: every ordinary tag is a facet, once, in the group its list entry names.
    assert sorted(terms) == sorted({" ".join(_words(tag)) for tag in tags if not _left_out(tag, lists)})
    for group, items in grouped.items():
        assert items
        assert all(lists.extra_category.get(term.replace(" ", "_"), "detail") == group for term in items)


# ── EXIF ────────────────────────────────────────────────────────────────────

_MAKE, _MODEL, _SOFTWARE, _DATETIME = 0x010F, 0x0110, 0x0131, 0x0132
_EXPOSURE, _FNUMBER, _ISO, _DATETIME_ORIGINAL = 0x829A, 0x829D, 0x8827, 0x9003
_FOCAL, _FOCAL_35MM, _LENS_MODEL = 0x920A, 0xA405, 0xA434
_EXIF_IFD, _GPS_IFD = 0x8769, 0x8825
EXIF_KEYS = {
    *("camera", "lens", "focal_length_mm", "focal_length_35mm", "aperture", "exposure_s", "shutter", "iso"),
    *("taken_at", "software"),
}

numbers = st.one_of(
    st.integers(),
    st.integers(0, 2**32 - 1),
    st.floats(),
    st.fractions(),
    st.builds(IFDRational, st.integers(-5, 2**32 - 1), st.integers(0, 2**32 - 1)),  # 1/0 and 0/0 included
)
dates = st.sampled_from(
    [
        *("2024:01:02 03:04:05", "0000:00:00 00:00:00", "2024:02:30 00:00:00", "9999:12:31 23:59:60"),
        *(" 2024:01:02 03:04:05\x00", "2024-01-02 03:04:05", "    :  :     :  :  "),
    ]
)
scalars = st.one_of(st.none(), st.booleans(), numbers, st.text(any_char, max_size=20), st.binary(max_size=20), dates)
tag_values = st.one_of(scalars, st.lists(scalars, max_size=3).map(tuple))
base_tags = st.dictionaries(st.sampled_from([_MAKE, _MODEL, _SOFTWARE, _DATETIME]), tag_values)
sub_tags = st.dictionaries(
    st.sampled_from([_EXPOSURE, _FNUMBER, _ISO, _DATETIME_ORIGINAL, _FOCAL, _FOCAL_35MM, _LENS_MODEL]), tag_values
)
gps_tags = st.dictionaries(st.integers(0, 31), tag_values, min_size=1)


def _image(base: dict, sub: dict, gps: dict) -> Image.Image:
    """An image whose EXIF holds these values as Pillow would hand them over, without writing a file."""
    img = Image.new("RGB", (1, 1))
    exif = img.getexif()
    for tag, value in base.items():
        exif[tag] = value
    exif.get_ifd(_EXIF_IFD).update(sub)
    exif.get_ifd(_GPS_IFD).update(gps)
    return img


def _seconds(label: str) -> float:
    return 1 / int(label[2:-1]) if label.startswith("1/") else float(label[:-1])


@given(base=base_tags, sub=sub_tags, gps=gps_tags)
@example(base={}, sub={_EXPOSURE: 1 / 32000}, gps={1: "N"})  # was an empty shutter label
@example(base={}, sub={_EXPOSURE: Fraction(1, 12800)}, gps={1: "N"})  # was labelled 1/8000s
@example(base={}, sub={_FOCAL: 10**400}, gps={1: "N"})  # an int no float can hold: was an OverflowError
@example(base={_MAKE: "Canon", _MODEL: "Canon EOS R6"}, sub={_ISO: (400, 0)}, gps={2: (51.0, 30.0, 0.0), 4: (0.0, 7.0)})
@example(base={}, sub={_EXPOSURE: IFDRational(1, 0), _FNUMBER: IFDRational(0, 0)}, gps={1: "N"})
def test_read_exif_never_raises_stays_json_safe_and_ignores_gps(base: dict, sub: dict, gps: dict) -> None:
    out = read_exif(_image(base, sub, gps))
    json.dumps(out, allow_nan=False)
    assert set(out) <= EXIF_KEYS
    # Nothing in the GPS IFD changes a single field.
    assert out == read_exif(_image(base, sub, {}))
    assert all(value for key, value in out.items() if isinstance(value, str))
    # The label and the number beside it say the same thing.
    assert "exposure_s" in out or "shutter" not in out
    if out.get("exposure_s", 0) >= 1e-300:
        assert math.isclose(_seconds(out["shutter"]), out["exposure_s"], rel_tol=0.2)


@given(seconds=st.floats())
@example(seconds=5e-324)  # 1/seconds is infinite: was an OverflowError
@example(seconds=1 / 32000)
@example(seconds=0.8)
@example(seconds=0.6)
@example(seconds=0.3)
@example(seconds=30.0)
def test_shutter_label_never_raises_and_reads_back_as_the_exposure(seconds: float) -> None:
    label = _shutter(seconds)
    if not (math.isfinite(seconds) and seconds > 0):
        assert label == ""
        return
    if not label:
        assert seconds < 1e-300  # only an exposure too short to have a reciprocal goes unlabelled
        return
    assert re.fullmatch(r"1/[1-9][0-9]*s|[0-9]+(\.[0-9]+)?(e\+[0-9]+)?s", label)
    assert math.isclose(_seconds(label), seconds, rel_tol=0.2)
