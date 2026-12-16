# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P2.350 follow-up: both Buildroot scripts refuse a PATH with whitespace before they clone.

sw/linux/pfsoc/build_python_overlay.sh had no such check: with the Windows PATH a default WSL
install appends, it cloned Buildroot and stopped at its dependency check. Both scripts now source
sw/linux/check_build_path.sh.

Each test runs the real script with PATH set to a scratch directory in which git, make and python3
are stubs that print STUB-REACHED and exit 97, so no run can clone or build.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = {
    "armhf": (ROOT / "sw/linux/build_buildroot.sh", "docs/getting_started/zybo_z7_20.md"),
    "riscv64": (ROOT / "sw/linux/pfsoc/build_python_overlay.sh", "docs/getting_started/polarfire_soc_discovery.md"),
}
HELPER = ROOT / "sw/linux/check_build_path.sh"
ZYBO_GUIDE = ROOT / "docs/getting_started/zybo_z7_20.md"
REAL = ["bash", "bc", "cmp", "cpio", "file", "find", "g++", "gcc", "patch", "perl", "rsync", "sed", "tar",
        "unzip", "wget", "which", "xargs", "dirname", "cp"]
STUBBED = ["git", "make", "python3"]


def run(tmp_path: Path, script: Path, spaced: bool) -> subprocess.CompletedProcess[str]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for prog in REAL:
        real = shutil.which(prog)
        assert real, f"the host running this test lacks {prog}"
        (bindir / prog).symlink_to(real)
    for prog in STUBBED:
        stub = bindir / prog
        stub.write_text("#!/bin/sh\necho STUB-REACHED\nexit 97\n")
        stub.chmod(0o755)
    path = str(bindir)
    if spaced:
        entry = tmp_path / "Program Files" / "x"
        entry.mkdir(parents=True)
        path = f"{path}:{entry}"
    return subprocess.run(["/bin/bash", str(script)], env={"PATH": path, "HOME": str(tmp_path)},
                          capture_output=True, text=True, errors="replace", timeout=60)


def fix_line() -> str:
    lines = [ln.strip() for ln in ZYBO_GUIDE.read_text(encoding="utf-8").splitlines()
             if ln.strip().startswith("export PATH=\"$(printf")]
    assert len(lines) == 1, lines
    return lines[0]


@pytest.mark.parametrize("name", SCRIPTS)
def test_a_spaced_path_entry_is_refused_before_anything_runs(tmp_path: Path, name: str):
    script, guide = SCRIPTS[name]
    r = run(tmp_path, script, spaced=True)
    assert r.returncode == 2, (r.returncode, r.stdout, r.stderr)
    assert "STUB-REACHED" not in r.stdout, "the script went past the check"
    assert "whitespace" in r.stderr and guide in r.stderr, r.stderr
    assert fix_line() in r.stderr, "the printed fix is not the guide's line"


@pytest.mark.parametrize("name", SCRIPTS)
def test_control_a_clean_path_passes_the_check(tmp_path: Path, name: str):
    r = run(tmp_path, SCRIPTS[name][0], spaced=False)
    assert r.returncode == 97 and "STUB-REACHED" in r.stdout, (r.returncode, r.stdout, r.stderr)
    assert "whitespace" not in r.stderr


def test_both_scripts_share_the_one_check():
    assert HELPER.is_file()
    for script, _ in SCRIPTS.values():
        # the lines bash runs: a comment naming the helper is not a script using it
        code = [ln.strip() for ln in script.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith("#")]
        sourced = [i for i, ln in enumerate(code) if re.fullmatch(r"\. \.\.?/check_build_path\.sh", ln)]
        called = [i for i, ln in enumerate(code) if ln.startswith("check_build_path ")]
        assert len(sourced) == 1 and len(called) == 1 and sourced[0] < called[0], f"{script.name} does not source and call it"
        clone = [i for i, ln in enumerate(code) if "git clone" in ln]
        assert clone and called[0] < clone[0], f"{script.name} checks after it clones"
        assert not any("[[:space:]]" in ln for ln in code), f"{script.name} carries its own copy of the check"
