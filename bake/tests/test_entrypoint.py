"""docker/entrypoint.sh, run for real by sh with stand-ins for the two programs it starts."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[2] / "docker" / "entrypoint.sh"

# The server's stand-in: it is still up once the bake has had its say, as the real one must be.
SERVER = """#!/bin/sh
i=0
while [ ! -s "$STATE/data/error.txt" ] && [ ! -e "$STATE/baked" ] && [ $i -lt 50 ]; do sleep 0.1; i=$((i + 1)); done
touch "$STATE/served"
"""
BAKE = """#!/bin/sh
echo "$@" > "$STATE/baked"
"""


def _run(tmp_path: Path, mode: str, **env: str | None) -> tuple[subprocess.CompletedProcess[str], Path]:
    state, bin_dir, photos = tmp_path / "state", tmp_path / "bin", tmp_path / "photos"
    for d in (state, bin_dir, photos):
        d.mkdir()
    for name, body in (("python", SERVER), ("lightbox-bake", BAKE)):
        (bin_dir / name).write_text(body, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    script = tmp_path / "entrypoint.sh"
    script.write_text(ENTRYPOINT.read_text(encoding="utf-8").replace("/var/lib/lightbox", str(state)), encoding="utf-8")
    full_env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "STATE": str(state),
        "PHOTOS_DIR": str(photos),
        "LIGHTBOX_MODE": mode,
        **env,
    }
    result = subprocess.run(
        [shutil.which("sh") or "/bin/sh", str(script)],
        env={name: value for name, value in full_env.items() if value is not None},  # None leaves it unset
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return result, state


@pytest.mark.parametrize("env", [{}, {"LENS_URL": ""}], ids=["unset", "empty"])
def test_the_server_outlives_a_bake_with_no_lens_url_and_the_status_page_gets_the_reason(
    tmp_path: Path, env: dict[str, str]
) -> None:
    result, state = _run(tmp_path, "both", **env)
    assert result.returncode == 0, result.stderr  # the server's own exit code: the shell waited for it
    assert (state / "served").exists()
    assert "LENS_URL is not set" in (state / "data" / "error.txt").read_text(encoding="utf-8")
    assert not (state / "baked").exists()


def test_bake_mode_fails_with_the_reason_when_lens_url_is_unset(tmp_path: Path) -> None:
    result, state = _run(tmp_path, "bake")
    assert result.returncode == 1
    assert "LENS_URL is not set" in result.stderr
    assert "LENS_URL is not set" in (state / "data" / "error.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("photos_dir", [None, "", "/no/such/folder"], ids=["unset", "empty", "missing"])
@pytest.mark.parametrize(("mode", "status"), [("both", 0), ("bake", 1)])
def test_a_missing_photo_folder_reaches_the_status_page_and_stops_only_the_bake(
    tmp_path: Path, mode: str, status: int, photos_dir: str | None
) -> None:
    result, state = _run(tmp_path, mode, LENS_URL="http://lens:8100", PHOTOS_DIR=photos_dir)
    assert result.returncode == status, result.stderr
    assert (state / "served").exists() == (mode == "both")
    assert "is not mounted" in result.stderr
    assert "is not mounted" in (state / "data" / "error.txt").read_text(encoding="utf-8")
    assert not (state / "baked").exists()


def test_a_lens_url_reaches_the_bake(tmp_path: Path) -> None:
    result, state = _run(tmp_path, "both", LENS_URL="http://lens:8100")
    assert result.returncode == 0, result.stderr
    assert "--lens-url http://lens:8100" in (state / "baked").read_text(encoding="utf-8")
    assert not (state / "data" / "error.txt").exists()
