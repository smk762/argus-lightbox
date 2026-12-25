from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import sys
import types

import pytest
from argus_lens.assembly.composer import compose_caption_result
from PIL import Image

from lightbox_bake.cli import main
from lightbox_bake.exif import read_exif
from lightbox_bake.explain import CATEGORIES, explain, target_profile
from lightbox_bake.fixture import SCENES, fixture_records
from lightbox_bake.images import THUMB_MAX, THUMB_WIDTHS, render
from lightbox_bake.index import CaptionChoiceError, build_index, choose_final_caption, regenerate_thumbs, write_gallery
from lightbox_bake.sources import _TAPE_SQL, SourceRecord, tape_records


def _jpeg(exif: Image.Exif | None = None) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), "#336699").save(buf, "JPEG", exif=exif or Image.Exif())
    return buf.getvalue()


def test_exif_is_normalised_and_never_includes_gps() -> None:
    exif = Image.Exif()
    exif[0x010F], exif[0x0110] = "Canon", "Canon EOS R6"
    exif.get_ifd(0x8769).update(
        {0x920A: 50.0, 0x829D: 2.8, 0x829A: 1 / 320, 0x8827: 800, 0x9003: "2025:09:21 07:05:44"}
    )
    exif.get_ifd(0x8825).update({1: "N", 2: (51.0, 30.0, 0.0)})  # GPS IFD
    with Image.open(io.BytesIO(_jpeg(exif))) as img:
        out = read_exif(img)
    assert out == {
        "camera": "Canon EOS R6",  # make not repeated when the model already starts with it
        "focal_length_mm": 50.0,
        "aperture": 2.8,
        "exposure_s": 1 / 320,
        "shutter": "1/320s",
        "iso": 800,
        "taken_at": "2025-09-21T07:05:44",
    }
    assert not any("gps" in k.lower() for k in out)


def test_exif_drops_non_finite_and_zero_values() -> None:
    from PIL.TiffImagePlugin import IFDRational

    exif = Image.Exif()
    exif[0x0110] = "Model X"  # an Exif holding only a sub-IFD is falsy, and _jpeg would drop it
    # A zero denominator reads back as NaN or inf; json.dumps would write the bare token NaN.
    exif.get_ifd(0x8769).update(
        {0x920A: IFDRational(1, 0), 0x829D: IFDRational(0, 0), 0x8827: float("inf"), 0xA405: float("inf")}
    )
    with Image.open(io.BytesIO(_jpeg(exif))) as img:
        out = read_exif(img)
    assert out == {"camera": "Model X"}
    json.dumps(out, allow_nan=False)


def test_exif_absent_is_empty() -> None:
    with Image.open(io.BytesIO(_jpeg())) as img:
        assert read_exif(img) == {}


def test_explain_facets_compare_and_drift() -> None:
    record = next(fixture_records())  # beach sunset: hybrid, one person
    derived = explain(record.caption)
    assert derived["explain"]["drift"] is False
    assert set(derived["compare"]) == {"tags", "prose", "hybrid"}
    assert derived["compare"]["hybrid"]["final_caption"] == record.caption["final_caption"]
    assert "red dress" in derived["facets"]["wardrobe"]
    assert derived["facets"]["people"] == ["one person"]
    assert set(derived["facets"]) <= {*CATEGORIES, "people", "detail"}

    drifted = explain({**record.caption, "final_caption": "an older lens wrote this"})
    assert drifted["explain"]["drift"] is True

    rewritten = explain(
        {
            **record.caption,
            "final_caption": "a checked rewrite of the assembled caption",
            "refine": {"model": "qwen3:8b", "accepted": [record.caption["selected_category"]]},
        }
    )
    assert rewritten["explain"]["drift"] is False
    assert rewritten["explain"]["compaction_notes"][-1] == (
        f"Refined {record.caption['selected_category']} with qwen3:8b."
    )


def test_a_black_and_white_photo_is_recomposed_as_lens_assembled_it() -> None:
    tags, prose = "man, suit, black, white, pose", "A group of men posing in front of a building."
    recorded = compose_caption_result(
        trigger_word="",
        tags=tags,
        prose=prose,
        target_profile=target_profile(None),
        backend_name="hybrid",
        monochrome=True,
    )
    caption = {
        "final_caption": recorded.final_caption,
        "caption_variants": recorded.caption_variants,
        "selected_category": recorded.selected_category,
        "raw_tags": tags,
        "raw_prose": prose,
        "backend_name": "hybrid",
        "monochrome": True,
    }
    derived = explain(caption)
    assert derived["explain"]["drift"] is False
    assert "monochrome" in [t for terms in derived["explain"]["buckets"]["tags"].values() for t in terms]
    assert derived["compare"]["hybrid"]["final_caption"] == recorded.final_caption
    # Without the flag the colour words stay, which is the false drift this guards against.
    del caption["monochrome"]
    assert explain(caption)["explain"]["drift"] is True


def test_unclassified_ordinary_tags_are_filterable_and_sexual_tags_are_not() -> None:
    caption = {
        "final_caption": "",
        "raw_tags": "1girl, solo, carpet, barefoot, open_mouth, kneehighs, pussy, loli, photorealistic, wet ground",
        "raw_prose": "",
        "backend_name": "wd14",
    }
    facets = explain(caption)["facets"]
    assert "carpet" in facets["setting"]
    assert "barefoot" in facets["pose_composition"]
    assert "open mouth" in facets["identity"]
    assert "kneehighs" in facets["wardrobe"]
    assert "wet ground" in facets["detail"]
    listed = {term for terms in facets.values() for term in terms}
    assert "pussy" not in listed
    assert "loli" not in listed
    assert "photorealistic" not in listed


def test_facet_lists_json_overrides_and_a_missing_file_uses_the_example(tmp_path, monkeypatch) -> None:
    caption = {
        "final_caption": "",
        "raw_tags": "carpet, wet ground, photorealistic, pussy, loli",
        "raw_prose": "",
        "backend_name": "wd14",
    }
    custom = tmp_path / "lists.json"
    custom.write_text(
        json.dumps(
            {
                "meta_tags": ["carpet"],
                "blocked_tags": [],
                "blocked_parts": ["pussy", "loli"],
                "extra_category": {"wet_ground": "lighting"},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("FACET_LISTS_JSON", str(custom))
    facets = explain(caption)["facets"]
    listed = {term for terms in facets.values() for term in terms}
    assert "wet ground" in facets["lighting"]
    assert "carpet" not in listed
    assert "photorealistic" in facets["detail"]
    assert "pussy" not in listed and "loli" not in listed

    monkeypatch.setenv("FACET_LISTS_JSON", str(tmp_path / "missing.json"))
    fallback = explain(caption)["facets"]
    assert "carpet" in fallback["setting"]
    assert "wet ground" in fallback["detail"]
    assert "photorealistic" not in {term for terms in fallback.values() for term in terms}


def test_single_source_backend_has_no_compare() -> None:
    by_backend = {r.caption["backend_name"]: r for r in fixture_records()}
    assert explain(by_backend["wd14"].caption)["compare"] == {}
    assert explain(by_backend["florence2"].caption)["compare"] == {}


def test_build_index_writes_renditions_and_prunes(tmp_path) -> None:
    stale = tmp_path / "thumbs" / "deadbeefdeadbeef.webp"
    stale_small = tmp_path / "thumbs" / "240" / "deadbeefdeadbeef.webp"
    stale_small.parent.mkdir(parents=True)
    stale.write_bytes(b"old")
    stale_small.write_bytes(b"old")

    records = list(fixture_records())
    missing = SourceRecord(uri="file:///nope.jpg", caption=records[0].caption, load_bytes=lambda: None)
    broken = SourceRecord(uri="file:///broken.jpg", caption=records[0].caption, load_bytes=lambda: b"not an image")
    stats = build_index([*records, records[0], missing, broken], tmp_path, source="fixture")

    assert stats.baked == len(SCENES)
    assert len(stats.skipped) == 3  # the duplicate, the missing bytes, the unreadable image
    index = json.loads((tmp_path / "index.json").read_text())
    assert index["version"] == "1.5" and index["source"] == "fixture"
    assert index["categories"] == CATEGORIES
    photo = index["photos"][0]
    for key in ("id", "image", "thumb", "width", "height", "color", "caption", "explain", "compare", "facets", "exif"):
        assert key in photo
    assert (tmp_path / photo["image"]).is_file() and (tmp_path / photo["thumb"]).is_file()
    xmp = (tmp_path / photo["xmp"]).read_text()
    assert "red dress" in xmp and photo["caption"]["final_caption"] in xmp
    assert max(photo["width"], photo["height"]) <= 2048
    assert "queue" not in index and not (tmp_path / "status.json").exists()
    assert not stale.exists() and not stale_small.exists()
    assert photo["thumbs"][-1]["src"] == photo["thumb"]
    for entry in photo["thumbs"]:
        with Image.open(tmp_path / entry["src"]) as thumb:
            assert thumb.width == entry["width"]


def test_thumbnail_long_side_is_capped_below_the_detail_image(tmp_path) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (1600, 900), "#224466").save(buf, "JPEG")
    rendition = render(buf.getvalue(), tmp_path, "abcdabcdabcdabcd")
    with Image.open(tmp_path / rendition.thumb) as thumb:
        assert max(thumb.size) <= THUMB_MAX < 1600
    with Image.open(tmp_path / rendition.image) as full:
        assert max(full.size) == 1600


def test_narrower_thumbnails_are_written_by_width(tmp_path) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (1600, 900), "#224466").save(buf, "JPEG")
    landscape = render(buf.getvalue(), tmp_path, "abcdabcdabcdabcd")
    assert [t["width"] for t in landscape.thumbs] == [*THUMB_WIDTHS, THUMB_MAX]
    assert landscape.thumbs[0]["src"] == f"thumbs/{THUMB_WIDTHS[0]}/abcdabcdabcdabcd.webp"
    with Image.open(tmp_path / landscape.thumbs[0]["src"]) as small:
        assert small.size == (240, 135)

    buf = io.BytesIO()
    Image.new("RGB", (900, 1600), "#224466").save(buf, "JPEG")
    portrait = render(buf.getvalue(), tmp_path, "ef01ef01ef01ef01")
    # The 480 thumbnail of a portrait photo is 270 wide, so only narrower widths are added.
    assert [t["width"] for t in portrait.thumbs] == [240, 270]


def test_regenerate_thumbs_keeps_everything_else(tmp_path) -> None:
    blobs = tmp_path / "blobs"
    blobs.mkdir()
    records = []
    for i, colour in enumerate(("#224466", "#664422")):
        buf = io.BytesIO()
        Image.new("RGB", (1200 - i * 400, 800), colour).save(buf, "JPEG")
        raw = buf.getvalue()
        sha = hashlib.sha256(raw).hexdigest()
        (blobs / sha).write_bytes(raw)
        base = next(iter(fixture_records()))
        records.append(SourceRecord(uri=f"file:///{i}.jpg", caption=base.caption, load_bytes=lambda raw=raw: raw))
    out = tmp_path / "out"
    build_index(records, out, source="tape")
    index = json.loads((out / "index.json").read_text())
    # An index from before 1.2: no thumbs, no narrow files.
    index["version"] = "1.1"
    for photo in index["photos"]:
        del photo["thumbs"]
    (out / "index.json").write_text(json.dumps(index))
    shutil.rmtree(out / "thumbs" / "240")
    shutil.rmtree(out / "thumbs" / "360")
    xmp_before = {p.name: p.read_bytes() for p in (out / "xmp").iterdir()}
    thumb_before = {p.name: p.read_bytes() for p in (out / "thumbs").glob("*.webp")}

    (blobs / index["photos"][1]["sha256"]).write_bytes(b"tampered")
    updated, skipped = regenerate_thumbs(out, blobs)

    assert updated == 1 and len(skipped) == 1
    after = json.loads((out / "index.json").read_text())
    assert after["version"] == "1.5" and after["generated_at"] == index["generated_at"]
    first, second = after["photos"]
    assert list(first)[: list(first).index("thumbs") + 1][-2:] == ["thumb", "thumbs"]
    assert [t["width"] for t in first["thumbs"]] == [240, 360, 480]
    assert all((out / t["src"]).is_file() for t in first["thumbs"])
    assert "thumbs" not in second
    stripped = [{k: v for k, v in p.items() if k != "thumbs"} for p in after["photos"]]
    assert stripped == index["photos"]
    assert {p.name: p.read_bytes() for p in (out / "xmp").iterdir()} == xmp_before
    assert {p.name: p.read_bytes() for p in (out / "thumbs").glob("*.webp")} == thumb_before


def test_tape_records_maps_lineage_rows(monkeypatch, tmp_path) -> None:
    img = tmp_path / "a.jpg"
    img.write_bytes(_jpeg())
    row = (str(img), "ab" * 32, {"license": "CC0-1.0", "author": "Ada", "internal": "x"},
           "final", {"identity": "final"}, "1girl, red dress", "A woman.", "hybrid",
           {"target_category": "wardrobe"}, 2,
           {"refine": {"model": "qwen3:4b-instruct", "accepted": ["wardrobe"], "extra": 1},
            "backends": {"tag": "ram", "tag_model": "xinyu1205/recognize-anything-plus-model", "prose": "openai-compat",
                         "prose_model": "qwen3-vl:8b-instruct", "prompt_preset": "straightforward", "base_url": "x"},
            "monochrome": True},
           {"prose_prompt": "straightforward", "lens_version": "0.17.0"})  # fmt: skip
    executed = {}

    class Cursor:
        def execute(self, sql, params):
            executed["sql"], executed["params"] = sql, params

        def fetchall(self):
            return [row]

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def cursor(self):
            return self

        execute, fetchall = Cursor.execute, Cursor.fetchall

    class NullBlobs:
        def get(self, key):
            return None

    monkeypatch.setitem(sys.modules, "psycopg", types.SimpleNamespace(connect=lambda url: Conn()))
    monkeypatch.setattr("argus_cortex.store.open_blob_store", lambda: NullBlobs())

    [record] = tape_records("postgresql://x", dataset="demo", limit=5)
    # One constant query whatever the arguments: the dataset and the limit only ever travel as bind parameters.
    assert executed["sql"] is _TAPE_SQL and executed["params"] == {"dataset": "demo", "limit": 5}
    assert record.provenance == {"license": "CC0-1.0", "author": "Ada"}
    assert record.caption["selected_category"] == "wardrobe"
    assert record.caption["caption_variants"] == {"identity": "final"}
    assert record.caption["refine"] == {"model": "qwen3:4b-instruct", "accepted": ["wardrobe"]}  # from caption.metadata
    assert record.caption["backends"] == {  # from caption.metadata, lens's five fields only
        "tag": "ram",
        "tag_model": "xinyu1205/recognize-anything-plus-model",
        "prose": "openai-compat",
        "prose_model": "qwen3-vl:8b-instruct",
        "prompt_preset": "straightforward",
    }
    assert record.caption["monochrome"] is True
    assert record.load_bytes() == img.read_bytes()  # blob store miss falls back to the local uri
    assert record.caption["lens_version"] == "0.17.0"  # from caption.params: the lens that captioned, not this one
    assert record.params == {"prose_prompt": "straightforward", "lens_version": "0.17.0"}

    list(tape_records("postgresql://x", limit=0))  # zero means none, not "no limit"
    assert executed["sql"] is _TAPE_SQL and executed["params"] == {"dataset": None, "limit": 0}

    list(tape_records("postgresql://x", dataset="x'); DROP TABLE caption; --"))
    assert executed["sql"] is _TAPE_SQL and executed["params"] == {
        "dataset": "x'); DROP TABLE caption; --",
        "limit": None,
    }


def test_build_index_records_params_only_when_every_photo_agrees(tmp_path) -> None:
    records = list(fixture_records())[:2]
    for record in records:
        record.params = {"prose_model": "qwen3-vl:2b-instruct", "prose_prompt": "straightforward"}
    build_index(records, tmp_path, source="tape")
    index = json.loads((tmp_path / "index.json").read_text())
    assert index["caption_params"] == {"prose_model": "qwen3-vl:2b-instruct", "prose_prompt": "straightforward"}

    records[1].params = {"prose_model": "qwen3-vl:2b-instruct", "prose_prompt": "detailed"}
    build_index(records, tmp_path, source="tape")
    assert "caption_params" not in json.loads((tmp_path / "index.json").read_text())


def test_provenance_maps_quarry_spelling() -> None:
    from lightbox_bake.sources import _provenance

    meta = {"licence": "PD", "attribution": "F. Schmutzer", "title": "Einstein.jpg", "rel_path": "x/y.jpg"}
    uri = "https://commons.wikimedia.org/wiki/File:Einstein.jpg"
    assert _provenance(meta, uri) == {
        "license": "PD",
        "author": "F. Schmutzer",
        "source_url": uri,
        "title": "Einstein.jpg",
    }
    assert _provenance({"license": "CC0", "licence": "PD"}, "/local/a.jpg") == {"license": "CC0"}
    assert _provenance({"attribution": "EN NOIR &amp; BLANC"}, "/a.jpg") == {"author": "EN NOIR & BLANC"}


def test_provenance_urls_from_the_tape_are_published_only_when_http(monkeypatch, tmp_path) -> None:
    """Quarry copies these fields from third-party pages, so index.json must not carry a ``javascript:`` link."""
    img = tmp_path / "p.jpg"
    img.write_bytes(_jpeg())
    page = "https://commons.wikimedia.org/wiki/File:A.jpg"

    def bake(uri: str, meta: dict) -> dict:
        row = (uri, hashlib.sha256(img.read_bytes()).hexdigest(), meta, "final", {}, "", "", "ram", {}, 1, {}, {})
        conn = types.SimpleNamespace(execute=lambda sql, params: None, fetchall=lambda: [row])
        conn.cursor = lambda: contextlib.nullcontext(conn)
        psycopg = types.SimpleNamespace(connect=lambda url: contextlib.nullcontext(conn))
        blobs = types.SimpleNamespace(get=lambda key: img.read_bytes())
        monkeypatch.setitem(sys.modules, "psycopg", psycopg)
        monkeypatch.setattr("argus_cortex.store.open_blob_store", lambda: blobs)
        build_index(tape_records("postgresql://x"), tmp_path / "out", source="tape")
        [photo] = json.loads((tmp_path / "out" / "index.json").read_text())["photos"]
        return photo["provenance"]

    for bad in (
        "javascript:alert(1)",
        " JavaScript:alert(1)",
        "java\nscript:alert(1)",
        "javascript&#58;alert(1)",  # the bake unescapes HTML, so the check has to come after that
        "data:text/html,<script>alert(1)</script>",
        "//evil.example/x",
        "https:",
        "http://[bad",
        ["https://example.com/"],
    ):
        meta = {"author": "Ada", "author_url": bad, "licence": "PD", "licence_url": bad, "source_url": bad}
        assert bake(str(img), meta) == {"author": "Ada", "license": "PD"}, bad
        assert bake(page, meta) == {"author": "Ada", "license": "PD", "source_url": page}, bad

    good = {
        "author_url": "http://example.com/a?x=1&amp;y=2",
        "license_url": "HTTPS://example.com/l",
        "source_url": page,
    }
    assert bake(str(img), good) == {**good, "author_url": "http://example.com/a?x=1&y=2"}


def _gallery_photo(photo_id: str, caption: dict) -> dict:
    return {
        "id": photo_id,
        "sha256": photo_id + ("ab" * 24),
        "image": f"images/{photo_id}.webp",
        "thumb": f"thumbs/{photo_id}.webp",
        "xmp": f"xmp/{photo_id}.xmp",
        "width": 4,
        "height": 3,
        "color": "#000000",
        "caption": caption,
        "explain": {},
        "compare": {},
        "facets": {},
        "exif": {},
        "provenance": {},
    }


def test_choose_final_caption_promotes_an_existing_variant(tmp_path) -> None:
    record = next(item for item in fixture_records() if item.caption["caption_variants"].get("pose_composition"))
    pose = record.caption["caption_variants"]["pose_composition"]
    chosen_id = "abc123def4567890"
    other_id = "0123456789abcdef"
    other = {**record.caption, "final_caption": "leave this", "selected_category": "identity"}
    write_gallery(
        tmp_path,
        [_gallery_photo(chosen_id, record.caption), _gallery_photo(other_id, other)],
        source="folder",
        queue=0,
    )

    result = choose_final_caption(tmp_path, [chosen_id, "deadbeefdeadbeef"], "pose_composition")

    assert result["updated"] == [chosen_id]
    assert result["skipped"] == [{"id": "deadbeefdeadbeef", "reason": "not in this gallery"}]
    saved = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    updated = next(photo for photo in saved["photos"] if photo["id"] == chosen_id)
    untouched = next(photo for photo in saved["photos"] if photo["id"] == other_id)
    assert updated["caption"]["final_caption"] == pose
    assert updated["caption"]["selected_category"] == "pose_composition"
    assert updated["caption"]["profile"]["target_category"] == "pose_composition"
    assert untouched["caption"]["final_caption"] == "leave this"
    assert pose in (tmp_path / "xmp" / f"{chosen_id}.xmp").read_text(encoding="utf-8")


def test_choose_final_caption_refuses_a_live_bake_and_an_unknown_option(tmp_path) -> None:
    record = next(iter(fixture_records()))
    photo_id = "abc123def4567890"
    write_gallery(tmp_path, [_gallery_photo(photo_id, record.caption)], source="folder", queue=2)
    try:
        choose_final_caption(tmp_path, [photo_id], "setting")
    except CaptionChoiceError as exc:
        assert exc.status == 409
    else:
        raise AssertionError("expected the live bake to refuse the change")
    saved = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    assert saved["photos"][0]["caption"]["final_caption"] == record.caption["final_caption"]

    write_gallery(tmp_path, [_gallery_photo(photo_id, record.caption)], source="folder", queue=0)
    try:
        choose_final_caption(tmp_path, [photo_id], "not-a-category")
    except CaptionChoiceError as exc:
        assert exc.status == 400
    else:
        raise AssertionError("expected an unknown option to be refused")


def test_cli_fixture(tmp_path, capsys) -> None:
    assert main(["fixture", "--out", str(tmp_path)]) == 0
    assert f"baked {len(SCENES)} photos" in capsys.readouterr().out


def _solid(color: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buf, "JPEG")
    return buf.getvalue()


def test_fixture_jpegs_carry_the_exif_sub_ifd() -> None:
    from lightbox_bake.fixture import _draw

    with Image.open(io.BytesIO(_draw(SCENES[0]))) as img:
        sub = img.getexif().get_ifd(0x8769)
    assert {0x920A, 0x829D, 0x829A, 0x8827, 0x9003} <= set(sub)


def test_shutter_labels_slow_sub_second_speeds_as_decimals() -> None:
    from lightbox_bake.exif import _shutter

    assert _shutter(1 / 250) == "1/250s"
    assert _shutter(1 / 3) == "1/3s"
    assert _shutter(0.5) == "1/2s"
    assert _shutter(0.8) == "0.8s"
    assert _shutter(0.6) == "0.6s"
    assert _shutter(0.4) == "0.4s"
    assert _shutter(2.0) == "2s"
    assert _shutter(float("inf")) == "" and _shutter(float("nan")) == ""


def test_refine_accepted_that_is_not_a_list() -> None:
    record = next(fixture_records())
    one = explain({**record.caption, "refine": {"model": "m", "accepted": "identity"}})
    assert one["explain"]["compaction_notes"][-1] == "Refined identity with m."
    bad = explain({**record.caption, "refine": {"model": "m", "accepted": 3}})
    assert not any(note.startswith("Refined") for note in bad["explain"]["compaction_notes"])


def _record(raw: bytes, **kw) -> SourceRecord:
    base = next(iter(fixture_records()))
    return SourceRecord(uri=kw.pop("uri", "file:///x.jpg"), caption=base.caption, load_bytes=lambda: raw, **kw)


def test_render_photo_ids_come_from_the_bytes(tmp_path) -> None:
    from lightbox_bake.index import render_photo

    raw = _jpeg()
    sha = hashlib.sha256(raw).hexdigest()
    photo, reason = render_photo(_record(raw, sha256=sha.upper()), tmp_path)
    assert reason is None and photo["id"] == sha[:16]
    # Deep enough that a four-level climb still lands inside tmp_path, where the snapshot can see it.
    out = tmp_path / "a" / "b" / "c" / "d"
    before = sorted(tmp_path.rglob("*"))
    photo, reason = render_photo(_record(raw, sha256="../../../../etc/x" + "0" * 48), out)
    assert photo is None and "do not match" in reason
    assert sorted(tmp_path.rglob("*")) == before


def test_render_photo_skips_a_decompression_bomb(tmp_path, monkeypatch) -> None:
    from lightbox_bake.index import render_photo

    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)  # 32x24 is over twice this: an error, not a warning
    photo, reason = render_photo(_record(_jpeg()), tmp_path)
    assert photo is None and "unreadable image" in reason


def test_read_photos_tolerates_an_index_that_is_not_utf8(tmp_path) -> None:
    from lightbox_bake.index import read_photos

    (tmp_path / "index.json").write_bytes(b'{"photos": [\xff\xfe]}')
    assert read_photos(tmp_path) == []


def test_a_failed_bake_keeps_the_published_gallery(tmp_path) -> None:
    first = [_record(_solid("#112233")), _record(_solid("#445566"))]
    build_index(first, tmp_path, source="tape")
    before = json.loads((tmp_path / "index.json").read_text())
    ids = [p["id"] for p in before["photos"]]
    shas = [p["sha256"] for p in before["photos"]]

    # Every record fails (the blob store is down): nothing is pruned or rewritten.
    down = [SourceRecord(uri=f"file:///{i}.jpg", sha256=sha, caption=first[0].caption, load_bytes=lambda: None)
            for i, sha in enumerate(shas)]  # fmt: skip
    stats = build_index(down, tmp_path, source="tape")
    assert stats.baked == 0
    assert json.loads((tmp_path / "index.json").read_text()) == before
    assert all((tmp_path / "thumbs" / f"{i}.webp").is_file() for i in ids)
    assert build_index([], tmp_path, source="tape").baked == 0
    assert json.loads((tmp_path / "index.json").read_text()) == before

    # One fails, one renders: the failed one keeps its previous entry and files.
    build_index([first[0], down[1]], tmp_path, source="tape")
    after = json.loads((tmp_path / "index.json").read_text())
    assert sorted(p["id"] for p in after["photos"]) == sorted(ids)
    assert (tmp_path / "images" / f"{ids[1]}.webp").is_file()


def test_a_failed_index_write_keeps_the_files_the_old_index_names(tmp_path, monkeypatch) -> None:
    import lightbox_bake.index as index_mod

    records = list(fixture_records())
    build_index(records, tmp_path, source="fixture")
    old = json.loads((tmp_path / "index.json").read_text())

    def fail(dest, payload):
        raise OSError("disk full")

    monkeypatch.setattr(index_mod, "_atomic_json", fail)
    with pytest.raises(OSError):
        build_index(records[:1], tmp_path, source="fixture")
    assert json.loads((tmp_path / "index.json").read_text()) == old
    for photo in old["photos"]:
        for src in [photo["image"], photo["thumb"], *(t["src"] for t in photo["thumbs"])]:
            assert (tmp_path / src).is_file(), src


def test_write_gallery_without_a_queue_drops_a_stale_status(tmp_path) -> None:
    write_gallery(tmp_path, [], source="folder", queue=3)
    assert (tmp_path / "status.json").is_file()
    write_gallery(tmp_path, [], source="fixture")
    assert not (tmp_path / "status.json").exists()


def test_upsert_photo_drops_the_old_entry_when_a_rerender_fails(tmp_path) -> None:
    from lightbox_bake.index import upsert_photo

    raw = _jpeg()
    sha = hashlib.sha256(raw).hexdigest()
    assert upsert_photo(tmp_path, _record(raw, sha256=sha), source="folder", queue=0) is None
    assert len(json.loads((tmp_path / "index.json").read_text())["photos"]) == 1
    gone = SourceRecord(uri="x.jpg", sha256=sha, caption=_record(raw).caption, load_bytes=lambda: None)
    assert upsert_photo(tmp_path, gone, source="folder", queue=0) is not None
    assert json.loads((tmp_path / "index.json").read_text())["photos"] == []


def test_regenerate_thumbs_skips_a_photo_whose_thumb_is_missing(tmp_path) -> None:
    blobs = tmp_path / "blobs"
    blobs.mkdir()
    out = tmp_path / "out"
    raws = [_solid("#224466"), _solid("#664422")]
    for raw in raws:
        (blobs / hashlib.sha256(raw).hexdigest()).write_bytes(raw)
    build_index([_record(raw) for raw in raws], out, source="tape")
    index = json.loads((out / "index.json").read_text())
    (out / index["photos"][0]["thumb"]).unlink()
    del index["photos"][1]["thumb"]
    (out / "index.json").write_text(json.dumps(index))
    updated, skipped = regenerate_thumbs(out, blobs)
    assert updated == 0 and len(skipped) == 2
    assert len(json.loads((out / "index.json").read_text())["photos"]) == 2


def test_local_path_decodes_file_uris_and_reads_drive_letters(tmp_path, monkeypatch) -> None:
    from lightbox_bake.sources import _local_path

    spaced = tmp_path / "my photo#1.jpg"
    spaced.write_bytes(b"x")
    assert _local_path(spaced.as_uri()) == spaced
    assert _local_path(f"file://localhost{spaced.as_uri()[len('file://') :]}") == spaced
    assert _local_path(f"file://otherhost{spaced}") is None
    # On Windows "C:/a.jpg" is absolute; here it is relative to the working directory, which is enough to
    # show it is read as a path rather than as a URI with scheme "c".
    monkeypatch.chdir(tmp_path)
    (tmp_path / "C:").mkdir()
    (tmp_path / "C:" / "a.jpg").write_bytes(b"x")
    assert _local_path("C:/a.jpg") is not None


def _solid(color: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buf, "JPEG")
    return buf.getvalue()


def _record(raw: bytes, *, sha256: str | None = None) -> SourceRecord:
    caption = next(iter(fixture_records())).caption
    return SourceRecord(uri="photo.jpg", sha256=sha256, caption=caption, load_bytes=lambda: raw)


def test_finish_gallery_and_upsert_photo_wait_for_index_lock(tmp_path) -> None:
    import fcntl
    import threading

    from lightbox_bake.index import finish_gallery, upsert_photo

    raw1, raw2 = _solid("#112233"), _solid("#445566")
    sha1, sha2 = hashlib.sha256(raw1).hexdigest(), hashlib.sha256(raw2).hexdigest()
    assert upsert_photo(tmp_path, _record(raw1, sha256=sha1), source="folder", queue=0) is None

    lock_path = tmp_path / ".index.lock"
    with lock_path.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        thread = threading.Thread(target=finish_gallery, args=(tmp_path,), kwargs={"source": "folder"})
        thread.start()
        thread.join(timeout=0.15)
        try:
            assert thread.is_alive(), "finish_gallery did not wait for .index.lock"
            index = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
            index["photos"][0]["caption"]["final_caption"] = "chosen-caption"
            (tmp_path / "index.json").write_text(json.dumps(index), encoding="utf-8")
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            thread.join(timeout=5)
    after_finish = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    assert after_finish["photos"][0]["caption"]["final_caption"] == "chosen-caption"

    with lock_path.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        thread = threading.Thread(
            target=upsert_photo, args=(tmp_path, _record(raw2, sha256=sha2)), kwargs={"source": "folder", "queue": 0}
        )
        thread.start()
        thread.join(timeout=0.15)
        try:
            assert thread.is_alive(), "upsert_photo did not wait for .index.lock"
            index = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
            index["photos"][0]["caption"]["final_caption"] = "chosen-again"
            (tmp_path / "index.json").write_text(json.dumps(index), encoding="utf-8")
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            thread.join(timeout=5)
    after_upsert = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in after_upsert["photos"]}
    assert by_id[sha1[:16]]["caption"]["final_caption"] == "chosen-again"
    assert sha2[:16] in by_id


def test_write_gallery_without_queue_waits_for_index_lock(tmp_path) -> None:
    import fcntl
    import threading

    lock_path = tmp_path / ".index.lock"
    with lock_path.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        thread = threading.Thread(target=write_gallery, args=(tmp_path, []), kwargs={"source": "fixture"})
        thread.start()
        thread.join(timeout=0.15)
        try:
            assert thread.is_alive(), "write_gallery without queue did not wait for .index.lock"
            assert not (tmp_path / "index.json").exists(), "write_gallery wrote index.json while .index.lock was held"
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            thread.join(timeout=5)
        assert not thread.is_alive(), "write_gallery did not finish after .index.lock was released"
    assert (tmp_path / "index.json").is_file()


def test_atomic_json_fsyncs_unique_temp_before_replace(tmp_path, monkeypatch) -> None:
    import os
    from pathlib import Path

    events: list[tuple] = []
    fd_names: dict[int, str] = {}
    real_open = os.open
    real_fsync = os.fsync
    real_replace = Path.replace

    def spy_open(path: str | bytes | os.PathLike[str] | os.PathLike[bytes], *args, **kwargs) -> int:
        fd = real_open(path, *args, **kwargs)
        fd_names[fd] = Path(os.fsdecode(path)).name
        return fd

    def spy_fsync(fd: int) -> None:
        events.append(("fsync", fd_names.get(fd)))
        real_fsync(fd)

    def spy_replace(self: Path, target: Path | str) -> Path:
        events.append(("replace", self.name, Path(target).name))
        return real_replace(self, target)

    monkeypatch.setattr(os, "open", spy_open)
    monkeypatch.setattr(os, "fsync", spy_fsync)
    monkeypatch.setattr(Path, "replace", spy_replace)

    write_gallery(tmp_path, [], source="folder", queue=0)
    index_replace = next(i for i, e in enumerate(events) if e[0] == "replace" and e[2] == "index.json")
    temp_name = events[index_replace][1]
    assert temp_name != "index.json.tmp"
    assert any(e == ("fsync", temp_name) for e in events[:index_replace]), (
        f"expected fsync of {temp_name} before replace, got {events}"
    )


def test_regenerate_thumbs_refuses_traversal_in_sha256_and_thumb_path(tmp_path) -> None:
    blobs = tmp_path / "blobs"
    blobs.mkdir()
    out = tmp_path / "out"
    (out / "thumbs").mkdir(parents=True)

    raw = _jpeg()
    sha = hashlib.sha256(raw).hexdigest()
    outside_img = tmp_path / "outside.jpg"
    outside_img.write_bytes(raw)
    (blobs / sha).symlink_to(outside_img)

    # Also build a distinct valid blob + real thumb outside out/ to verify thumb path traversal is refused.
    good_buf = io.BytesIO()
    Image.new("RGB", (64, 48), "#aa3344").save(good_buf, "JPEG")
    good_raw = good_buf.getvalue()
    good_sha = hashlib.sha256(good_raw).hexdigest()
    assert good_sha != sha
    (blobs / good_sha).write_bytes(good_raw)
    outside_thumb = tmp_path / "outside.webp"
    Image.new("RGB", (480, 360), "#336699").save(outside_thumb, "WEBP")
    inside_thumb = out / "thumbs" / "0123456789abcdef.webp"
    Image.new("RGB", (480, 360), "#336699").save(inside_thumb, "WEBP")

    index = {
        "version": "1.1",
        "generated_at": "2026-01-01T00:00:00+00:00",
        "source": "tape",
        "lens_version": "0.19.1",
        "categories": CATEGORIES,
        "photos": [
            {"id": "0123456789abcdef", "sha256": sha, "thumb": "thumbs/0123456789abcdef.webp"},
            {"id": "fedcba9876543210", "sha256": good_sha, "thumb": "../outside.webp"},
            {"id": "../bad", "sha256": good_sha, "thumb": "thumbs/0123456789abcdef.webp"},
        ],
    }
    (out / "index.json").write_text(json.dumps(index), encoding="utf-8")

    updated, skipped = regenerate_thumbs(out, blobs)
    assert updated == 0
    assert len(skipped) == 3


def test_regenerate_thumbs_preserves_concurrent_caption_choice_and_added_photo(tmp_path, monkeypatch) -> None:
    import lightbox_bake.index as index_mod

    blobs = tmp_path / "blobs"
    blobs.mkdir()
    out = tmp_path / "out"
    (out / "images").mkdir(parents=True)
    (out / "thumbs").mkdir(parents=True)
    (out / "xmp").mkdir(parents=True)

    buf1 = io.BytesIO()
    Image.new("RGB", (64, 48), "#114477").save(buf1, "JPEG")
    raw1 = buf1.getvalue()
    sha1 = hashlib.sha256(raw1).hexdigest()
    id1 = sha1[:16]
    (blobs / sha1).write_bytes(raw1)
    Image.new("RGB", (480, 360), "#114477").save(out / "thumbs" / f"{id1}.webp", "WEBP")
    Image.new("RGB", (480, 360), "#114477").save(out / "images" / f"{id1}.webp", "WEBP")

    buf2 = io.BytesIO()
    Image.new("RGB", (64, 48), "#882233").save(buf2, "JPEG")
    raw2 = buf2.getvalue()
    sha2 = hashlib.sha256(raw2).hexdigest()
    id2 = sha2[:16]
    added_img = out / "images" / f"{id2}.webp"
    added_img.write_bytes(b"new-photo")

    index = {
        "version": "1.1",
        "generated_at": "2026-01-01T00:00:00+00:00",
        "source": "folder",
        "lens_version": "0.19.1",
        "categories": CATEGORIES,
        "photos": [
            {
                "id": id1,
                "sha256": sha1,
                "image": f"images/{id1}.webp",
                "thumb": f"thumbs/{id1}.webp",
                "caption": {"final_caption": "old caption", "selected_category": "identity"},
            }
        ],
    }
    (out / "index.json").write_text(json.dumps(index), encoding="utf-8")

    real_thumb_set = index_mod.thumb_set

    def concurrent_update(img, out_dir, photo_id, thumb_width):
        # Simulate a concurrent caption choice and newly added photo landing while thumbs are resizing.
        cur = json.loads((out_dir / "index.json").read_text(encoding="utf-8"))
        cur["photos"][0]["caption"]["final_caption"] = "concurrent choice"
        cur["photos"].append(
            {
                "id": id2,
                "sha256": sha2,
                "image": f"images/{id2}.webp",
                "thumb": f"thumbs/{id2}.webp",
                "caption": {"final_caption": "added"},
            }
        )
        (out_dir / "index.json").write_text(json.dumps(cur), encoding="utf-8")
        return real_thumb_set(img, out_dir, photo_id, thumb_width)

    monkeypatch.setattr(index_mod, "thumb_set", concurrent_update)
    updated, skipped = regenerate_thumbs(out, blobs)
    assert updated == 1 and skipped == []

    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in after["photos"]}
    assert by_id[id1]["caption"]["final_caption"] == "concurrent choice"
    assert by_id[id1].get("thumbs")
    assert id2 in by_id
    assert added_img.is_file()


def test_regenerate_thumbs_skips_entry_missing_thumb_key(tmp_path, monkeypatch) -> None:
    import lightbox_bake.index as index_mod

    blobs = tmp_path / "blobs"
    blobs.mkdir()
    out = tmp_path / "out"
    (out / "thumbs").mkdir(parents=True)

    buf = io.BytesIO()
    Image.new("RGB", (64, 48), "#225588").save(buf, "JPEG")
    raw = buf.getvalue()
    sha = hashlib.sha256(raw).hexdigest()
    photo_id = sha[:16]
    (blobs / sha).write_bytes(raw)
    Image.new("RGB", (480, 360), "#225588").save(out / "thumbs" / f"{photo_id}.webp", "WEBP")
    old_thumbs = [{"src": f"thumbs/240/{photo_id}.webp", "width": 240}]

    index = {
        "version": "1.1",
        "generated_at": "2026-01-01T00:00:00+00:00",
        "source": "folder",
        "lens_version": "0.19.1",
        "categories": CATEGORIES,
        "photos": [{"id": photo_id, "sha256": sha, "thumb": f"thumbs/{photo_id}.webp", "thumbs": old_thumbs}],
    }
    (out / "index.json").write_text(json.dumps(index), encoding="utf-8")

    real_thumb_set = index_mod.thumb_set

    def drop_thumb(img, out_dir, pid, thumb_width):
        res = real_thumb_set(img, out_dir, pid, thumb_width)
        cur = json.loads((out_dir / "index.json").read_text(encoding="utf-8"))
        cur["photos"][0].pop("thumb", None)
        (out_dir / "index.json").write_text(json.dumps(cur), encoding="utf-8")
        return res

    monkeypatch.setattr(index_mod, "thumb_set", drop_thumb)
    updated, skipped = regenerate_thumbs(out, blobs)
    assert updated == 0 and skipped == []
    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert after["photos"][0]["thumbs"] == old_thumbs
