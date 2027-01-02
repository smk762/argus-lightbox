"""docker/entrypoint.sh, run for real by sh with stand-ins for the two programs it starts."""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import time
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
# A program that is still running when the container is told to stop. `exec` keeps the recorded pid.
LONG_RUNNING = """#!/bin/sh
echo $$ > "$STATE/{name}.tmp"
mv "$STATE/{name}.tmp" "$STATE/{name}.pid"
exec sleep 60
"""


def _setup(
    tmp_path: Path, mode: str, env: dict[str, str | None], *, server: str = SERVER, bake: str = BAKE
) -> tuple[list[str], dict[str, str], Path]:
    """The command and environment that run the entrypoint with stand-ins, and the state folder it writes to."""
    state, bin_dir, photos = tmp_path / "state", tmp_path / "bin", tmp_path / "photos"
    for d in (state, bin_dir, photos):
        d.mkdir()
    for name, body in (("python", server), ("lightbox-bake", bake)):
        (bin_dir / name).write_text(body, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    script = tmp_path / "entrypoint.sh"
    script.write_text(ENTRYPOINT.read_text(encoding="utf-8").replace("/var/lib/lightbox", str(state)), encoding="utf-8")
    raw_env: dict[str, str | None] = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "STATE": str(state),
        "PHOTOS_DIR": str(photos),
        "LIGHTBOX_MODE": mode,
        **env,
    }
    clean_env = {name: value for name, value in raw_env.items() if value is not None}  # None leaves it unset
    return [shutil.which("sh") or "/bin/sh", str(script)], clean_env, state


def _run(tmp_path: Path, mode: str, **env: str | None) -> tuple[subprocess.CompletedProcess[str], Path]:
    command, full_env, state = _setup(tmp_path, mode, env)
    result = subprocess.run(command, env=full_env, capture_output=True, text=True, timeout=30, check=False)
    return result, state


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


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


def test_a_failed_bake_keeps_its_reason_and_exit_status(tmp_path: Path) -> None:
    command, env, state = _setup(
        tmp_path, "bake", {"LENS_URL": "http://lens:8100"}, bake="#!/bin/sh\necho 'lens said no' >&2\nexit 3\n"
    )
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 1
    assert "lens said no" in result.stderr
    assert "Captioning failed" in (state / "data" / "error.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("mode", "programs"), [("both", ["server", "bake"]), ("bake", ["bake"]), ("serve", ["server"])]
)
@pytest.mark.parametrize(("sig", "status"), [(signal.SIGTERM, 143), (signal.SIGINT, 130)], ids=["TERM", "INT"])
def test_a_stop_during_the_bake_ends_every_program_at_once(
    tmp_path: Path, mode: str, programs: list[str], sig: signal.Signals, status: int
) -> None:
    """`docker stop` signals only the shell, which has to pass it on before Docker's 10 s grace period ends."""
    command, env, state = _setup(
        tmp_path,
        mode,
        {"LENS_URL": "http://lens:8100"},
        server=LONG_RUNNING.format(name="server"),
        bake=LONG_RUNNING.format(name="bake"),
    )
    shell = subprocess.Popen(
        command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
    )
    try:
        pid_files = [state / f"{name}.pid" for name in programs]
        deadline = time.monotonic() + 10
        while not all(f.exists() for f in pid_files):
            assert time.monotonic() < deadline, "the entrypoint did not start its programs"
            time.sleep(0.02)
        pids = [int(f.read_text(encoding="utf-8")) for f in pid_files]
        assert shell.pid not in pids  # the shell must remain PID 1 with its traps rather than exec'ing a child
        shell.send_signal(sig)
        assert shell.wait(timeout=5) == status
        assert [pid for pid in pids if _alive(pid)] == []
        assert not (state / "data" / "error.txt").exists()  # a stop is not a captioning failure
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(shell.pid, signal.SIGKILL)
        shell.wait()
