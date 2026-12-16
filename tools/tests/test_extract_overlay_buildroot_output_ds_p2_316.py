# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P2.316: extract_python_overlay.sh reads the Buildroot output named by DS_BUILDROOT_OUTPUT.

Found 2026-11-15: the script hard-coded sw/linux/buildroot/output, so in a linked worktree (whose Buildroot output lives
in another checkout) it found nothing unless a gitignored symlink was made by hand; stage_dropbear_overlay.sh already
honoured DS_BUILDROOT_OUTPUT. The script now takes the target tree, the cross compiler and the host python from one
output: DS_BUILDROOT_OUTPUT when set (and only it), else the in-tree one, and fails naming what it looked for.

The real script runs from a copy of its directory; tools/native_edge_lib.py and sw/linux/clean_python_overlay.py are
recording stubs, so nothing is compiled.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = "sw/linux/extract_python_overlay.sh"
GCC = "arm-buildroot-linux-gnueabi-gcc"
RECORDER = """import json, os, sys
with open(os.environ["DS_TEST_CALLS"], "a", encoding="utf-8") as f:
    f.write(json.dumps([os.path.basename(sys.argv[0]), *sys.argv[1:]]) + "\\n")
"""


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    (repo / SCRIPT).parent.mkdir(parents=True)
    shutil.copy2(ROOT / SCRIPT, repo / SCRIPT)
    _exe(repo / "tools/native_edge_lib.py", RECORDER)
    _exe(repo / "sw/linux/clean_python_overlay.py", RECORDER)
    return repo


def _output(base: Path, marker: str) -> Path:
    """A built Buildroot output whose interpreter file carries ``marker``."""
    _exe(base / "target/usr/bin/python3.12", f"#!/bin/false\n# {marker}\n")
    (base / "target/usr/lib/python3.12").mkdir(parents=True)
    (base / "target/usr/lib/python3.12/os.py").write_text("", encoding="utf-8")
    (base / "target/lib").mkdir(parents=True)
    (base / "target/lib/libc.so.6").write_bytes(b"libc")
    _exe(base / "host/bin" / GCC, "#!/bin/sh\nexit 0\n")
    _exe(base / "host/bin/python3", "#!/bin/sh\nexit 0\n")
    return base


def _run(repo: Path, tmp: Path, br_out: Path | None) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    calls = tmp / "calls.jsonl"
    env = {k: v for k, v in os.environ.items() if k != "DS_BUILDROOT_OUTPUT"}
    env["DS_TEST_CALLS"] = str(calls)
    if br_out is not None:
        env["DS_BUILDROOT_OUTPUT"] = str(br_out)
    proc = subprocess.run(["bash", str(repo / SCRIPT)], env=env, capture_output=True, text=True, timeout=120,
                          check=False)
    got = [json.loads(line) for line in calls.read_text().splitlines()] if calls.is_file() else []
    return proc, got


def _arg(calls: list[list[str]], tool: str, flag: str) -> str:
    call = next(c for c in calls if c[0] == tool)
    return call[call.index(flag) + 1]


def test_ds_buildroot_output_is_read_for_the_tree_the_compiler_and_the_host_python(tmp_path):
    repo = _repo(tmp_path)
    other = _output(tmp_path / "other-checkout/sw/linux/buildroot/output", "other checkout")
    proc, calls = _run(repo, tmp_path, other)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    copied = repo / "sw/linux/python_overlay/usr/bin/python3.12"
    assert "other checkout" in copied.read_text(encoding="utf-8")
    assert _arg(calls, "native_edge_lib.py", "--cc") == str(other / "host/bin" / GCC)
    assert _arg(calls, "clean_python_overlay.py", "--python") == str(other / "host/bin/python3")


def test_without_the_variable_the_in_tree_output_is_read(tmp_path):
    repo = _repo(tmp_path)
    own = _output(repo / "sw/linux/buildroot/output", "own checkout")
    proc, calls = _run(repo, tmp_path, None)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    assert "own checkout" in (repo / "sw/linux/python_overlay/usr/bin/python3.12").read_text(encoding="utf-8")
    assert _arg(calls, "native_edge_lib.py", "--cc") == str(own / "host/bin" / GCC)
    assert _arg(calls, "clean_python_overlay.py", "--python") == str(own / "host/bin/python3")


def test_a_variable_naming_a_missing_output_fails_and_does_not_fall_back(tmp_path):
    repo = _repo(tmp_path)
    _output(repo / "sw/linux/buildroot/output", "own checkout")
    missing = tmp_path / "nowhere/output"
    proc, calls = _run(repo, tmp_path, missing)
    assert proc.returncode != 0, "a DS_BUILDROOT_OUTPUT naming nothing was ignored for the in-tree output"
    assert "DS_BUILDROOT_OUTPUT" in proc.stderr and str(missing) in proc.stderr, proc.stderr
    assert calls == [] and not (repo / "sw/linux/python_overlay").exists()


def test_with_neither_output_it_fails_naming_both_routes(tmp_path):
    repo = _repo(tmp_path)
    proc, calls = _run(repo, tmp_path, None)
    assert proc.returncode != 0
    assert "build_buildroot.sh" in proc.stderr and "DS_BUILDROOT_OUTPUT" in proc.stderr, proc.stderr
    assert calls == []
