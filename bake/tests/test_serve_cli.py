from __future__ import annotations

from pathlib import Path

import lightbox_bake.serve as serve_mod


def test_serve_cli_defaults_host_to_loopback(tmp_path: Path, monkeypatch) -> None:
    html = tmp_path / "html"
    html.mkdir()
    (html / "index.html").write_text("ok", encoding="utf-8")
    data = tmp_path / "data"
    captured: dict[str, object] = {}

    def fake_serve(_html: Path, _data: Path, host: str, port: int, cache_root: Path | None = None) -> None:
        captured["host"] = host
        captured["port"] = port

    monkeypatch.setattr(serve_mod, "serve", fake_serve)
    assert serve_mod.main(["--html", str(html), "--data", str(data)]) == 0
    assert captured["host"] == "127.0.0.1"
