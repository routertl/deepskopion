# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P2.459: lock_check_leg's verdict when the vendor tool is not installed on the machine judging the lock.

Measured 2026-12-03 on the public CI floor leg (no Quartus, no Vivado on the runner): rr 5.8.0 `rr lock --check`
reported, as the only difference, "toolchain.version: '25.3' → 'not-found'" for de25_datalogger and "'2024.1' →
'not-found'" for zybo_datalogger, and the leg judged both locks STALE (exit 1). 'not-found' is rr's detector saying
the tool is absent, not a different version. A stand-in rr prints that exact text, so these tests need no vendor tool.
"""
import importlib.util
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _leg():
    spec = importlib.util.spec_from_file_location("lock_check_leg_absent_tool", ROOT / "tools" / "lock_check_leg.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _fake_rr(tmp_path: Path, diffs: list[str]) -> str:
    """A stand-in rr whose `lock --check` prints rr 5.8.0's mismatch block, byte for byte as on the CI log of run
    47062679825, and exits 1."""
    block = ("\n  Checking targets/de25_datalogger.routertl.lock...\n"
             f"  Lockfile mismatch \u2014 {len(diffs)} difference(s):\n\n"
             + "".join(f"     {d}\n" for d in diffs)
             + "\n  Run 'rr lock' to update the lockfile.\n")
    (tmp_path / "check.txt").write_text(block, encoding="utf-8")
    rr = tmp_path / "rr"
    rr.write_text("#!/bin/sh\n"
                  'if [ "$1 $2" = "lock --check" ]; then cat "$(dirname "$0")/check.txt"; exit 1; fi\n'
                  "exit 0\n", encoding="utf-8")
    rr.chmod(rr.stat().st_mode | stat.S_IXUSR)
    return str(rr)


def test_an_absent_vendor_tool_alone_is_not_judged_stale(tmp_path):
    leg = _leg()
    rc, out = leg._check(_fake_rr(tmp_path, ["toolchain.version: '25.3' → 'not-found'"]), "de25_datalogger")
    assert rc == 0, (f"rr found no Quartus on this machine ('not-found') and nothing else differs, yet the leg "
                     f"judged the lock STALE (rc {rc}); an absent tool is not lock drift:\n{out}")
    assert leg.NOT_CHECKABLE in out, "the leg must still say that the toolchain version could not be checked here"


def test_a_block_that_lists_fewer_lines_than_its_header_stays_stale(tmp_path):
    """The header's count is the authority: a block whose lines do not add up is not judged as absent-tool only."""
    leg = _leg()
    rr = _fake_rr(tmp_path, ["toolchain.version: '25.3' → 'not-found'"])
    block = (tmp_path / "check.txt").read_text(encoding="utf-8").replace("1 difference(s)", "2 difference(s)")
    (tmp_path / "check.txt").write_text(block, encoding="utf-8")
    rc, out = leg._check(rr, "de25_datalogger")
    assert rc == 1, f"header says 2 differences, 1 line shown: must stay STALE (rc {rc}):\n{out}"


def test_the_leg_prints_the_unchecked_toolchain_version(tmp_path, capsys):
    leg = _leg()
    rc, out = leg._check(_fake_rr(tmp_path, ["toolchain.version: '2024.1' → 'not-found'"]), "zybo_datalogger")
    report = getattr(leg, "report", None)
    assert report is not None, "the leg has no report(target, rc, out): it prints nothing for a lock that held"
    report("zybo_datalogger", rc, out)
    printed = capsys.readouterr().out
    assert rc == 0 and leg.NOT_CHECKABLE in printed and "'2024.1' → 'not-found'" in printed, (
        f"a lock that held only because the vendor tool is absent must be reported, never silent: {printed!r}")


@pytest.mark.parametrize("diffs", [
    ["toolchain.version: '25.3' → '25.1'"],
    ["toolchain.version: '25.3' → 'not-found'", "sources.hw/rtl/top.vhd.sha256: 'aa' → 'bb'"],
    # T5 rv-1571c80287: rr prints an added/removed entry without an arrow (Rich strips the [added] tag)
    ["toolchain.version: '25.3' → 'not-found'", "sources: hw/rtl/new_block.vhd"],
])
def test_a_real_difference_stays_stale(tmp_path, diffs):
    leg = _leg()
    rc, out = leg._check(_fake_rr(tmp_path, diffs), "de25_datalogger")
    assert rc == 1, f"a present tool at another version, or any other difference, must stay STALE (rc {rc}):\n{out}"


def _ci_repo(tmp_path: Path) -> Path:
    """A scratch repo with one tracked target lock, as on the CI floor leg (DS-P2.287 per-target layout)."""
    work = tmp_path / "work"
    (work / "tools").mkdir(parents=True)
    (work / "tools" / "lock_check_leg.py").write_text((ROOT / "tools" / "lock_check_leg.py").read_text(encoding="utf-8"),
                                                      encoding="utf-8")
    for rel, body in (("targets/de25_datalogger.routertl.lock", "version: 1\nsources: []\n"),
                      ("targets/de25_datalogger.yml", "project:\n  name: de25\n"),
                      ("project.yml", "target: targets/de25_datalogger.yml\n")):
        path = work / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["add", "-A"],
                 ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "base"]):
        subprocess.run(["git", "-C", str(work), *args], check=True, capture_output=True)
    return work


@pytest.mark.parametrize("diffs, want", [
    (["toolchain.version: '25.3' → 'not-found'"], 0),
    (["toolchain.version: '25.3' → 'not-found'", "sources: hw/rtl/new_block.vhd"], 1),
])
def test_the_ci_step_exit_code(tmp_path, diffs, want):
    """What the CI step judges: `python tools/lock_check_leg.py --all`'s exit code with DS_RR_BIN set (ci.yml)."""
    repo = _ci_repo(tmp_path)
    rr = _fake_rr(tmp_path, diffs)
    env = {"PATH": "/usr/bin:/bin", "DS_RR_BIN": rr, "HOME": str(repo)}
    proc = subprocess.run([sys.executable, "tools/lock_check_leg.py", "--all"], cwd=repo, env=env, text=True,
                          capture_output=True, check=False)
    assert proc.returncode == want, f"--all exited {proc.returncode}, want {want}:\n{proc.stdout}{proc.stderr}"
