# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P2.266: S99deepskopion-stream start() never starts a second daemon.

Before the fix, start() ran the python self-test, armed the datalogger defaults and backgrounded
`python3 -m sw.stream ...` without looking at the pidfile, then overwrote it. A start on a board whose daemon was running
put two readers on one DDR ring (both write RING_READ_PTR, Haz.59), re-armed the datalogger under a live drain, and lost
the first daemon's pid, so a later stop stopped only the second.

The real init script runs against a scratch tree through DS_ROOT_PREFIX. python3 is a shim first on PATH: `-c` passes
the self-test, `-m sw.stream.arm_datalogger_defaults` records an arming, and `-m sw.stream ...` records its pid and stays
alive like the daemon. Every process a test starts is stopped at its end.
"""
from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

_LINUX_DIR = Path(__file__).resolve().parents[1]
_INIT_SCRIPT = _LINUX_DIR / "rootfs_overlay" / "etc" / "init.d" / "S99deepskopion-stream"
_PID = "var/run/deepskopion-stream.pid"

_SHIM = """#!/bin/sh
case "$1 $2" in
  "-c "*) exit 0 ;;
  "-m sw.stream.arm_datalogger_defaults") echo armed >> "{root}/armings"; exit 0 ;;
  "-m sw.stream") echo $$ >> "{root}/daemons"; trap 'exit 0' TERM; while :; do sleep 0.2; done ;;
esac
exit 3
"""


@pytest.fixture()
def board(tmp_path):
    root = tmp_path / "rootfs"
    (root / "usr/local/share/deepskopion").mkdir(parents=True)
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    shim = bin_dir / "python3"
    shim.write_text(_SHIM.format(root=root), encoding="utf-8")
    shim.chmod(0o755)
    env = {**os.environ, "DS_ROOT_PREFIX": str(root), "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
    started: list[int] = []
    yield root, env, started
    for pid in started + _pids(root / "daemons"):
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def _pids(path: Path) -> list[int]:
    return [int(x) for x in path.read_text().split()] if path.is_file() else []


def _start(env: dict) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(_INIT_SCRIPT), "start"], env=env, capture_output=True, text=True, check=False,
                          timeout=60)


def _wait_daemons(root: Path, n: int) -> list[int]:
    end = time.time() + 10
    while time.time() < end and len(_pids(root / "daemons")) < n:
        time.sleep(0.05)
    return _pids(root / "daemons")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_a_second_start_keeps_one_daemon_and_the_pidfile(board):
    root, env, _ = board
    first = _start(env)
    assert first.returncode == 0, first.stdout + first.stderr
    daemons = _wait_daemons(root, 1)
    assert len(daemons) == 1, daemons
    pidfile = (root / _PID).read_text()
    assert int(pidfile) == daemons[0], "the pidfile does not name the daemon process"

    second = _start(env)
    time.sleep(1.0)
    out = second.stdout + second.stderr
    assert second.returncode == 0, out
    assert "already running" in out, out
    assert _pids(root / "daemons") == daemons, f"a second daemon started: {_pids(root / 'daemons')}"
    assert (root / _PID).read_text() == pidfile, "the second start rewrote the pidfile"
    assert (root / "armings").read_text().count("armed") == 1, "the datalogger was re-armed under the live daemon"
    assert _alive(daemons[0])


def test_a_stale_pidfile_does_not_stop_a_start(board):
    root, env, _ = board
    gone = subprocess.Popen(["true"])
    gone.wait()
    (root / _PID).parent.mkdir(parents=True)
    (root / _PID).write_text(f"{gone.pid}\n")
    proc = _start(env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(_wait_daemons(root, 1)) == 1, "a pidfile naming a dead process blocked the start"


def test_a_pidfile_naming_another_live_process_does_not_stop_a_start(board):
    root, env, started = board
    other = subprocess.Popen(["sleep", "30"])
    started.append(other.pid)
    (root / _PID).parent.mkdir(parents=True)
    (root / _PID).write_text(f"{other.pid}\n")
    proc = _start(env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(_wait_daemons(root, 1)) == 1, "a pidfile naming a live non-daemon process blocked the start"
