from __future__ import annotations

import io
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from PIL import Image

import lightbox_bake.folder as folder_mod
from lightbox_bake.cli import main
from lightbox_bake.fixture import fixture_records
from lightbox_bake.folder import caption_record, iter_images, remember_caption_choice
from lightbox_bake.index import write_gallery
from lightbox_bake.serve import _resolve, make_handler, trusted_hosts


def _jpeg(color: str = "#448866") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), color).save(buf, "JPEG")
    return buf.getvalue()


def _wait_for(url: str) -> None:
    for _ in range(50):
        try:
            urlopen(url, timeout=0.2).read()
            return
        except OSError:
            time.sleep(0.05)
    raise AssertionError(f"server did not accept connections: {url}")


def _lens_payload() -> dict:
    caption = next(fixture_records()).caption
    keys = ("final_caption", "caption_variants", "selected_category", "raw_tags", "raw_prose", "backend_name")
    return {key: caption[key] for key in keys}


def test_prune_cache_keeps_this_folder_and_a_profile_suffix(tmp_path) -> None:
    from lightbox_bake.folder import prune_cache

    sha = "ab" * 32
    (tmp_path / f"{sha}.json").write_text("{}", encoding="utf-8")
    (tmp_path / f"{sha}.qwen.json").write_text("{}", encoding="utf-8")
    other = tmp_path / f"{'cd' * 32}.json"
    other.write_text("{}", encoding="utf-8")
    assert prune_cache(tmp_path, {sha}) == 1
    assert (tmp_path / f"{sha}.json").is_file()
    assert (tmp_path / f"{sha}.qwen.json").is_file()
    assert not other.exists()


def test_purge_command_clears_gallery_and_cache(tmp_path) -> None:
    root = tmp_path / "state"
    (root / "data").mkdir(parents=True)
    (root / "cache").mkdir()
    (root / "data" / "index.json").write_text("{}", encoding="utf-8")
    (root / "cache" / "abc.json").write_text("{}", encoding="utf-8")
    assert main(["purge", "--root", str(root)]) == 0
    assert not (root / "data" / "index.json").exists()
    assert not (root / "cache" / "abc.json").exists()
    assert (root / "data").is_dir()
    assert (root / "cache").is_dir()


def test_caption_cache_keeps_hybrid_names_and_separates_another_profile(tmp_path, monkeypatch) -> None:
    from lightbox_bake.folder import _cache_file

    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    assert _cache_file(tmp_path, "abc").name == "abc.json"
    monkeypatch.setenv("CAPTION_CACHE_KEY", "qwen3-vl:8b-instruct")
    name = _cache_file(tmp_path, "abc").name
    assert name.startswith("abc.qwen3-vl_8b-instruct-") and name.endswith(".json")
    # Keys that read the same once sanitised still get their own files.
    monkeypatch.setenv("CAPTION_CACHE_KEY", "qwen3-vl/8b-instruct")
    assert _cache_file(tmp_path, "abc").name != name
    monkeypatch.setenv("CAPTION_CACHE_KEY", "///")
    punct = _cache_file(tmp_path, "abc").name
    monkeypatch.setenv("CAPTION_CACHE_KEY", ":::")
    assert _cache_file(tmp_path, "abc").name != punct


def test_caption_cache_still_reads_a_file_named_the_0_1_0_way(tmp_path, monkeypatch) -> None:
    from lightbox_bake.folder import _read_cache, _write_cache

    monkeypatch.setenv("CAPTION_CACHE_KEY", "qwen3-vl:8b-instruct")
    sha = "cd" * 32
    recorded = caption_record(_lens_payload())
    _write_cache(tmp_path, sha, recorded)
    written = next(tmp_path.glob(f"{sha}.*.json"))
    written.rename(tmp_path / f"{sha}.qwen3-vl_8b-instruct.json")
    assert _read_cache(tmp_path, sha)["final_caption"] == recorded["final_caption"]


def test_a_0_1_0_cache_file_goes_to_one_key_only(tmp_path, monkeypatch) -> None:
    from lightbox_bake.folder import _read_cache

    sha = "cd" * 32
    (tmp_path / f"{sha}.qwen3-vl_8b.json").write_text(json.dumps(_lens_payload()), encoding="utf-8")
    monkeypatch.setenv("CAPTION_CACHE_KEY", "qwen3-vl:8b")
    assert _read_cache(tmp_path, sha) is not None
    assert _read_cache(tmp_path, sha) is not None  # moved to its current name, not lost
    monkeypatch.setenv("CAPTION_CACHE_KEY", "qwen3-vl/8b")  # another profile that 0.1.0 named the same
    assert _read_cache(tmp_path, sha) is None


def test_caption_record_keeps_a_checked_rewrite_and_the_cache_round_trips_it(tmp_path, monkeypatch) -> None:
    from lightbox_bake.folder import _read_cache, _write_cache

    payload = _lens_payload()
    payload["metadata"] = {"refine": {"model": "qwen3:8b", "accepted": ["identity"], "skipped": ""}}
    recorded = caption_record(payload)
    assert recorded["refine"] == {"model": "qwen3:8b", "accepted": ["identity"]}
    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    sha = "ab" * 32
    _write_cache(tmp_path, sha, recorded)
    assert _read_cache(tmp_path, sha)["refine"] == recorded["refine"]


def test_caption_record_keeps_the_recorded_backends_and_the_cache_round_trips_them(tmp_path, monkeypatch) -> None:
    from lightbox_bake.folder import _read_cache, _write_cache

    payload = _lens_payload()
    payload["metadata"] = {
        "backends": {"tag": "ram", "tag_model": None, "prose": "openai-compat", "prose_model": "m", "base_url": "x"}
    }
    recorded = caption_record(payload)
    assert recorded["backends"] == {"tag": "ram", "prose": "openai-compat", "prose_model": "m"}  # nulls and extras out
    assert "backends" not in caption_record(_lens_payload())  # a lens before 0.17 records none
    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    sha = "cd" * 32
    _write_cache(tmp_path, sha, recorded)
    assert _read_cache(tmp_path, sha)["backends"] == recorded["backends"]


def test_caption_record_keeps_the_monochrome_flag_and_the_cache_round_trips_it(tmp_path, monkeypatch) -> None:
    from lightbox_bake.folder import _read_cache, _write_cache

    recorded = caption_record({**_lens_payload(), "metadata": {"monochrome": True}})
    assert recorded["monochrome"] is True
    assert "monochrome" not in caption_record({**_lens_payload(), "metadata": {"monochrome": False}})
    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    sha = "ef" * 32
    _write_cache(tmp_path, sha, recorded)
    assert _read_cache(tmp_path, sha)["monochrome"] is True


def test_iter_images_skips_non_images_and_dot_paths(tmp_path) -> None:
    (tmp_path / "a.jpg").write_bytes(b"x")
    (tmp_path / "note.txt").write_bytes(b"x")
    (tmp_path / ".hidden.jpg").write_bytes(b"x")
    (tmp_path / "roll").mkdir()
    (tmp_path / "roll" / "b.PNG").write_bytes(b"x")
    (tmp_path / ".trash").mkdir()
    (tmp_path / ".trash" / "c.jpg").write_bytes(b"x")

    found = [path.relative_to(tmp_path).as_posix() for path in iter_images(tmp_path)]
    assert found == ["a.jpg", "roll/b.PNG"]
    top = [path.name for path in iter_images(tmp_path, recursive=False)]
    assert top == ["a.jpg"]


def test_caption_record_keeps_wire_fields_and_rejects_a_bare_error() -> None:
    record = caption_record(_lens_payload())
    assert record["profile"]["target_category"] == "identity"
    assert record["raw_tags"]
    try:
        caption_record({"detail": "nope"})
    except ValueError:
        return
    raise AssertionError("expected ValueError")


class _Lens(BaseHTTPRequestHandler):
    posts = 0
    payload: dict = {}

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        body = b'{"status":"ok"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        type(self).posts += 1
        body = json.dumps(type(self).payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_folder_bake_caches_captions_and_hides_the_path(tmp_path, monkeypatch) -> None:
    photos = tmp_path / "photos"
    nested = photos / "2024"
    nested.mkdir(parents=True)
    (nested / "beach.jpg").write_bytes(_jpeg())
    (photos / "readme.txt").write_bytes(b"not a photo")
    out = tmp_path / "data"
    cache = tmp_path / "cache"
    cache.mkdir()
    stale = cache / f"{'ab' * 32}.json"
    stale.write_text("{}", encoding="utf-8")
    _Lens.posts = 0
    _Lens.payload = _lens_payload()

    def _snapshot() -> dict[str, tuple[bytes, int]]:
        return {
            p.relative_to(photos).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in photos.rglob("*")
            if p.is_file()
        } | {f"{p.relative_to(photos).as_posix()}/": (b"", 0) for p in photos.rglob("*") if p.is_dir()}

    before = _snapshot()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Lens)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    _wait_for(f"http://127.0.0.1:{port}/health")
    args = [
        "folder",
        "--photos",
        str(photos),
        "--out",
        str(out),
        "--cache",
        str(cache),
        "--lens-url",
        f"http://127.0.0.1:{port}",
    ]
    try:
        assert main(args) == 0
        assert _Lens.posts == 1
    finally:
        server.shutdown()
        server.server_close()

    index = json.loads((out / "index.json").read_text())
    assert index["source"] == "folder"
    assert index["queue"] == 0
    status = json.loads((out / "status.json").read_text())
    assert status["queue"] == 0 and status["count"] == 1
    photo = index["photos"][0]
    assert photo["provenance"] == {"source": "local folder", "title": "beach"}
    assert str(photos) not in json.dumps(photo)
    assert (out / photo["image"]).is_file()
    assert "red dress" in (out / photo["xmp"]).read_text()
    assert not stale.exists()
    assert any(cache.glob("*.json"))

    def _refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("cached photos must not call lens")

    monkeypatch.setattr("lightbox_bake.folder.wait_until_ready", _refuse)
    monkeypatch.setattr("lightbox_bake.folder.caption_file", _refuse)
    assert main(args) == 0
    again = json.loads((out / "index.json").read_text())
    assert again["queue"] == 0 and [p["id"] for p in again["photos"]] == [photo["id"]]
    status = json.loads((out / "status.json").read_text())
    assert status["queue"] == 0 and status["count"] == 1
    assert "red dress" in (out / again["photos"][0]["xmp"]).read_text()
    assert _snapshot() == before, "the bake must write nothing into the photo folder"


def test_folder_publishes_the_queue_before_each_caption_lands(tmp_path, monkeypatch) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(_jpeg("#112233"))
    (photos / "b.jpg").write_bytes(_jpeg("#445566"))
    out = tmp_path / "data"
    snaps: list[dict] = []
    real = folder_mod.caption_file

    def spy(url: str, path: Path, data: bytes) -> dict:
        snaps.append(json.loads((out / "index.json").read_text()))
        return real(url, path, data)

    monkeypatch.setattr(folder_mod, "caption_file", spy)
    _Lens.posts = 0
    _Lens.payload = _lens_payload()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Lens)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    _wait_for(f"http://127.0.0.1:{port}/health")
    try:
        assert (
            main(["folder", "--photos", str(photos), "--out", str(out), "--lens-url", f"http://127.0.0.1:{port}"]) == 0
        )
    finally:
        server.shutdown()
        server.server_close()

    assert [snap["queue"] for snap in snaps] == [2, 1]
    assert [len(snap["photos"]) for snap in snaps] == [0, 1]
    done = json.loads((out / "index.json").read_text())
    assert done["queue"] == 0 and len(done["photos"]) == 2
    assert all(photo["thumb"].startswith("thumbs/") for photo in done["photos"])
    assert json.loads((out / "status.json").read_text())["count"] == 2


def test_serve_shows_a_status_page_until_the_bake_finishes(tmp_path) -> None:
    html = tmp_path / "html"
    data = tmp_path / "data"
    html.mkdir()
    data.mkdir()
    (html / "index.html").write_text("gallery", encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(html, data))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        _wait_for(f"http://127.0.0.1:{port}/")
        waiting = urlopen(f"http://127.0.0.1:{port}/").read()
        assert b"Captioning photos" in waiting
        (data / "index.json").write_text("{}", encoding="utf-8")
        assert urlopen(f"http://127.0.0.1:{port}/").read() == b"gallery"
    finally:
        server.shutdown()
        server.server_close()


def test_serve_uses_baked_data_and_refuses_traversal(tmp_path) -> None:
    html = tmp_path / "html"
    data = tmp_path / "data"
    (html / "data").mkdir(parents=True)
    data.mkdir()
    (html / "index.html").write_text("gallery", encoding="utf-8")
    (html / "data" / "index.json").write_text('{"source":"fixture"}', encoding="utf-8")
    (data / "index.json").write_text('{"source":"folder"}', encoding="utf-8")
    (data / "images").mkdir()
    (data / "images" / "a.webp").write_bytes(b"webp")

    assert _resolve(html, data, "/data/../index.html") is None
    assert _resolve(html, data, "/") == (html / "index.html").resolve()
    assert _resolve(html, data, "/data/index.json") == (data / "index.json").resolve()

    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(html, data))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    _wait_for(f"http://127.0.0.1:{port}/")
    try:
        assert urlopen(f"http://127.0.0.1:{port}/").read() == b"gallery"
        opened = urlopen(f"http://127.0.0.1:{port}/data/index.json")
        body = opened.read()
        assert b'"folder"' in body
        assert opened.headers.get("Cache-Control") == "no-store"
        assert urlopen(f"http://127.0.0.1:{port}/data/images/a.webp").read() == b"webp"
        try:
            urlopen(f"http://127.0.0.1:{port}/missing")
        except HTTPError as exc:
            assert exc.code == 404
        else:
            raise AssertionError("expected 404")
    finally:
        server.shutdown()
        server.server_close()


def test_caption_choice_updates_the_index_and_cache(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    record = next(item for item in fixture_records() if item.caption["caption_variants"].get("pose_composition"))
    photo_id = "abc123def4567890"
    sha = photo_id + ("ab" * 24)
    pose = record.caption["caption_variants"]["pose_composition"]
    photo = {
        "id": photo_id,
        "sha256": sha,
        "image": f"images/{photo_id}.webp",
        "thumb": f"thumbs/{photo_id}.webp",
        "xmp": f"xmp/{photo_id}.xmp",
        "width": 4,
        "height": 3,
        "color": "#000000",
        "caption": record.caption,
        "explain": {},
        "compare": {},
        "facets": {},
        "exif": {},
        "provenance": {},
    }
    html = tmp_path / "html"
    data = tmp_path / "data"
    cache = tmp_path / "cache"
    html.mkdir()
    cache.mkdir()
    (html / "index.html").write_text("gallery", encoding="utf-8")
    write_gallery(data, [photo], source="folder", queue=0)
    (cache / f"{sha}.json").write_text(
        json.dumps({"final_caption": "old", "selected_category": "identity"}),
        encoding="utf-8",
    )

    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(html, data, cache))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    _wait_for(f"http://127.0.0.1:{port}/")
    body = json.dumps({"ids": [photo_id], "category": "pose_composition"}).encode()
    try:
        url = f"http://127.0.0.1:{port}/api/caption-choice"
        # A cross-site form or no-cors fetch (text/plain, or another Origin) changes nothing.
        for headers, code in (
            ({"Content-Type": "text/plain"}, 415),
            ({"Content-Type": "application/json", "Origin": "https://evil.example"}, 403),
            ({"Content-Type": "application/json", "Sec-Fetch-Site": "cross-site"}, 403),
        ):
            try:
                urlopen(Request(url, data=body, method="POST", headers=headers))
            except HTTPError as exc:
                assert exc.code == code
            else:
                raise AssertionError(f"expected {code} for {headers}")
        try:
            urlopen(Request(url, data=b"\xff\xfe\x00{", method="POST", headers={"Content-Type": "application/json"}))
        except HTTPError as exc:
            assert exc.code == 400
        else:
            raise AssertionError("expected 400 for a body that is not text")
        # Behind a reverse proxy that rewrites Host, the browser's Sec-Fetch-Site still says same-origin.
        proxied = {
            "Content-Type": "application/json",
            "Origin": "https://photos.example",
            "Sec-Fetch-Site": "same-origin",
        }
        assert urlopen(Request(url, data=body, method="POST", headers=proxied)).status == 200
        same = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"}
        opened = urlopen(Request(url, data=body, method="POST", headers=same))
        payload = json.loads(opened.read())
    finally:
        server.shutdown()
        server.server_close()

    assert payload["updated"] == [photo_id]
    saved = json.loads((data / "index.json").read_text(encoding="utf-8"))
    assert saved["photos"][0]["caption"]["final_caption"] == pose
    cached = json.loads((cache / f"{sha}.json").read_text(encoding="utf-8"))
    assert cached["final_caption"] == pose
    assert cached["selected_category"] == "pose_composition"
    assert remember_caption_choice(cache, "f" * 64, final_caption="x", selected_category="setting") is False


def test_multipart_filename_cannot_break_out_of_its_header() -> None:
    from lightbox_bake.folder import _multipart

    evil = 'a"\r\nContent-Type: text/html\r\n\r\n\\x\udcff.jpg'
    body, content_type = _multipart(evil, b"DATA", "image/jpeg")
    boundary = content_type.split("boundary=", 1)[1]
    head = body.split(b"DATA", 1)[0].decode("utf-8")
    disposition = next(line for line in head.split("\r\n") if 'name="file"' in line)
    assert disposition.endswith('filename="a___Content-Type: text/html_____x_.jpg"')
    # The profile fields plus the file: no injected parts.
    assert body.count(f"--{boundary}\r\n".encode()) == 4


def test_cache_with_invalid_utf8_is_a_miss(tmp_path, monkeypatch) -> None:
    from lightbox_bake.folder import _read_cache

    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    sha = "ab" * 32
    (tmp_path / f"{sha}.json").write_bytes(b"\xff\xfe{garbage")
    assert _read_cache(tmp_path, sha) is None
    assert remember_caption_choice(tmp_path, sha, final_caption="x", selected_category="setting") is False


def test_unreachable_lens_is_a_lens_error(tmp_path) -> None:
    import pytest

    from lightbox_bake.folder import LensError, caption_file

    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = server.server_address[1]
    server.server_close()  # nothing listens on this port now
    with pytest.raises(LensError):
        caption_file(f"http://127.0.0.1:{port}", tmp_path / "a.jpg", _jpeg())


def test_a_broken_http_response_is_a_lens_error(tmp_path, monkeypatch) -> None:
    """http.client errors (a bad status line, a body cut short) are not OSErrors, but still mean lens failed."""
    import http.client

    import pytest

    from lightbox_bake.folder import LensError, caption_file

    for exc in (http.client.IncompleteRead(b'{"final_'), http.client.BadStatusLine("garbage")):

        def broken(*_args, exc=exc, **_kwargs):
            raise exc

        monkeypatch.setattr(folder_mod._OPENER, "open", broken)
        with pytest.raises(LensError, match="broken HTTP response"):
            caption_file("http://127.0.0.1:9", tmp_path / "a.jpg", _jpeg())


def test_cache_writes_do_not_share_a_temp_file(tmp_path, monkeypatch) -> None:
    """Another writer's temp file at the old fixed name (``<file>.json.tmp``) does not block or corrupt a write."""
    from lightbox_bake.folder import _cache_file, _read_cache, _write_cache

    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    sha = "ef" * 32
    (tmp_path / f"{sha}.json.tmp").mkdir()  # held by someone else mid-write
    recorded = caption_record(_lens_payload())
    _write_cache(tmp_path, sha, recorded)
    assert _read_cache(tmp_path, sha)["final_caption"] == recorded["final_caption"]
    assert remember_caption_choice(tmp_path, sha, final_caption="chosen", selected_category="setting")
    assert json.loads(_cache_file(tmp_path, sha).read_text())["final_caption"] == "chosen"
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"{sha}.json", f"{sha}.json.tmp"]  # no temp file left


def test_lens_url_must_be_http(tmp_path) -> None:
    import pytest

    from lightbox_bake.folder import LensError, caption_file, wait_until_ready

    secret = tmp_path / "secret.txt"
    secret.write_text("not for lens")
    for url in (f"file://{secret}", "ftp://example.invalid", "lens:8100"):
        with pytest.raises(LensError, match="http"):
            caption_file(url, tmp_path / "a.jpg", _jpeg())
        with pytest.raises(SystemExit, match="http"):
            wait_until_ready(url, timeout_s=0.1)


def test_lens_requests_cannot_open_non_http_urls(tmp_path) -> None:
    """Even past the URL check (a redirect from lens), the opener has no file, ftp or data handler."""
    import urllib.error

    import pytest

    from lightbox_bake.folder import _OPENER

    secret = tmp_path / "secret.txt"
    secret.write_text("not for lens")
    for url in (secret.as_uri(), "ftp://example.invalid/x", "data:text/plain,hi"):
        with pytest.raises(urllib.error.URLError, match="unknown url type"):
            _OPENER.open(url, timeout=1)


def test_folder_rejects_a_limit_below_one_before_contacting_lens(tmp_path, monkeypatch, capsys) -> None:
    import pytest

    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(_jpeg())

    def _refuse(*_args, **_kwargs):
        raise AssertionError("lens must not be contacted")

    monkeypatch.setattr("lightbox_bake.folder.wait_until_ready", _refuse)
    monkeypatch.setattr("lightbox_bake.folder.caption_file", _refuse)
    for limit in ("-1", "0"):
        with pytest.raises(SystemExit) as exc:
            main(["folder", "--photos", str(photos), "--out", str(tmp_path / "out"), "--limit", limit])
        assert exc.value.code == 2  # a usage error, like tape's
        assert "--limit must be a positive number" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_a_file_that_cannot_be_hashed_keeps_its_cached_caption(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(_jpeg("#112233"))
    (photos / "b.jpg").write_bytes(_jpeg("#445566"))
    cache = tmp_path / "cache"
    cache.mkdir()
    real = folder_mod.file_sha256
    shas = {name: real(photos / name) for name in ("a.jpg", "b.jpg")}
    for sha in shas.values():
        (cache / f"{sha}.json").write_text(json.dumps(_lens_payload()), encoding="utf-8")

    def flaky(path: Path) -> str:
        if path.name == "b.jpg":
            raise OSError("share went away")
        return real(path)

    monkeypatch.setattr(folder_mod, "file_sha256", flaky)
    folder_mod.stream_folder(photos, "http://127.0.0.1:9", tmp_path / "data", cache=cache)
    assert (cache / f"{shas['b.jpg']}.json").is_file()


def _serve(html: Path, data: Path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(html, data))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def test_serve_escapes_the_error_page_and_answers_health(tmp_path) -> None:
    html, data = tmp_path / "html", tmp_path / "data"
    html.mkdir()
    data.mkdir()
    (html / "index.html").write_text("gallery", encoding="utf-8")
    (data / "error.txt").write_text("<img src=x onerror=alert(1)>.jpg failed", encoding="utf-8")
    server, base = _serve(html, data)
    try:
        _wait_for(base + "/")
        page = urlopen(base + "/").read()
        assert b"<img" not in page and b"&lt;img src=x" in page
        health = urlopen(base + "/health")
        assert health.status == 200 and json.loads(health.read()) == {"ok": True, "ready": False}
    finally:
        server.shutdown()
        server.server_close()


def test_serve_does_not_follow_a_directory_index_out_of_root(tmp_path) -> None:
    html, data = tmp_path / "html", tmp_path / "data"
    (html / "sub").mkdir(parents=True)
    data.mkdir()
    secret = tmp_path / "secret.html"
    secret.write_text("secret", encoding="utf-8")
    (html / "sub" / "index.html").symlink_to(secret)
    assert _resolve(html, data, "/sub") is None
    assert _resolve(html, data, "/sub/") is None


def _fake_cortex_peers(monkeypatch, calls: list | None = None, token: str | None = "tok-made-up") -> None:
    """Stand in for argus-cortex 0.20's ``argus_cortex.peers`` (or, with ``calls=None``, an older cortex without it)."""
    import sys
    import types

    peers = types.ModuleType("argus_cortex.peers")
    if calls is not None:

        def peer_auth_headers(name: str, url: str, *env: str) -> dict[str, str]:
            calls.append((name, url, env))
            return {"Authorization": f"Bearer {token}"} if token else {}

        peers.peer_auth_headers = peer_auth_headers
    monkeypatch.setitem(sys.modules, "argus_cortex.peers", peers)


def _lens_stub(seen: list) -> ThreadingHTTPServer:
    """A lens stand-in: ``POST /caption`` redirects to ``/moved``, which answers a caption. Records each Authorization."""
    payload = json.dumps(_lens_payload()).encode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _answer(self) -> None:
            seen.append((self.command, self.path, self.headers.get("Authorization")))
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path == "/caption":
                self.send_response(302)
                self.send_header("Location", "/moved")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = _answer

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_caption_file_sends_the_lens_token_and_never_on_a_redirect(tmp_path, monkeypatch) -> None:
    from lightbox_bake.folder import caption_file

    calls: list = []
    _fake_cortex_peers(monkeypatch, calls)
    seen: list = []
    server = _lens_stub(seen)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        record = caption_file(url, tmp_path / "a.jpg", _jpeg())
    finally:
        server.shutdown()
        server.server_close()
    assert record["final_caption"] == _lens_payload()["final_caption"]
    assert calls == [("lens", url, ("ARGUS_LENS_API_TOKEN", "LENS_API_TOKEN"))]
    assert seen[0] == ("POST", "/caption", "Bearer tok-made-up")
    assert seen[1] == ("GET", "/moved", None)


def test_caption_file_sends_no_token_when_cortex_has_none_to_give(tmp_path, monkeypatch) -> None:
    from lightbox_bake.folder import caption_file, lens_auth_headers

    for calls in (None, []):  # cortex before 0.20; cortex 0.20 with no token set (or one kept back over http)
        _fake_cortex_peers(monkeypatch, calls, token=None)
        assert lens_auth_headers("http://lens:8100") == {}
        seen: list = []
        server = _lens_stub(seen)
        try:
            caption_file(f"http://127.0.0.1:{server.server_address[1]}", tmp_path / "a.jpg", _jpeg())
        finally:
            server.shutdown()
            server.server_close()
        assert seen[0] == ("POST", "/caption", None)


def test_a_refused_write_names_the_lens_token(tmp_path, monkeypatch) -> None:
    import pytest

    from lightbox_bake.folder import LensError, caption_file

    _fake_cortex_peers(monkeypatch)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            body = b'{"detail": "write routes need a bearer token"}'
            self.send_response(401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(LensError, match=r"(?=.*\bARGUS_LENS_API_TOKEN\b)(?=.*\bLENS_API_TOKEN\b)"):
            caption_file(f"http://127.0.0.1:{server.server_address[1]}", tmp_path / "a.jpg", _jpeg())
    finally:
        server.shutdown()
        server.server_close()


def test_the_bake_stops_when_lens_wants_a_token_it_has_not_got(monkeypatch) -> None:
    import pytest

    from lightbox_bake.folder import wait_until_ready

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_GET(self) -> None:
            body = b'{"status": "ok", "version": "9.1.0", "api_token_required": true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        _fake_cortex_peers(monkeypatch, [], token=None)
        with pytest.raises(SystemExit, match=r"(?=.*\bARGUS_LENS_API_TOKEN\b)(?=.*\bLENS_API_TOKEN\b)"):
            wait_until_ready(url, timeout_s=5)
        _fake_cortex_peers(monkeypatch, [])
        assert wait_until_ready(url, timeout_s=5) == "9.1.0"
    finally:
        server.shutdown()
        server.server_close()


def test_serve_returns_404_when_file_disappears_between_resolve_and_read(tmp_path, monkeypatch) -> None:
    import pytest

    import lightbox_bake.serve as serve_mod

    html, data = tmp_path / "html", tmp_path / "data"
    html.mkdir()
    (data / "images").mkdir(parents=True)
    (html / "index.html").write_text("gallery", encoding="utf-8")
    (data / "index.json").write_text("{}", encoding="utf-8")
    target = data / "images" / "a.webp"
    target.write_bytes(b"webp")

    real_resolve = serve_mod._resolve

    def vanishing_resolve(h: Path, d: Path, url_path: str) -> Path | None:
        resolved = real_resolve(h, d, url_path)
        if resolved == target.resolve():
            resolved.unlink()
        return resolved

    monkeypatch.setattr(serve_mod, "_resolve", vanishing_resolve)
    server, base = _serve(html, data)
    try:
        _wait_for(base + "/")
        with pytest.raises(HTTPError) as exc:
            urlopen(base + "/data/images/a.webp", timeout=5)
        assert exc.value.code == 404
    finally:
        server.shutdown()
        server.server_close()


def test_lens_url_rejects_query_fragment_and_missing_host(tmp_path) -> None:
    import pytest

    from lightbox_bake.folder import LensError, _lens_endpoint, caption_file, wait_until_ready

    assert _lens_endpoint("http://127.0.0.1:8100/prefix/", "/caption") == "http://127.0.0.1:8100/prefix/caption"
    for url in (
        "http://127.0.0.1:8100/#v1",
        "http://127.0.0.1:8100/api?key=x",
        "http://127.0.0.1:8100/?",
    ):
        with pytest.raises(LensError, match="query or fragment"):
            _lens_endpoint(url, "/caption")
        with pytest.raises(LensError, match="query or fragment"):
            caption_file(url, tmp_path / "a.jpg", _jpeg())
        with pytest.raises(SystemExit, match="query or fragment"):
            wait_until_ready(url, timeout_s=0.1)
    with pytest.raises(LensError, match="http"):
        _lens_endpoint("http://", "/caption")


def test_each_caption_keeps_the_version_of_the_lens_that_wrote_it(tmp_path, monkeypatch) -> None:
    """A later bake, against a newer lens, must not relabel the captions an older one wrote."""
    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    photos, out, cache = tmp_path / "photos", tmp_path / "data", tmp_path / "cache"
    photos.mkdir()
    monkeypatch.setattr(
        folder_mod, "caption_file", lambda _url, _path, _data: folder_mod.caption_record(_lens_payload())
    )

    def bake(version: str | None) -> dict[str, str | None]:
        monkeypatch.setattr(folder_mod, "wait_until_ready", lambda _url: version)
        folder_mod.stream_folder(photos, "http://127.0.0.1:9", out, cache=cache)
        index = json.loads((out / "index.json").read_text(encoding="utf-8"))
        return {p["provenance"]["title"]: p["caption"].get("lens_version") for p in index["photos"]}

    (photos / "a.jpg").write_bytes(_jpeg("#112233"))
    assert bake("9.1.0") == {"a": "9.1.0"}
    (photos / "b.jpg").write_bytes(_jpeg("#445566"))
    assert bake("9.2.0") == {"a": "9.1.0", "b": "9.2.0"}
    (out / "index.json").unlink()  # only the caption cache is left to say which lens wrote them
    (photos / "c.jpg").write_bytes(_jpeg("#778899"))
    assert bake(None) == {"a": "9.1.0", "b": "9.2.0", "c": None}


def test_cache_write_failure_does_not_abort_stream_folder(tmp_path, monkeypatch, capsys) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(_jpeg("#112233"))
    (photos / "b.jpg").write_bytes(_jpeg("#445566"))
    bad_cache = tmp_path / "not-a-dir"
    bad_cache.write_text("file", encoding="utf-8")

    monkeypatch.setattr(folder_mod, "wait_until_ready", lambda _url: None)
    monkeypatch.setattr(
        folder_mod, "caption_file", lambda _url, _path, _data: folder_mod.caption_record(_lens_payload())
    )

    stats = folder_mod.stream_folder(photos, "http://127.0.0.1:9", tmp_path / "data", cache=bad_cache)
    assert stats.baked == 2
    index = json.loads((tmp_path / "data" / "index.json").read_text(encoding="utf-8"))
    assert index["queue"] == 0
    assert len(index["photos"]) == 2
    assert "could not cache" in capsys.readouterr().err


def test_caption_cache_files_follow_umask_instead_of_0600(tmp_path, monkeypatch) -> None:
    import hashlib
    import os
    import stat

    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    cache = tmp_path / "cache"
    sha = hashlib.sha256(_jpeg()).hexdigest()
    old_umask = os.umask(0o022)
    try:
        folder_mod._write_cache(cache, sha, folder_mod.caption_record(_lens_payload()))
        cache_file = cache / f"{sha}.json"
        assert stat.S_IMODE(cache_file.stat().st_mode) == 0o644
        assert remember_caption_choice(cache, sha, final_caption="updated", selected_category="setting") is True
        assert stat.S_IMODE(cache_file.stat().st_mode) == 0o644
    finally:
        os.umask(old_umask)


def test_folder_switch_keeps_cached_entries_with_a_chosen_final_caption(tmp_path, monkeypatch) -> None:
    import hashlib

    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    folder_a = tmp_path / "a"
    folder_b = tmp_path / "b"
    data = tmp_path / "data"
    cache = tmp_path / "cache"
    folder_a.mkdir()
    folder_b.mkdir()
    raw_a, raw_b, raw_c = _jpeg("#112233"), _jpeg("#445566"), _jpeg("#778899")
    (folder_a / "a.jpg").write_bytes(raw_a)
    (folder_a / "b.jpg").write_bytes(raw_b)
    (folder_b / "c.jpg").write_bytes(raw_c)
    sha_a = hashlib.sha256(raw_a).hexdigest()
    sha_b = hashlib.sha256(raw_b).hexdigest()

    monkeypatch.setattr(folder_mod, "wait_until_ready", lambda _url: None)
    monkeypatch.setattr(
        folder_mod, "caption_file", lambda _url, _path, _data: folder_mod.caption_record(_lens_payload())
    )

    folder_mod.stream_folder(folder_a, "http://127.0.0.1:9", data, cache=cache)
    assert remember_caption_choice(cache, sha_a, final_caption="manual choice", selected_category="setting") is True

    folder_mod.stream_folder(folder_b, "http://127.0.0.1:9", data, cache=cache)
    assert not (cache / f"{sha_b}.json").exists()
    assert (cache / f"{sha_a}.json").is_file()
    saved = json.loads((cache / f"{sha_a}.json").read_text(encoding="utf-8"))
    assert saved["final_caption"] == "manual choice"

    # Switching back to folder A restores the manual choice without calling lens again; b.jpg was pruned.
    recaptioned: list[str] = []

    def _track_lens(_url, path, _data):
        recaptioned.append(path.name)
        return folder_mod.caption_record(_lens_payload())

    monkeypatch.setattr(folder_mod, "caption_file", _track_lens)
    folder_mod.stream_folder(folder_a, "http://127.0.0.1:9", data, cache=cache)
    assert recaptioned == ["b.jpg"]
    index = json.loads((data / "index.json").read_text(encoding="utf-8"))
    by_id = {photo["id"]: photo for photo in index["photos"]}
    assert by_id[sha_a[:16]]["caption"]["final_caption"] == "manual choice"


def test_iter_images_refuses_symlinks_escaping_the_photo_folder(tmp_path) -> None:
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(_jpeg("#112233"))
    photos = tmp_path / "photos"
    photos.mkdir()
    inside = photos / "inside.jpg"
    inside.write_bytes(_jpeg("#445566"))
    hidden = photos / ".hidden.jpg"
    hidden.write_bytes(_jpeg("#778899"))
    (photos / "escape.jpg").symlink_to(outside)
    (photos / "linked_hidden.jpg").symlink_to(hidden)
    assert iter_images(photos) == [inside]


def test_lens_requests_refuse_cross_host_or_port_redirects(tmp_path) -> None:
    import pytest

    from lightbox_bake.folder import LensError, caption_file

    target_hits: list[str] = []

    class TargetHandler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_GET(self) -> None:
            target_hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    target_server = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)
    threading.Thread(target=target_server.serve_forever, daemon=True).start()
    redirect_targets = [
        f"http://127.0.0.1:{target_server.server_address[1]}/secret",
        "http://169.254.169.254/latest/meta-data/",
    ]
    current_target = {"url": redirect_targets[0]}

    class RedirectHandler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(302)
            self.send_header("Location", current_target["url"])
            self.send_header("Content-Length", "0")
            self.end_headers()

    lens_server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    threading.Thread(target=lens_server.serve_forever, daemon=True).start()
    try:
        lens_url = f"http://127.0.0.1:{lens_server.server_address[1]}"
        for dest in redirect_targets:
            current_target["url"] = dest
            with pytest.raises(LensError, match="redirect"):
                caption_file(lens_url, tmp_path / "a.jpg", _jpeg())
        assert target_hits == []
    finally:
        lens_server.shutdown()
        lens_server.server_close()
        target_server.shutdown()
        target_server.server_close()


def test_redirect_handler_refuses_malformed_port_and_https_downgrade() -> None:
    import urllib.error

    import pytest

    handler = folder_mod._SameHostRedirectHandler()
    for src, dst in (
        ("http://127.0.0.1:8080/caption", "http://127.0.0.1:99999/caption"),
        ("http://127.0.0.1:8080/caption", "http://127.0.0.1:abc/caption"),
        ("http://127.0.0.1/caption", "http://127.0.0.1:0/caption"),
        ("https://127.0.0.1/caption", "http://127.0.0.1:443/caption"),
        ("https://127.0.0.1:80/caption", "http://127.0.0.1/caption"),
    ):
        req = Request(src, method="POST")
        with pytest.raises(urllib.error.URLError):
            handler.redirect_request(req, None, 302, "Found", {}, dst)


def test_stream_folder_keeps_published_gallery_when_recaption_aborts(tmp_path, monkeypatch) -> None:
    import pytest

    photos = tmp_path / "photos"
    photos.mkdir()
    raw = _jpeg("#224466")
    (photos / "a.jpg").write_bytes(raw)
    out = tmp_path / "data"
    cache = tmp_path / "cache"

    monkeypatch.setattr(folder_mod, "wait_until_ready", lambda _url: None)
    monkeypatch.setattr(
        folder_mod, "caption_file", lambda _url, _path, _data: folder_mod.caption_record(_lens_payload())
    )
    folder_mod.stream_folder(photos, "http://127.0.0.1:9", out, cache=cache)
    before = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert len(before["photos"]) == 1

    def _down(_url: str) -> None:
        raise SystemExit("lens unreachable")

    monkeypatch.setattr(folder_mod, "wait_until_ready", _down)
    with pytest.raises(SystemExit):
        folder_mod.stream_folder(photos, "http://127.0.0.1:9", out, cache=cache, recaption=True)

    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert [p["id"] for p in after["photos"]] == [p["id"] for p in before["photos"]]
    assert after["queue"] == 0


def test_stream_folder_abort_waiting_for_lens_resets_queue(tmp_path, monkeypatch) -> None:
    import pytest

    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(_jpeg("#335577"))
    out = tmp_path / "data"

    def _down(_url: str) -> None:
        raise SystemExit("lens unreachable")

    monkeypatch.setattr(folder_mod, "wait_until_ready", _down)
    with pytest.raises(SystemExit):
        folder_mod.stream_folder(photos, "http://127.0.0.1:9", out)

    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert after["queue"] == 0
    status = json.loads((out / "status.json").read_text(encoding="utf-8"))
    assert status["queue"] == 0


def test_stream_folder_keeps_prior_photo_on_transient_hash_oserror(tmp_path, monkeypatch) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    img = photos / "a.jpg"
    img.write_bytes(_jpeg("#446688"))
    out = tmp_path / "data"
    cache = tmp_path / "cache"

    monkeypatch.setattr(folder_mod, "wait_until_ready", lambda _url: None)
    monkeypatch.setattr(
        folder_mod, "caption_file", lambda _url, _path, _data: folder_mod.caption_record(_lens_payload())
    )
    folder_mod.stream_folder(photos, "http://127.0.0.1:9", out, cache=cache)
    before = json.loads((out / "index.json").read_text(encoding="utf-8"))
    photo = before["photos"][0]
    assert (out / photo["image"]).is_file()

    def _fail_hash(_path: Path) -> str:
        raise OSError("NAS timeout")

    monkeypatch.setattr(folder_mod, "file_sha256", _fail_hash)
    folder_mod.stream_folder(photos, "http://127.0.0.1:9", out, cache=cache)

    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert [p["id"] for p in after["photos"]] == [photo["id"]]
    assert (out / photo["image"]).is_file()


def _gallery_with_one_unreadable_photo(tmp_path, monkeypatch, *, added: tuple[str, ...] = ()):
    """A published gallery of a.jpg and z.jpg with no cache, then *added* arrive while a.jpg cannot be read."""
    photos, out = tmp_path / "photos", tmp_path / "data"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(_jpeg("#446688"))
    (photos / "z.jpg").write_bytes(_jpeg("#886644"))
    monkeypatch.setattr(folder_mod, "wait_until_ready", lambda _url: None)
    monkeypatch.setattr(
        folder_mod, "caption_file", lambda _url, _path, _data: folder_mod.caption_record(_lens_payload())
    )
    folder_mod.stream_folder(photos, "http://127.0.0.1:9", out)
    for i, name in enumerate(added):
        (photos / name).write_bytes(_jpeg(f"#99{i:02d}11"))
    real = folder_mod.file_sha256

    def flaky(path: Path) -> str:
        if path.name == "a.jpg":
            raise OSError("NAS timeout")
        return real(path)

    monkeypatch.setattr(folder_mod, "file_sha256", flaky)
    return photos, out


def test_a_run_that_bakes_nothing_leaves_the_gallery_alone_when_a_photo_is_unreadable(tmp_path, monkeypatch) -> None:
    photos, out = _gallery_with_one_unreadable_photo(tmp_path, monkeypatch)
    before = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert len(before["photos"]) == 2

    def refuse(_url, _path, _data):
        raise folder_mod.LensError("HTTP 500")

    monkeypatch.setattr(folder_mod, "caption_file", refuse)
    folder_mod.stream_folder(photos, "http://127.0.0.1:9", out)
    assert json.loads((out / "index.json").read_text(encoding="utf-8")) == before


def test_the_queue_counts_only_photos_still_to_caption_when_one_is_unreadable(tmp_path, monkeypatch) -> None:
    photos, out = _gallery_with_one_unreadable_photo(tmp_path, monkeypatch, added=("b.jpg", "c.jpg"))
    queues: list[int] = []
    real = folder_mod.write_gallery

    def record(*args, queue, **kwargs) -> None:
        queues.append(queue)
        real(*args, queue=queue, **kwargs)

    monkeypatch.setattr(folder_mod, "write_gallery", record)
    folder_mod.stream_folder(photos, "http://127.0.0.1:9", out)
    assert queues == [2, 1, 0]
    assert len(json.loads((out / "index.json").read_text(encoding="utf-8"))["photos"]) == 4


def test_a_cache_with_no_profile_name_is_not_reused_for_another_lens_backend(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("CAPTION_CACHE_KEY", raising=False)
    photos, cache = tmp_path / "photos", tmp_path / "cache"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(_jpeg())
    backend = "wd14"
    uploads: list[str] = []

    class Lens(BaseHTTPRequestHandler):
        def _answer(self, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            self._answer({"backend": backend, "version": "0.20.1"})

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            uploads.append(backend)
            self._answer(_lens_payload())

        def log_message(self, *_args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Lens)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"

    def bake(lens_url: str = url) -> None:
        folder_mod.stream_folder(photos, lens_url, tmp_path / "data", cache=cache)

    try:
        bake()
        bake()
        assert uploads == ["wd14"]  # the same backend reuses the caption
        backend = "florence2"
        bake("http://127.0.0.1:9")  # lens down: the cached caption still opens the gallery
        assert uploads == ["wd14"]
        bake()
        assert uploads == ["wd14", "florence2"]
        backend = "wd14"
        sha = folder_mod.file_sha256(photos / "a.jpg")
        assert remember_caption_choice(cache, sha, final_caption="mine", selected_category="setting")
        bake()
        assert uploads == ["wd14", "florence2"]  # a caption a person chose is kept
    finally:
        server.shutdown()
        server.server_close()


def test_stream_folder_rebuilds_record_from_fresh_cache_and_path(tmp_path, monkeypatch) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    raw = _jpeg("#557799")
    old_path = photos / "old_name.jpg"
    old_path.write_bytes(raw)
    out = tmp_path / "data"
    cache = tmp_path / "cache"

    monkeypatch.setattr(folder_mod, "wait_until_ready", lambda _url: None)
    monkeypatch.setattr(
        folder_mod, "caption_file", lambda _url, _path, _data: folder_mod.caption_record(_lens_payload())
    )
    folder_mod.stream_folder(photos, "http://127.0.0.1:9", out, cache=cache)

    import hashlib

    sha = hashlib.sha256(raw).hexdigest()
    assert (
        remember_caption_choice(cache, sha, final_caption="fresh cached caption", selected_category="setting") is True
    )
    old_path.rename(photos / "new_name.jpg")

    folder_mod.stream_folder(photos, "http://127.0.0.1:9", out, cache=cache)
    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    photo = after["photos"][0]
    assert photo["caption"]["final_caption"] == "fresh cached caption"
    assert photo["provenance"]["title"] == "new name"


def test_serve_rejects_dns_rebinding_host_header(tmp_path) -> None:
    html = tmp_path / "html"
    data = tmp_path / "data"
    html.mkdir()
    data.mkdir()
    (html / "index.html").write_text("gallery", encoding="utf-8")
    write_gallery(data, [], source="folder", queue=0)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(html, data))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    _wait_for(f"http://127.0.0.1:{port}/health")
    try:
        for req in (
            Request(f"http://127.0.0.1:{port}/data/index.json", headers={"Host": "attacker.example"}),
            Request(
                f"http://127.0.0.1:{port}/api/caption-choice",
                data=b'{"ids":[],"category":"identity"}',
                method="POST",
                headers={
                    "Host": "attacker.example",
                    "Origin": "http://attacker.example",
                    "Sec-Fetch-Site": "same-origin",
                    "Content-Type": "application/json",
                },
            ),
        ):
            try:
                urlopen(req)
            except HTTPError as exc:
                assert exc.code == 421
            else:
                raise AssertionError(f"expected 421 for {req.full_url}")
    finally:
        server.shutdown()
        server.server_close()


def test_serve_answers_an_ip_address_and_a_trusted_name(tmp_path) -> None:
    """Compose binds 0.0.0.0, so a LAN browser's Host is the machine's address and a proxy's is its name."""
    html = tmp_path / "html"
    data = tmp_path / "data"
    html.mkdir()
    data.mkdir()
    (html / "index.html").write_text("gallery", encoding="utf-8")
    write_gallery(data, [], source="folder", queue=0)
    names = trusted_hosts(" Photos.example.org , ")
    server = ThreadingHTTPServer(("0.0.0.0", 0), make_handler(html, data, allowed_hosts=names))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    _wait_for(f"http://127.0.0.1:{port}/health")

    def status(host: str) -> int:
        try:
            return urlopen(Request(f"http://127.0.0.1:{port}/", headers={"Host": host})).status
        except HTTPError as exc:
            return exc.code

    try:
        for host in ("192.0.2.7:3000", "[2001:db8::7]:3000", "photos.example.org", "localhost:3000"):
            assert status(host) == 200, host
        for host in ("attacker.example", "192.0.2.7.attacker.example", "photos.example.org.attacker.example"):
            assert status(host) == 421, host
    finally:
        server.shutdown()
        server.server_close()


def _folder_cli(photos: Path, out: Path, cache: Path, *extra: str) -> list[str]:
    return [
        "folder",
        "--photos",
        str(photos),
        "--out",
        str(out),
        "--cache",
        str(cache),
        "--lens-url",
        "http://127.0.0.1:9",
        *extra,
    ]


def _bake_named_folder(tmp_path: Path, monkeypatch, names: tuple[str, ...]):
    """Publish *names* through the folder CLI, with every caption cached."""
    photos = tmp_path / "photos"
    photos.mkdir()
    colors = ("#112233", "#445566", "#778899")
    raw = {name: _jpeg(colors[i]) for i, name in enumerate(names)}
    for name, blob in raw.items():
        (photos / name).write_bytes(blob)
    out, cache = tmp_path / "data", tmp_path / "cache"
    monkeypatch.setattr(folder_mod, "wait_until_ready", lambda _url: None)
    monkeypatch.setattr(
        folder_mod, "caption_file", lambda _url, _path, _data: folder_mod.caption_record(_lens_payload())
    )
    assert main(_folder_cli(photos, out, cache)) == 0
    return photos, out, cache, raw


def test_limit_walk_keeps_prior_photos_it_does_not_revisit(tmp_path, monkeypatch) -> None:
    """A --limit walk must not replace the gallery with the subset it hashed."""
    import hashlib

    photos, out, cache, raw = _bake_named_folder(tmp_path, monkeypatch, ("a.jpg", "b.jpg", "c.jpg"))
    before = json.loads((out / "index.json").read_text(encoding="utf-8"))
    sha_a = hashlib.sha256(raw["a.jpg"]).hexdigest()
    assert remember_caption_choice(cache, sha_a, final_caption="fresh limited caption", selected_category="setting")

    def _refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a cached limited walk must not call lens")

    monkeypatch.setattr(folder_mod, "wait_until_ready", _refuse)
    monkeypatch.setattr(folder_mod, "caption_file", _refuse)
    assert main(_folder_cli(photos, out, cache, "--limit", "1")) == 0

    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    captions = {photo["id"]: photo["caption"]["final_caption"] for photo in after["photos"]}
    expected = {photo["id"]: photo["caption"]["final_caption"] for photo in before["photos"]}
    expected[sha_a[:16]] = "fresh limited caption"
    assert captions == expected
    assert after["queue"] == 0
    for photo in before["photos"]:
        assert (out / photo["image"]).is_file()
        assert (out / photo["thumb"]).is_file()


def test_caption_failure_keeps_a_prior_photo_when_another_is_baked(tmp_path, monkeypatch) -> None:
    """A cache miss whose caption fails is already seen; it must not vanish if another photo baked."""
    import hashlib

    photos, out, cache, raw = _bake_named_folder(tmp_path, monkeypatch, ("a.jpg", "b.jpg"))
    before = json.loads((out / "index.json").read_text(encoding="utf-8"))
    sha_b = hashlib.sha256(raw["b.jpg"]).hexdigest()
    prior_b = next(photo for photo in before["photos"] if photo["id"] == sha_b[:16])
    (cache / f"{sha_b}.json").unlink()

    def fail_b(_url: str, path: Path, _data: bytes) -> dict:
        if path.name == "b.jpg":
            raise folder_mod.LensError("HTTP 500")
        return folder_mod.caption_record(_lens_payload())

    monkeypatch.setattr(folder_mod, "caption_file", fail_b)
    assert main(_folder_cli(photos, out, cache)) == 0

    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    kept = next(photo for photo in after["photos"] if photo["id"] == prior_b["id"])
    assert kept["caption"]["final_caption"] == prior_b["caption"]["final_caption"]
    assert (out / prior_b["image"]).is_file()
    assert (out / prior_b["thumb"]).is_file()


def test_recaption_failure_keeps_the_prior_photo_when_another_is_baked(tmp_path, monkeypatch) -> None:
    """--recaption ignores cached captions, not the published gallery: a failed photo keeps its entry and files."""
    import hashlib

    photos, out, cache, raw = _bake_named_folder(tmp_path, monkeypatch, ("a.jpg", "b.jpg"))
    before = json.loads((out / "index.json").read_text(encoding="utf-8"))
    id_a, id_b = (hashlib.sha256(raw[name]).hexdigest()[:16] for name in ("a.jpg", "b.jpg"))
    prior_b = next(photo for photo in before["photos"] if photo["id"] == id_b)

    def fail_b(_url: str, path: Path, _data: bytes) -> dict:
        if path.name == "b.jpg":
            raise folder_mod.LensError("HTTP 500")
        return {**folder_mod.caption_record(_lens_payload()), "final_caption": "asked again"}

    monkeypatch.setattr(folder_mod, "caption_file", fail_b)
    assert main(_folder_cli(photos, out, cache, "--recaption")) == 0

    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    captions = {photo["id"]: photo["caption"]["final_caption"] for photo in after["photos"]}
    assert captions == {id_a: "asked again", id_b: prior_b["caption"]["final_caption"]}
    assert after["queue"] == 0
    assert (out / prior_b["image"]).is_file()
    assert (out / prior_b["thumb"]).is_file()


def test_lens_not_ready_does_not_seal_a_partial_gallery(tmp_path, monkeypatch) -> None:
    """Cached hits may publish, but a failed wait must not finish a gallery that dropped priors."""
    import hashlib

    import pytest

    photos, out, cache, raw = _bake_named_folder(tmp_path, monkeypatch, ("a.jpg", "b.jpg"))
    before = json.loads((out / "index.json").read_text(encoding="utf-8"))
    sha_a = hashlib.sha256(raw["a.jpg"]).hexdigest()
    sha_b = hashlib.sha256(raw["b.jpg"]).hexdigest()
    assert remember_caption_choice(cache, sha_a, final_caption="fresh cached caption", selected_category="setting")
    (cache / f"{sha_b}.json").unlink()

    def _down(_url: str) -> None:
        raise SystemExit("lens unreachable")

    monkeypatch.setattr(folder_mod, "wait_until_ready", _down)
    with pytest.raises(SystemExit):
        main(_folder_cli(photos, out, cache))

    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    captions = {photo["id"]: photo["caption"]["final_caption"] for photo in after["photos"]}
    prior = {photo["id"]: photo["caption"]["final_caption"] for photo in before["photos"]}
    prior[sha_a[:16]] = "fresh cached caption"
    assert captions == prior
    assert after["queue"] == 1
    status = json.loads((out / "status.json").read_text(encoding="utf-8"))
    assert status["queue"] == 1
    kept_b = next(photo for photo in before["photos"] if photo["id"] == sha_b[:16])
    assert (out / kept_b["image"]).is_file()
    assert (out / kept_b["thumb"]).is_file()


def test_caption_choice_survives_cache_oserror_and_caches_remaining_ids(tmp_path, monkeypatch, capsys) -> None:
    """An OSError writing one cache entry must not drop the HTTP response or skip later ids."""
    import hashlib

    photos, out, cache, raw = _bake_named_folder(tmp_path, monkeypatch, ("a.jpg", "b.jpg"))
    sha_a = hashlib.sha256(raw["a.jpg"]).hexdigest()
    sha_b = hashlib.sha256(raw["b.jpg"]).hexdigest()
    id_a, id_b = sha_a[:16], sha_b[:16]

    html = tmp_path / "html"
    html.mkdir()
    (html / "index.html").write_text("gallery", encoding="utf-8")

    real_replace = folder_mod._replace_json

    def flaky_replace(dest: Path, payload: dict) -> None:
        if dest.stem.startswith(sha_a):
            raise OSError("disk full")
        real_replace(dest, payload)

    monkeypatch.setattr(folder_mod, "_replace_json", flaky_replace)

    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(html, out, cache_root=cache))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    _wait_for(f"http://127.0.0.1:{port}/health")
    try:
        req = Request(
            f"http://127.0.0.1:{port}/api/caption-choice",
            data=json.dumps({"ids": [id_a, id_b], "category": "setting"}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"},
        )
        with urlopen(req) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
        assert body == {"updated": [id_a, id_b], "skipped": []}
    finally:
        server.shutdown()
        server.server_close()

    cached_b = json.loads((cache / f"{sha_b}.json").read_text(encoding="utf-8"))
    assert cached_b["selected_category"] == "setting"
    assert "warning: could not cache caption choice" in capsys.readouterr().err


def test_caption_choice_preserves_caption_params_in_index(tmp_path, monkeypatch) -> None:
    """Rewriting index.json for a caption choice must keep top-level caption_params."""
    import hashlib

    _photos, out, _cache, raw = _bake_named_folder(tmp_path, monkeypatch, ("a.jpg",))
    sha_a = hashlib.sha256(raw["a.jpg"]).hexdigest()
    id_a = sha_a[:16]
    index = json.loads((out / "index.json").read_text(encoding="utf-8"))
    params = {"backend": "hybrid:ram+florence2", "max_tokens": 256}
    write_gallery(out, index["photos"], source="tape", caption_params=params)

    html = tmp_path / "html"
    html.mkdir()
    (html / "index.html").write_text("gallery", encoding="utf-8")

    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(html, out))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    _wait_for(f"http://127.0.0.1:{port}/health")
    try:
        req = Request(
            f"http://127.0.0.1:{port}/api/caption-choice",
            data=json.dumps({"ids": [id_a], "category": "setting"}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"},
        )
        with urlopen(req) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
        assert body == {"updated": [id_a], "skipped": []}
    finally:
        server.shutdown()
        server.server_close()

    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert after["source"] == "tape"
    assert after["caption_params"] == params
    assert after["photos"][0]["caption"]["selected_category"] == "setting"


@pytest.mark.xfail(
    strict=True, reason="bughunt ea27bec098: prior photos dropped when a partial folder rebake aborts; fix pending"
)
def test_stream_folder_keeps_uncached_prior_photos_when_rebake_aborts_with_cache_hits(tmp_path, monkeypatch) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(_jpeg("#224466"))
    (photos / "b.jpg").write_bytes(_jpeg("#664422"))
    out = tmp_path / "data"
    cache = tmp_path / "cache"

    monkeypatch.setattr(folder_mod, "wait_until_ready", lambda _url: None)
    monkeypatch.setattr(
        folder_mod, "caption_file", lambda _url, _path, _data: folder_mod.caption_record(_lens_payload())
    )
    folder_mod.stream_folder(photos, "http://127.0.0.1:9", out, cache=cache)
    before = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert len(before["photos"]) == 2

    # One published photo hits the cache while the other misses it and needs lens.
    sha_b = folder_mod.file_sha256(photos / "b.jpg")
    (cache / f"{sha_b}.json").unlink()

    def _down(_url: str) -> None:
        raise SystemExit("lens unreachable")

    monkeypatch.setattr(folder_mod, "wait_until_ready", _down)
    with pytest.raises(SystemExit):
        folder_mod.stream_folder(photos, "http://127.0.0.1:9", out, cache=cache)

    after = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert [p["id"] for p in after["photos"]] == [p["id"] for p in before["photos"]]
    assert after["queue"] == 0
    assert json.loads((out / "status.json").read_text(encoding="utf-8"))["queue"] == 0
    for photo in after["photos"]:
        for rel in (photo["image"], photo["thumb"], photo["xmp"], *(t["src"] for t in photo["thumbs"])):
            assert (out / rel).is_file(), rel


@pytest.mark.xfail(
    strict=True, reason="bughunt ea27bec098: prior photos dropped when a partial folder rebake aborts; fix pending"
)
def test_stream_folder_keeps_prior_photos_when_partial_rebake_fails_or_aborts(tmp_path, monkeypatch) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(_jpeg("#113355"))
    (photos / "b.jpg").write_bytes(_jpeg("#553311"))
    out = tmp_path / "data"

    monkeypatch.setattr(folder_mod, "wait_until_ready", lambda _url: None)
    monkeypatch.setattr(
        folder_mod, "caption_file", lambda _url, _path, _data: folder_mod.caption_record(_lens_payload())
    )
    folder_mod.stream_folder(photos, "http://127.0.0.1:9", out)
    before = json.loads((out / "index.json").read_text(encoding="utf-8"))
    old_caption = before["photos"][1]["caption"]["final_caption"]

    def _flaky(_url: str, path: Path, _data: bytes) -> dict:
        if path.name == "b.jpg":
            raise folder_mod.LensError("HTTP 500")
        payload = _lens_payload()
        payload["final_caption"] = "updated a"
        return folder_mod.caption_record(payload)

    monkeypatch.setattr(folder_mod, "caption_file", _flaky)
    stats = folder_mod.stream_folder(photos, "http://127.0.0.1:9", out, recaption=True)
    assert stats.baked == 1
    after_fail = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert [p["id"] for p in after_fail["photos"]] == [p["id"] for p in before["photos"]]
    assert [p["caption"]["final_caption"] for p in after_fail["photos"]] == ["updated a", old_caption]
    for photo in after_fail["photos"]:
        assert (out / photo["image"]).is_file() and (out / photo["thumb"]).is_file()

    def _abort_midway(_url: str, path: Path, _data: bytes) -> dict:
        if path.name == "b.jpg":
            raise SystemExit("interrupted")
        payload = _lens_payload()
        payload["final_caption"] = "second update a"
        return folder_mod.caption_record(payload)

    monkeypatch.setattr(folder_mod, "caption_file", _abort_midway)
    with pytest.raises(SystemExit):
        folder_mod.stream_folder(photos, "http://127.0.0.1:9", out, recaption=True)

    after_abort = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert [p["id"] for p in after_abort["photos"]] == [p["id"] for p in before["photos"]]
    assert [p["caption"]["final_caption"] for p in after_abort["photos"]] == ["second update a", old_caption]
    assert after_abort["queue"] == 0
    assert json.loads((out / "status.json").read_text(encoding="utf-8"))["queue"] == 0
