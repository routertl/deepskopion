# rr unknown-llm (AI-generated)
"""DS-P2.445: S99deepskopion-stream makes its log writes durable.

MEASURED on the DE25: /var/log/deepskopion-stream.log lines written up to
~30 s before an outlet power cut were lost or read back as NUL bytes. The init
script wrote the python3 self-test and the datalogger arming output with a
bare `>> "${LOG_FILE}"` redirect, and the daemon only through its stderr
redirect. Now each one-shot write is followed by `sync`, and the daemon is
started with `--log-file "${LOG_FILE}"` so it fsyncs every line itself.

Runs the real init script (not a reimplementation) against a scratch tree via
DS_ROOT_PREFIX, with fake `python3` and `sync` first on PATH, the same harness
style as test_stream_init_python_self_test.py. The fakes append one line each
to an event file, so the ORDER of python3 runs and syncs is observed, and the
fake `sync` records the log size at the moment it runs.
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

_LINUX_DIR = Path(__file__).resolve().parents[1]
_INIT_SCRIPT = _LINUX_DIR / "rootfs_overlay" / "etc" / "init.d" / "S99deepskopion-stream"
_LOG_REL = "var/log/deepskopion-stream.log"
_WAIT_S = 10.0

#: What the fake python3 prints for each one-shot (the init script appends it to the log).
_SELFTEST_OUT = "fake-selftest\n"      # 14 bytes
_ARM_OUT = "fake-arm\n"                # 9 bytes


def _fakes(tmp_path: Path, *, selftest_rc=0, arm_rc=0, sync_rc=0):
    """Fake python3 + sync on a private bin dir; returns (root, bin_dir, events_file)."""
    root = tmp_path / "rootfs"
    (root / "usr/local/share/deepskopion").mkdir(parents=True)
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    events = tmp_path / "events"
    log = root / _LOG_REL
    (bin_dir / "python3").write_text(
        "#!/bin/sh\n"
        f"printf 'python3 %s\\n' \"$*\" >> '{events}'\n"
        'case "$1 $2" in\n'
        f"  '-c print(1)') printf '{_SELFTEST_OUT.strip()}\\n'; exit {selftest_rc} ;;\n"
        f"  '-m sw.stream.arm_datalogger_defaults') printf '{_ARM_OUT.strip()}\\n'; exit {arm_rc} ;;\n"
        "esac\n"
        "exit 0\n",
        encoding="utf-8")
    (bin_dir / "sync").write_text(
        "#!/bin/sh\n"
        f"printf 'sync %s\\n' \"$(wc -c < '{log}' | tr -d ' ')\" >> '{events}'\n"
        f"exit {sync_rc}\n",
        encoding="utf-8")
    for f in ("python3", "sync"):
        (bin_dir / f).chmod(0o755)
    return root, bin_dir, events


def _start(root: Path, bin_dir: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DS_ROOT_PREFIX": str(root),
           "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
    return subprocess.run(["sh", str(_INIT_SCRIPT), "start"], env=env,
                          capture_output=True, text=True, check=False, timeout=60)


def _events(events: Path, *, python3_calls: int) -> list[str]:
    """The event lines, once `python3_calls` python3 runs are recorded (the daemon is backgrounded)."""
    deadline = time.monotonic() + _WAIT_S
    lines: list[str] = []
    while time.monotonic() < deadline:
        text = events.read_text(encoding="utf-8") if events.exists() else ""
        lines = text.split("\n")[:-1]
        if sum(ln.startswith("python3 ") for ln in lines) >= python3_calls and text.endswith("\n"):
            break
        time.sleep(0.02)
    return lines


def test_a_sync_follows_each_one_shot_log_write_and_the_daemon_gets_log_file(tmp_path):
    root, bin_dir, events_file = _fakes(tmp_path)
    proc = _start(root, bin_dir)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    events = _events(events_file, python3_calls=3)
    log = root / _LOG_REL
    assert events[:4] == [
        "python3 -c print(1)",
        "sync 14",                                   # the self-test line is in the log when sync runs
        "python3 -m sw.stream.arm_datalogger_defaults",
        "sync 23",                                   # 14 + the arming line
    ], events
    assert len(events) == 5, events
    daemon = events[4].split()
    assert daemon[:3] == ["python3", "-m", "sw.stream"], events[4]
    assert "--log-file" in daemon, f"the daemon is not given --log-file: {events[4]}"
    assert daemon[daemon.index("--log-file") + 1] == str(log), events[4]


def test_a_failing_self_test_still_refuses_to_start_when_sync_succeeds(tmp_path):
    """The `if !` must see python3's status, not sync's."""
    root, bin_dir, events_file = _fakes(tmp_path, selftest_rc=1)
    proc = _start(root, bin_dir)
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "python3 self-test FAILED" in proc.stderr
    assert not (root / "var/run/deepskopion-stream.pid").exists()
    assert _events(events_file, python3_calls=1) == ["python3 -c print(1)", "sync 14"]


def test_a_failing_arming_is_still_reported_when_sync_succeeds(tmp_path):
    root, bin_dir, events_file = _fakes(tmp_path, arm_rc=1)
    proc = _start(root, bin_dir)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "datalogger arming failed" in proc.stderr
    _events(events_file, python3_calls=3)


def test_a_failing_sync_does_not_fail_a_passing_self_test_or_arming(tmp_path):
    root, bin_dir, events_file = _fakes(tmp_path, sync_rc=1)
    proc = _start(root, bin_dir)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "self-test FAILED" not in proc.stderr
    assert "arming failed" not in proc.stderr
    assert (root / "var/run/deepskopion-stream.pid").is_file()
    _events(events_file, python3_calls=3)
