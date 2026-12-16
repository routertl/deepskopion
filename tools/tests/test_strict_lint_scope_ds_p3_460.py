# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P3.460: the strict lint ratchet measures hw/rtl, and a scan of 0 files cannot pass it.

rr linting with the declared profile and no --src scans the default `src` forest, which does not exist here: 0 files,
one PROFILE-SOURCES error, and no per-file findings. A ratchet that read that as "no findings" would hold against an
empty baseline or call the baseline stale against a full one, for the wrong reason. These tests pin that the ratchet
passes `--src hw/rtl` and that a PROFILE-SOURCES finding is "could not judge" (exit 2), never a hold or a fall.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "lint" / "strict_lint_ratchet.py"
PROFILE = "routertl-vhdl-strict-provisional"
ZERO_FILES = {"profile": PROFILE, "findings": [{
    "file": "/work/deepskopion", "line": 0, "rule_id": "PROFILE-SOURCES", "severity": "error",
    "message": f"profile {PROFILE} scanned 0 vhdl files; check the declared source directories and language"}]}
ONE_FINDING = {"profile": PROFILE, "findings": [
    {"file": "hw/rtl/a.vhd", "line": 1, "rule_id": "RTV-V-008", "severity": "error"},
    {"file": "hw/rtl/a.vhd", "line": 2, "rule_id": "RTV-V-008", "severity": "error"}]}


def _scratch(tmp: Path, counts: dict) -> tuple[Path, Path, Path]:
    """A repo holding the real ratchet, a tracked hw/rtl/a.vhd and a baseline; an rr stand-in that logs every call and
    copies the file the test puts at <tmp>/next_findings.json."""
    repo = tmp / "work"
    (repo / "tools" / "lint").mkdir(parents=True)
    (repo / "hw" / "rtl").mkdir(parents=True)
    shutil.copy(TOOL, repo / "tools" / "lint" / TOOL.name)
    (repo / "hw" / "rtl" / "a.vhd").write_text("-- a\n")
    prof = tmp / "profile.yml"
    prof.write_text("name: stub\n")
    sha = hashlib.sha256(prof.read_bytes()).hexdigest()
    (repo / "tools" / "lint" / "strict_provisional_baseline.json").write_text(json.dumps({
        "schema": "deepskopion.strict-lint-baseline/v1", "profile": PROFILE, "profile_sha256": sha, "src": "hw/rtl",
        "total": sum(n for r in counts.values() for n in r.values()), "counts": counts}))
    interp = tmp / "fakepy"
    interp.write_text(f'#!/bin/bash\nif [ "$1" = "-c" ]; then echo "{prof}"; exit 0; fi\nexec /bin/bash "$@"\n')
    interp.chmod(0o755)
    stub = tmp / "rr"
    stub.write_text(f"""#!{interp}
echo "rr $*" >> "{tmp}/rr_calls.txt"
while [ $# -gt 0 ]; do [ "$1" = "--findings" ] && {{ cp "{tmp}/next_findings.json" "$2" 2>/dev/null; }}; shift; done
exit 1
""")
    stub.chmod(0o755)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q",
                    "-m", "base"], check=True, capture_output=True)
    return repo, stub, tmp / "next_findings.json"


def _check(repo: Path, stub: Path) -> subprocess.CompletedProcess[str]:
    env = {"PATH": "/usr/bin:/bin", "DS_RR_BIN": str(stub), "HOME": str(repo)}
    return subprocess.run([sys.executable, "tools/lint/strict_lint_ratchet.py", "check"], cwd=repo, text=True,
                          capture_output=True, check=False, env=env)


def test_the_ratchet_measures_hw_rtl_with_the_named_profile(tmp_path):
    repo, stub, nxt = _scratch(tmp_path, {"hw/rtl/a.vhd": {"RTV-V-008": 2}})
    nxt.write_text(json.dumps(ONE_FINDING))
    r = _check(repo, stub)
    calls = (tmp_path / "rr_calls.txt").read_text()
    # positive control: the same stub, a real finding set equal to the baseline, holds
    assert r.returncode == 0 and "holds: 2 findings" in r.stdout, r.stdout + r.stderr
    assert (f"rr linting --profile {PROFILE} --src hw/rtl --src hw/classic_eye --src hw/classic_xb "
            f"--src hw/eye_loopback --src hw/pfsoc_rea --src hw/sim --findings") in calls, calls


def test_a_zero_file_scan_cannot_judge_against_a_full_baseline(tmp_path):
    repo, stub, nxt = _scratch(tmp_path, {"hw/rtl/a.vhd": {"RTV-V-008": 2}})
    nxt.write_text(json.dumps(ZERO_FILES))
    r = _check(repo, stub)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "scanned 0" in r.stdout, r.stdout


def test_a_zero_file_scan_does_not_hold_against_an_empty_baseline(tmp_path):
    repo, stub, nxt = _scratch(tmp_path, {})
    nxt.write_text(json.dumps(ZERO_FILES))
    r = _check(repo, stub)
    assert r.returncode == 2 and "holds" not in r.stdout, r.stdout + r.stderr
