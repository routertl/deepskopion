# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P2.461: the strict lint ratchet measures every hw/ directory that holds HDL, not only hw/rtl.

HDL in hw/classic_eye, hw/classic_xb, hw/eye_loopback, hw/pfsoc_rea and hw/sim was invisible to the ratchet: a strict
regression there passed the gate. These tests pin the effect (a finding planted in hw/classic_xb or hw/eye_loopback
makes `check` exit 1 naming the file), the inventory (every tracked HDL directory under hw/ is measured or excluded
with a reason) and that the guard fires on a new, unlisted directory.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "lint" / "strict_lint_ratchet.py"
PROFILE = "routertl-vhdl-strict-provisional"


def _load():
    spec = importlib.util.spec_from_file_location("strict_lint_ratchet_ds_p2_461", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _scratch(tmp: Path, dirs: tuple[str, ...], counts: dict) -> tuple[Path, Path, Path]:
    """A repo holding the real ratchet, one tracked a.vhd per directory in `dirs`, and a baseline; an rr stand-in that
    logs every call and copies the file the test puts at <tmp>/next_findings.json."""
    repo = tmp / "work"
    (repo / "tools" / "lint").mkdir(parents=True)
    shutil.copy(TOOL, repo / "tools" / "lint" / TOOL.name)
    for d in dirs:
        (repo / d).mkdir(parents=True)
        (repo / d / "a.vhd").write_text("-- a\n")
    prof = tmp / "profile.yml"
    prof.write_text("name: stub\n")
    sha = hashlib.sha256(prof.read_bytes()).hexdigest()
    (repo / "tools" / "lint" / "strict_provisional_baseline.json").write_text(json.dumps({
        "schema": "deepskopion.strict-lint-baseline/v1", "profile": PROFILE, "profile_sha256": sha,
        "src": list(dirs), "total": sum(n for r in counts.values() for n in r.values()), "counts": counts}))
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


def _findings(*pairs: tuple[str, str]) -> str:
    return json.dumps({"profile": PROFILE, "findings": [
        {"file": f, "line": 1, "rule_id": r, "severity": "error"} for f, r in pairs]})


def _check(repo: Path, stub: Path, tool: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {"PATH": "/usr/bin:/bin", "DS_RR_BIN": str(stub), "HOME": str(repo)}
    return subprocess.run([sys.executable, str(tool or repo / "tools/lint/strict_lint_ratchet.py"), "check"],
                          cwd=repo, text=True, capture_output=True, check=False, env=env)


SCRATCH_DIRS = ("hw/rtl", "hw/classic_xb", "hw/eye_loopback")
BASE = {"hw/rtl/a.vhd": {"RTV-V-008": 1}}


def test_a_finding_planted_in_each_newly_measured_dir_is_a_rise_naming_the_file(tmp_path):
    for d in ("hw/classic_xb", "hw/eye_loopback"):
        sub = tmp_path / d.replace("/", "_")
        sub.mkdir()
        repo, stub, nxt = _scratch(sub, SCRATCH_DIRS, BASE)
        nxt.write_text(_findings(("hw/rtl/a.vhd", "RTV-V-008")))
        ok = _check(repo, stub)
        assert ok.returncode == 0 and "holds: 1 findings" in ok.stdout, "positive control: " + ok.stdout + ok.stderr
        nxt.write_text(_findings(("hw/rtl/a.vhd", "RTV-V-008"), (f"{d}/a.vhd", "RTV-V-004")))
        r = _check(repo, stub)
        assert r.returncode == 1 and f"{d}/a.vhd: RTV-V-004 0 -> 1" in r.stdout, r.stdout + r.stderr
        calls = (sub / "rr_calls.txt").read_text()
        assert f"--src {d}" in calls, calls


def test_every_tracked_hdl_directory_under_hw_is_measured_or_excluded_with_a_reason():
    mod = _load()
    assert mod.unmeasured_hdl_dirs(ROOT) == [], (
        "an hw/ directory holds tracked HDL that the strict lint ratchet neither measures nor excludes: add it to SRCS "
        "or to EXCLUDED (with the reason) in tools/lint/strict_lint_ratchet.py")
    assert all(isinstance(why, str) and len(why) > 20 for why in mod.EXCLUDED.values()), "an exclusion needs a reason"
    assert not set(mod.SRCS) & set(mod.EXCLUDED), "a directory cannot be both measured and excluded"


def test_a_new_unlisted_hw_directory_with_hdl_trips_the_guard(tmp_path):
    repo, _stub, _nxt = _scratch(tmp_path, SCRATCH_DIRS, BASE)
    mod = _load()
    assert mod.unmeasured_hdl_dirs(repo) == [], "positive control: the scratch tree is fully listed"
    (repo / "hw" / "newtop").mkdir()
    (repo / "hw" / "newtop" / "top.vhd").write_text("-- t\n")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
    assert mod.unmeasured_hdl_dirs(repo) == ["hw/newtop"]


def test_the_committed_baseline_lists_the_measured_dirs_findings():
    doc = json.loads((ROOT / "tools/lint/strict_provisional_baseline.json").read_text())
    mod = _load()
    assert doc["src"] == list(mod.SRCS)
    for d in ("hw/classic_eye", "hw/classic_xb", "hw/eye_loopback", "hw/pfsoc_rea"):
        assert any(f.startswith(d + "/") for f in doc["counts"]), f"{d} has findings but none are baselined"
    assert all(f.startswith(tuple(s + "/" for s in mod.SRCS)) for f in doc["counts"])
