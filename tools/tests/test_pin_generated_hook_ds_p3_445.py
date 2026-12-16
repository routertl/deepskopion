# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P3.445: the experimental pin-generated hook, and the internal target that carries it.

The hook pins generated build-identity packages equal between two builds (DS-P3.297: +320 4LUT unpinned, +12 4LUT
pinned). It runs only on the internal attribution target; each rule below keeps a stale or half-made pin from
changing a build quietly: HEAD binding and expiry at every stage, a digest-bound atomic snapshot, volatile lines
only, a banner, and a hook receipt written after synthesis.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
HOOK_SRC = ROOT / "tools" / "build_pin" / "pin_generated.py"
ROM = "hw/rtl/pkg/rom_info_pkg.vhd"
ID = "generated/rr_rea_build_id_pkg.vhd"
SIDE = "build/pfsoc_datalogger_pin/bitstream/deepskopion.rea_build_id"
STATE = "build/pfsoc_datalogger_pin/bitstream/deepskopion.pin_state.json"
TOMB = "build/pfsoc_datalogger_pin/bitstream/deepskopion.pin_consumed.json"
RECEIPT = "build/pfsoc_datalogger_pin/bitstream/deepskopion.pin_receipt.json"
FILES = (ROM, ID, SIDE)
MANIFEST = {"volatile_lines": {ROM: [
    {"field": "created", "pattern": r"^-- File created @.*$"},
    {"field": "git", "pattern": r"^\s*constant C_GIT_HASH\s*:.*$"},
]}}
CTRL = ".routertl_cache/pin_generated.json"


def _rom(git: str, words: str = "7518") -> str:
    value = git.rjust(8, "0")
    return (f"-- File created @{git}\nconstant C_GIT_HASH : std_logic_vector(31 downto 0) := x\"{value}\";\n"
            f"constant C_REGBANK_WORDS : {words};\n")


def _clean_env() -> dict[str, str]:
    """The caller's environment without Git's repository selectors and config (GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE,
    GIT_COMMON_DIR, GIT_OBJECT_DIRECTORY, GIT_CONFIG*): a fixture command never addresses the caller's repository."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return dict(env, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, text=True, errors="replace", capture_output=True,
                          check=True, env=_clean_env()).stdout.strip()


def _tree(path: Path, git: str, words: str = "7518") -> Path:
    """A throw-away project with the hook installed, a manifest, the generated files and a git commit."""
    (path / "tools" / "build_pin").mkdir(parents=True)
    shutil.copyfile(HOOK_SRC, path / "tools" / "build_pin" / "pin_generated.py")
    (path / "tools" / "generated_sources.yml").write_text(yaml.safe_dump(MANIFEST), encoding="utf-8")
    for rel, text in ((ROM, _rom(git, words)), (ID, f"ID-{git}\n"), (SIDE, f"SIDE-{git}\n")):
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(text, encoding="utf-8")
    _git(path, "init", "-q")
    (path / "seed.txt").write_text(git, encoding="utf-8")
    _git(path, "add", "seed.txt")
    _git(path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed")
    return path


_IDLE_DIR = Path(tempfile.mkdtemp(prefix="pin-idle-rr-"))
atexit.register(shutil.rmtree, _IDLE_DIR, ignore_errors=True)
_IDLE = _IDLE_DIR / "rr"
_IDLE.write_text("#!/bin/sh\necho '{\"ok\": true, \"data\": {\"jobs\": []}}'\n", encoding="utf-8")
_IDLE.chmod(0o755)


HDL = "build/pfsoc_datalogger_pin/project/hdl"


def _import_copies(project: Path) -> None:
    """What Libero does: copy each VHDL package of the checkout into the vendor project's hdl directory."""
    (project / HDL).mkdir(parents=True, exist_ok=True)
    for rel in (ROM, ID):
        shutil.copyfile(project / rel, project / HDL / Path(rel).name)


# The landed hook (before DS-P3.451) has no --target argument; the helper passes it only to a hook that has it, so the
# swap tests reach their assertions on the landed code instead of failing in the fixture.
HOOK_TAKES_TARGET = '"--target"' in HOOK_SRC.read_text(encoding="utf-8")
NETLIST = "build/pfsoc_datalogger_pin/project/synthesis/deepskopion_pfsoc_top.vm"
NETLIST_TEXT = "module deepskopion_pfsoc_top; // synthesized netlist\nendmodule\n"




TARGET_REL = "fixture_target.yml"  # the target file a fixture sidecar reports as the one RouteRTL built


def _write_target(project: Path, top: str) -> None:
    """The target the RouteRTL report names; the hook reads the synthesized top module from it."""
    (project / TARGET_REL).write_text(yaml.safe_dump({"project": {"name": "deepskopion", "top_module": top,
                                                                    "output_dir": "build/pfsoc_datalogger_pin"}}),
                                                  encoding="utf-8")


def _write_netlist(project: Path, text: str, *, only_if_absent: bool = True, name: str | None = None,
                   top: str | None = None) -> None:
    path = project / NETLIST
    if name:
        path = path.with_name(name)
    if not (project / TARGET_REL).is_file():
        _write_target(project, "deepskopion_pfsoc_top")
    if path.is_file() and only_if_absent:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    # RouteRTL's report of the artifact (what the real synthesis writes next to it)
    path.with_name(path.name + ".provenance.json").write_text(
        json.dumps({"artifact_name": path.name, "stage": "synthesis", "target": "microchip-mpfs095t",
                    "top_module": top or path.name[:-3], "target_yml": TARGET_REL}), encoding="utf-8")


def _target_args() -> tuple[str, ...]:
    """What _run prepends for --receipt/--check, for the tests that launch the hook themselves."""
    return ("--target", TARGET_REL) if HOOK_TAKES_TARGET else ()


def _run(project: Path, *args: str, job: str = "", rr: Path | None = None,
         cache_off: bool = True, imported: bool = True, cold: bool = True,
         netlist: bool = True, target: str | None = "default") -> subprocess.CompletedProcess:
    if cold and args[:1] == ("--state",):  # a pre_build starts from a clean output dir: no project exists yet
        shutil.rmtree(project / "build" / "pfsoc_datalogger_pin" / "project", ignore_errors=True)
    if imported and args[:1] in (("--receipt",), ("--check",)):
        _import_copies(project)
    if (project / CTRL).is_file() and args[:1] in (("--receipt",), ("--check",)) and not (project / TARGET_REL).is_file():
        _write_target(project, "deepskopion_pfsoc_top")  # the declared target exists whatever the netlist setup omits
    if netlist and (project / CTRL).is_file() and args[:1] == ("--receipt",):  # a pinned synthesis leaves its netlist where RouteRTL stamps it
        _write_netlist(project, NETLIST_TEXT)
    if args[:1] in (("--receipt",), ("--check",)) and target is not None and HOOK_TAKES_TARGET:
        args = ("--target", TARGET_REL if target == "default" else target, *args)
    env = {**_clean_env(), "RR_JOB_ID": job, "RR_BIN": str(rr or _IDLE)}
    env.pop("RR_NO_BUILD_CACHE", None)
    if cache_off:
        env["RR_NO_BUILD_CACHE"] = "1"
    return subprocess.run([sys.executable, str(project / "tools" / "build_pin" / "pin_generated.py"), *args],
                          cwd=project, text=True, errors="replace", capture_output=True, check=False, env=env)


def _read(project: Path, rel: str) -> str:
    return (project / rel).read_text(encoding="utf-8")


def _conf(project: Path) -> dict:
    return json.loads(_read(project, CTRL))


def _put(project: Path, **changes) -> None:
    conf = {**_conf(project), **changes}
    (project / CTRL).write_text(json.dumps(conf), encoding="utf-8")


def _apply(store: Path) -> tuple[str, ...]:
    return ("arm", "apply", str(store), "--expect-digest", hashlib.sha256((store / "K-meta.json").read_bytes()).hexdigest())


def _recorded(tmp_path: Path) -> tuple[Path, Path]:
    store = tmp_path / "store"
    base = _tree(tmp_path / "base", "aaaa")
    assert _run(base, "arm", "record", str(store)).returncode == 0
    result = _run(base, "--state", STATE, *FILES)
    assert result.returncode == 0, result.stderr
    return base, store


def _applying(tmp_path: Path, git: str = "bbbb", words: str = "7518") -> tuple[Path, Path]:
    _, store = _recorded(tmp_path)
    after = _tree(tmp_path / "after", git, words)
    armed = _run(after, *_apply(store))
    assert armed.returncode == 0, armed.stderr
    return after, store


def test_record_then_apply_pins_volatile_lines_and_whole_files(tmp_path: Path) -> None:
    base = tmp_path / "base"
    after, _ = _applying(tmp_path)
    result = _run(after, "--state", STATE, *FILES)
    assert result.returncode == 0, result.stderr
    assert _read(after, ROM) == _read(base, ROM)
    assert (_read(after, ID), _read(after, SIDE)) == ("ID-aaaa\n", "SIDE-aaaa\n")


def test_apply_is_loud_on_both_streams(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    result = _run(after, "--state", STATE, *FILES)
    assert "PIN-GENERATED APPLIED" in result.stdout and "PIN-GENERATED APPLIED" in result.stderr
    assert "pinned " + ROM in result.stdout


def test_the_receipt_is_written_after_synthesis_only_and_names_the_job(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert not (after / RECEIPT).exists()
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert not (after / RECEIPT).exists()
    assert _run(after, "--receipt", RECEIPT, *FILES, job="job42").returncode == 0
    receipt = json.loads(_read(after, RECEIPT))
    assert receipt["job"] == "job42" and "not a bitstream confirmation" in receipt["kind"]
    assert receipt["live_head"] == _git(after, "rev-parse", "HEAD")
    assert receipt["pinned_from_head"] == _git(tmp_path / "base", "rev-parse", "HEAD")
    assert receipt["sha256_now"].keys() == set(FILES)


def test_no_receipt_when_the_pin_did_not_hold(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    (after / ROM).write_text(_rom("tampered"), encoding="utf-8")
    result = _run(after, "--receipt", RECEIPT, *FILES)
    assert result.returncode == 2 and "no longer matches" in result.stderr
    assert not (after / RECEIPT).exists()


def test_the_jobs_rom_info_stage_stamp_carries_the_pinned_bytes(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    stamp = after / "build" / ".rom_info_stage_stamp_job42"
    stamp.parent.mkdir(exist_ok=True)
    stamp.write_text(_rom("bbbb"), encoding="utf-8")
    assert _run(after, *FILES, job="job42").returncode == 0
    assert stamp.read_text(encoding="utf-8") == _read(after, ROM) == _rom("aaaa")


def test_a_later_stage_that_regenerates_the_live_files_is_pinned_again(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    for stage in range(2):
        (after / ROM).write_text(_rom("dead" + str(stage)), encoding="utf-8")
        (after / ID).write_text("ID-live\n", encoding="utf-8")
        (after / SIDE).write_text("SIDE-live\n", encoding="utf-8")
        again = _run(after, "--state", STATE, *FILES)
        assert again.returncode == 0 and "PIN-GENERATED APPLIED" in again.stdout
        assert (_read(after, ROM), _read(after, ID), _read(after, SIDE)) == (_rom("aaaa"), "ID-aaaa\n", "SIDE-aaaa\n")
    assert (after / CTRL).exists()


def test_every_stage_refuses_an_other_head_or_expired_control(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    for change, text in (({"head": "0" * 40}, "stale control file"), ({"expires": time.time() - 1}, "expired")):
        _put(after, **change)
        for args in (FILES, ("--check", RECEIPT, *FILES), ("--receipt", RECEIPT, *FILES)):
            result = _run(after, *args)
            assert result.returncode == 2 and text in result.stderr, (change, args, result.stderr)
        assert _read(after, ROM) == _rom("bbbb")
        _put(after, head=_git(after, "rev-parse", "HEAD"), expires=time.time() + 3600)


def test_implementation_refuses_when_synthesis_was_pinned_and_the_control_is_gone(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert _run(after, "--receipt", RECEIPT, *FILES).returncode == 0
    assert _run(after, "--check", RECEIPT, *FILES).returncode == 0
    assert _run(after, "disarm").returncode == 0
    result = _run(after, "--check", RECEIPT, *FILES)
    assert result.returncode == 2 and "began pinned" in result.stderr


def test_a_non_volatile_difference_refuses_the_pin(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path, words="9999")
    result = _run(after, "--state", STATE, *FILES)
    assert result.returncode == 2 and "outside the volatile lines" in result.stderr
    assert "C_REGBANK_WORDS" in result.stderr
    assert _read(after, ROM) == _rom("bbbb", "9999")


def test_without_a_control_file_every_stage_is_a_no_op(tmp_path: Path) -> None:
    project = _tree(tmp_path / "p", "dddd")
    for args in (("--state", STATE, *FILES), ("--check", RECEIPT, *FILES), ("--receipt", RECEIPT, *FILES)):
        result = _run(project, *args)
        assert result.returncode == 0 and "nothing pinned" in result.stdout
    assert (_read(project, ROM), _read(project, ID), _read(project, SIDE)) == (_rom("dddd"), "ID-dddd\n", "SIDE-dddd\n")
    assert not (project / CTRL).exists() and not (project / RECEIPT).exists()


def test_arm_refuses_non_finite_or_non_positive_hours_and_bad_stores(tmp_path: Path) -> None:
    project = _tree(tmp_path / "p", "ffff")
    for hours in ("nan", "inf", "-inf", "0", "-1", "abc"):
        result = _run(project, "arm", "record", str(tmp_path / "s"), "--hours", hours)
        assert result.returncode == 2, hours
        assert not (project / CTRL).exists()
    assert _run(project, "arm", "apply", str(tmp_path / "missing")).returncode == 2
    (tmp_path / "taken").mkdir()
    assert _run(project, "arm", "record", str(tmp_path / "taken")).returncode == 2


def test_a_control_file_with_a_non_finite_expiry_is_refused(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    (after / CTRL).write_text(json.dumps({**_conf(after), "expires": "Infinity"}), encoding="utf-8")
    result = _run(after, "--state", STATE, *FILES)
    assert result.returncode == 2 and "non-finite" in result.stderr


def test_arm_writes_a_head_bound_expiring_file_and_disarm_removes_it(tmp_path: Path) -> None:
    project = _tree(tmp_path / "p", "abab")
    assert _run(project, "arm", "record", str(tmp_path / "s"), "--hours", "2").returncode == 0
    conf = _conf(project)
    assert conf["head"] == _git(project, "rev-parse", "HEAD") and conf["mode"] == "record"
    assert 1.9 * 3600 < conf["expires"] - time.time() <= 2 * 3600
    assert _run(project, "disarm").returncode == 0
    assert not (project / CTRL).exists()


def test_the_snapshot_is_digest_bound(tmp_path: Path) -> None:
    after, store = _applying(tmp_path)
    (store / "K-rom_info_pkg.vhd").write_text(_rom("evil"), encoding="utf-8")
    result = _run(after, "--state", STATE, *FILES)
    assert result.returncode == 2 and "does not match its digest" in result.stderr
    (store / "K-rom_info_pkg.vhd").write_text(_rom("aaaa"), encoding="utf-8")
    meta = json.loads((store / "K-meta.json").read_text(encoding="utf-8"))
    meta["head"] = "swapped"
    (store / "K-meta.json").write_text(json.dumps(meta), encoding="utf-8")
    replaced = _run(after, "--state", STATE, *FILES)
    assert replaced.returncode == 2 and "store was replaced after arming" in replaced.stderr
    assert _read(after, ROM) == _rom("bbbb")


def test_the_file_list_must_match_the_snapshot(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    result = _run(after, ROM, ID)
    assert result.returncode == 2 and "hook lists" in result.stderr


def test_a_failed_record_publishes_no_store(tmp_path: Path) -> None:
    project = _tree(tmp_path / "p", "9999")
    store = tmp_path / "store"
    assert _run(project, "arm", "record", str(store)).returncode == 0
    (project / ID).unlink()
    result = _run(project, "--state", STATE, *FILES)
    assert result.returncode == 2 and "cannot record missing" in result.stderr
    assert not store.exists() and not list(tmp_path.glob(".store.tmp-*"))


def test_record_again_at_the_same_head_reapplies_the_snapshot(tmp_path: Path) -> None:
    base, store = _recorded(tmp_path)
    before = (store / "K-meta.json").read_text(encoding="utf-8")
    (base / ROM).write_text(_rom("aaaa").replace("aaaa", "regenerated", 1), encoding="utf-8")
    again = _run(base, "--state", STATE, *FILES)
    assert again.returncode == 0 and "re-applying" in again.stdout
    assert (store / "K-meta.json").read_text(encoding="utf-8") == before
    assert _read(base, ROM) == _rom("aaaa")


def test_the_record_leg_writes_a_receipt_and_implementation_checks_it(tmp_path: Path) -> None:
    base, _ = _recorded(tmp_path)
    early = _run(base, "--check", RECEIPT, *FILES)
    assert early.returncode == 2 and "no receipt" in early.stderr
    assert _run(base, "--receipt", RECEIPT, *FILES).returncode == 0
    assert json.loads(_read(base, RECEIPT))["mode"] == "record"
    assert _run(base, "--check", RECEIPT, *FILES).returncode == 0


def test_implementation_refuses_without_a_receipt(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    result = _run(after, "--check", RECEIPT, *FILES)
    assert result.returncode == 2 and "no receipt" in result.stderr


def test_implementation_refuses_a_receipt_from_another_store(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert _run(after, "--receipt", RECEIPT, *FILES).returncode == 0
    other = tmp_path / "base2"
    _tree(other, "cccc")
    store_b = tmp_path / "storeB"
    assert _run(other, "arm", "record", str(store_b)).returncode == 0
    assert _run(other, *FILES).returncode == 0
    _put(after, store=str(store_b), store_digest=hashlib.sha256((store_b / "K-meta.json").read_bytes()).hexdigest())
    result = _run(after, "--check", RECEIPT, *FILES)
    assert result.returncode == 2 and "store" in result.stderr and "rerun synthesis" in result.stderr


def test_implementation_refuses_a_receipt_when_the_same_store_was_rewritten(tmp_path: Path) -> None:
    after, store = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert _run(after, "--receipt", RECEIPT, *FILES).returncode == 0
    meta = json.loads((store / "K-meta.json").read_text(encoding="utf-8"))
    meta["head"] = "rewritten"
    (store / "K-meta.json").write_text(json.dumps(meta), encoding="utf-8")
    _put(after, store_digest=hashlib.sha256((store / "K-meta.json").read_bytes()).hexdigest())
    result = _run(after, "--check", RECEIPT, *FILES)
    assert result.returncode == 2 and "store_digest" in result.stderr


def test_implementation_refuses_when_the_pinned_files_changed_after_synthesis(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert _run(after, "--receipt", RECEIPT, *FILES).returncode == 0
    (after / ID).write_text("ID-changed\n", encoding="utf-8")
    result = _run(after, "--check", RECEIPT, *FILES)
    assert result.returncode == 2 and "changed since" in result.stderr


def test_a_rom_without_volatile_rules_is_refused_not_overwritten(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path, words="9999")
    (after / "tools" / "generated_sources.yml").write_text(yaml.safe_dump({"volatile_lines": {}}), encoding="utf-8")
    result = _run(after, "--state", STATE, *FILES)
    assert result.returncode == 2 and "no volatile_lines rules" in result.stderr
    assert _read(after, ROM) == _rom("bbbb", "9999")


def test_disarming_between_pre_build_and_post_synthesis_fails_the_build(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert (after / STATE).is_file()
    assert _run(after, "disarm").returncode == 0
    for args in (("--receipt", RECEIPT, *FILES), ("--check", RECEIPT, *FILES), ("--state", STATE, *FILES)):
        result = _run(after, *args)
        assert result.returncode == 2 and "began pinned" in result.stderr, args
    assert not (after / RECEIPT).exists()


def _rr_stub(tmp_path: Path, project: Path, state: str = "done", stage: str = "impl", exit_code: int | None = 0,
             job: str | None = None, cwd: Path | None = None) -> Path:
    """A stand-in for ``rr queue status <id> --json`` printing the JSON envelope rr emits."""
    stub = tmp_path / f"rr_stub_{state}_{stage}_{exit_code}_{job}_{cwd is not None}.py"
    stub.write_text("#!/usr/bin/env python3\nimport json, sys\n"
                    f"job = {{'id': {job!r} or ('queued-elsewhere' if sys.argv[3] == '--json' else sys.argv[3]), "
                    f"'state': {state!r}, 'stage': {stage!r}, 'exit_code': {exit_code!r}, "
                    f"'cwd': {str(cwd or project)!r}}}\n"
                    "print(json.dumps({'ok': True, 'data': {'job': job, 'jobs': [job]}}))\n", encoding="utf-8")
    stub.chmod(0o755)
    return stub


def _synthesised(tmp_path: Path) -> Path:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert _run(after, "--receipt", RECEIPT, *FILES).returncode == 0
    return after


def _implementing(tmp_path: Path) -> Path:
    after = _synthesised(tmp_path)
    assert _run(after, "--check", RECEIPT, *FILES, job="impl77").returncode == 0
    return after


def _finish_refused(project: Path, rr: Path, text: str) -> None:
    result = _run(project, "disarm", "--finish", rr=rr)
    assert result.returncode == 2 and text in result.stderr, result.stderr
    assert (project / STATE).is_file()


def test_state_pre_build_done_finish_refused_abandon_clears_and_check_refused(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    _finish_refused(after, _rr_stub(tmp_path, after), "synthesis did not complete")
    assert _run(after, "--check", RECEIPT, *FILES).returncode == 2
    assert _run(after, "disarm", "--abandon").returncode == 0
    assert not (after / STATE).exists() and (after / TOMB).is_file()


def test_state_synthesis_done_finish_is_refused(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    _finish_refused(after, _rr_stub(tmp_path, after), "implementation was not started")
    assert (after / RECEIPT).is_file()


def test_state_implementation_running_or_failed_finish_is_refused(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    for stub in (_rr_stub(tmp_path, after, "running", exit_code=None), _rr_stub(tmp_path, after, "done", exit_code=1),
                 _rr_stub(tmp_path, after, "queued", exit_code=None), _rr_stub(tmp_path, after, stage="synth"),
                 _rr_stub(tmp_path, after, "running", exit_code=0),
                 _rr_stub(tmp_path, after, job="someone-else"), _rr_stub(tmp_path, after, cwd=tmp_path / "base")):
        _finish_refused(after, stub, "terminal success")
    assert (after / RECEIPT).is_file() and not (after / TOMB).exists()


def test_state_implementation_without_a_job_id_is_refused(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    assert _run(after, "--check", RECEIPT, *FILES).returncode == 0
    _finish_refused(after, _rr_stub(tmp_path, after), "no job id")


def test_state_implementation_succeeded_finish_clears_and_leaves_a_tombstone(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    done = _run(after, "disarm", "--finish", rr=_rr_stub(tmp_path, after))
    assert done.returncode == 0, done.stderr
    assert not (after / STATE).exists() and not (after / RECEIPT).exists() and (after / TOMB).is_file()


def test_after_finish_a_standalone_implementation_cannot_read_the_pinned_netlist(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    assert _run(after, "disarm", "--finish", rr=_rr_stub(tmp_path, after)).returncode == 0
    result = _run(after, "--check", RECEIPT, *FILES, job="impl78")
    assert result.returncode == 2 and "no longer armed" in result.stderr
    assert (after / TOMB).is_file()


def test_a_fresh_unpinned_synthesis_lifts_the_tombstone_and_only_then_implementation_runs(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    assert _run(after, "disarm", "--finish", rr=_rr_stub(tmp_path, after)).returncode == 0
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert _run(after, "--check", RECEIPT, *FILES).returncode == 2
    assert _run(after, "--receipt", RECEIPT, *FILES).returncode == 0
    assert not (after / TOMB).exists()
    assert _run(after, "--check", RECEIPT, *FILES).returncode == 0


def test_re_arming_after_finish_starts_a_new_pinned_build_and_synthesis_replaces_the_tombstone(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    assert _run(after, "disarm", "--finish", rr=_rr_stub(tmp_path, after)).returncode == 0
    assert _run(after, *_apply(tmp_path / "store")).returncode == 0
    assert _run(after, "--check", RECEIPT, *FILES).returncode == 2
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert _run(after, "--receipt", RECEIPT, *FILES).returncode == 0
    assert not (after / TOMB).exists()
    assert _run(after, "--check", RECEIPT, *FILES, job="impl79").returncode == 0


def test_orphan_receipt_and_the_empty_state(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    (after / STATE).unlink()
    refused = _run(after, "disarm", "--finish")
    assert refused.returncode == 2 and "orphan receipt" in refused.stderr and (after / RECEIPT).is_file()
    assert _run(after, "disarm", "--abandon").returncode == 0 and not (after / RECEIPT).exists()
    empty = _tree(tmp_path / "empty", "eeee")
    assert _run(empty, "disarm", "--finish").returncode == 0
    assert "nothing to finish" in _run(empty, "disarm", "--finish").stdout


def test_abandon_discards_every_unfinished_state(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    assert _run(after, "disarm", "--abandon").returncode == 0
    assert not (after / STATE).exists() and not (after / RECEIPT).exists()
    assert _run(after, "--check", RECEIPT, *FILES).returncode == 2


def test_a_record_leg_whose_files_drifted_from_the_snapshot_gets_no_passing_receipt(tmp_path: Path) -> None:
    base, _ = _recorded(tmp_path)
    (base / ID).write_text("ID-drifted\n", encoding="utf-8")
    result = _run(base, "--receipt", RECEIPT, *FILES)
    assert result.returncode == 2 and "snapshot" in result.stderr
    assert not (base / RECEIPT).exists()


def test_a_receipt_edited_to_match_drifted_files_still_fails_the_snapshot_check(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert _run(after, "--receipt", RECEIPT, *FILES).returncode == 0
    (after / ID).write_text("ID-drifted\n", encoding="utf-8")
    receipt = json.loads(_read(after, RECEIPT))
    receipt["sha256_now"][ID] = hashlib.sha256((after / ID).read_bytes()).hexdigest()
    (after / RECEIPT).write_text(json.dumps(receipt), encoding="utf-8")
    result = _run(after, "--check", RECEIPT, *FILES)
    assert result.returncode == 2 and "differ from the snapshot" in result.stderr


def test_abandon_during_synthesis_and_a_late_post_synthesis_keeps_the_tombstone(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert _run(after, "disarm", "--abandon").returncode == 0
    late = _run(after, "--receipt", RECEIPT, *FILES)
    assert late.returncode == 0 and (after / TOMB).is_file() and not (after / RECEIPT).exists()
    result = _run(after, "--check", RECEIPT, *FILES, job="impl80")
    assert result.returncode == 2 and "no longer armed" in result.stderr


def test_finish_during_synthesis_is_refused_and_the_running_job_still_completes(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    assert _run(after, "disarm", "--finish", rr=_rr_stub(tmp_path, after)).returncode == 2
    assert (after / CTRL).is_file()
    assert _run(after, "--receipt", RECEIPT, *FILES).returncode == 0
    assert _run(after, "--check", RECEIPT, *FILES, job="impl81").returncode == 0


def test_a_late_post_synthesis_of_an_abandoned_job_cannot_pass_under_a_re_arm(tmp_path: Path) -> None:
    after, store = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    assert _run(after, "disarm", "--abandon").returncode == 0
    done = _rr_stub(tmp_path, after, "done", exit_code=0, job="synthA")
    assert _run(after, *_apply(store), rr=done).returncode == 0
    late = _run(after, "--receipt", RECEIPT, *FILES, job="synthA")
    assert late.returncode == 2 and "preceded this post_synthesis" in late.stderr
    assert not (after / RECEIPT).exists() and (after / TOMB).is_file()
    assert _run(after, "--check", RECEIPT, *FILES, job="impl90").returncode == 2


def test_post_synthesis_must_come_from_the_job_that_ran_pre_build(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    other = _run(after, "--receipt", RECEIPT, *FILES, job="synthB")
    assert other.returncode == 2 and "does not belong" in other.stderr
    assert _run(after, "--receipt", RECEIPT, *FILES, job="synthA").returncode == 0


def test_abandon_never_queries_the_queue(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    missing = tmp_path / "no-such-rr"
    refused = _run(after, "disarm", "--finish", rr=missing)
    assert refused.returncode == 2 and (after / STATE).is_file()
    assert _run(after, "disarm", "--abandon", rr=missing).returncode == 0
    assert not (after / STATE).exists() and not (after / RECEIPT).exists() and (after / TOMB).is_file()
    assert not (after / CTRL).exists()


def test_post_synthesis_under_a_re_armed_pin_is_refused_when_the_marker_is_from_the_earlier_arm(tmp_path: Path) -> None:
    after, store = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    assert _run(after, "disarm").returncode == 0
    done = _rr_stub(tmp_path, after, "done", exit_code=0, job="synthA")
    assert _run(after, *_apply(store), rr=done).returncode == 0
    late = _run(after, "--receipt", RECEIPT, *FILES, job="synthA")
    assert late.returncode == 2 and "preceded this post_synthesis" in late.stderr
    assert not (after / RECEIPT).exists()


def test_a_second_receipt_for_the_same_synthesis_is_refused(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    again = _run(after, "--receipt", RECEIPT, *FILES)
    assert again.returncode == 2 and "preceded this post_synthesis" in again.stderr


def test_abandon_does_not_even_invoke_rr(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    called = tmp_path / "rr_called"
    spy = tmp_path / "rr_spy.sh"
    spy.write_text(f"#!/bin/sh\ntouch {called}\n", encoding="utf-8")
    spy.chmod(0o755)
    assert _run(after, "disarm", "--abandon", rr=spy).returncode == 0
    assert not called.exists()
    again = _implementing(tmp_path / "second")
    assert _run(again, "disarm", "--finish", rr=spy).returncode == 2
    assert called.exists()


def test_implementation_refuses_between_a_new_pre_build_and_its_post_synthesis(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthB").returncode == 0
    result = _run(after, "--check", RECEIPT, *FILES, job="impl91")
    assert result.returncode == 2 and "newer synthesis attempt" in result.stderr
    assert _run(after, "--receipt", RECEIPT, *FILES, job="synthB").returncode == 0
    assert _run(after, "--check", RECEIPT, *FILES, job="impl91").returncode == 0


def test_a_receipt_of_another_arm_or_synthesis_job_is_refused_at_implementation(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    receipt = json.loads(_read(after, RECEIPT))
    for key, value in (("arm_id", "other"), ("job", "otherjob")):
        (after / RECEIPT).write_text(json.dumps({**receipt, key: value}), encoding="utf-8")
        result = _run(after, "--check", RECEIPT, *FILES)
        assert result.returncode == 2 and "another arm or synthesis job" in result.stderr, key


def test_an_unpinned_build_is_lifted_only_by_its_own_job(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    assert _run(after, "disarm", "--finish", rr=_rr_stub(tmp_path, after)).returncode == 0
    assert _run(after, "--state", STATE, *FILES, job="unpinnedB").returncode == 0
    assert _run(after, "--receipt", RECEIPT, *FILES, job="lateA").returncode == 0
    assert (after / TOMB).is_file()
    assert _run(after, "--check", RECEIPT, *FILES).returncode == 2
    assert _run(after, "--receipt", RECEIPT, *FILES, job="unpinnedB").returncode == 0
    assert not (after / TOMB).exists()


def test_abandon_and_post_synthesis_are_mutually_exclusive(tmp_path: Path) -> None:
    import fcntl
    import time as clock
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    lock = after / ".routertl_cache" / "pin_generated.lock"
    with lock.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        proc = subprocess.Popen([sys.executable, str(after / "tools" / "build_pin" / "pin_generated.py"), "disarm",
                                 "--abandon"], cwd=after, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        clock.sleep(1.5)
        assert proc.poll() is None, "abandon ran while the lifecycle lock was held"
        fcntl.flock(handle, fcntl.LOCK_UN)
    proc.communicate(timeout=30)
    assert proc.returncode == 0 and (after / TOMB).is_file()


def test_a_second_job_is_refused_while_the_first_is_live_and_runs_once_it_is_terminal(tmp_path: Path) -> None:
    after, store = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    before = _read(after, STATE)
    for live in ("running", "queued"):
        stub = _rr_stub(tmp_path, after, live, exit_code=None, job="synthA")
        second = _run(after, "--state", STATE, *FILES, job="synthB", rr=stub)
        assert second.returncode == 3 and "overlap" in second.stderr and "synthA" in second.stderr, live
        assert _read(after, STATE) == before
        armed = _run(after, *_apply(store), rr=stub)
        assert armed.returncode == 3 and "overlap" in armed.stderr
    unpinned = _run(after, "disarm")
    assert unpinned.returncode == 0
    refused = _run(after, "--state", STATE, *FILES, job="synthC",
                   rr=_rr_stub(tmp_path, after, "running", exit_code=None, job="synthA"))
    assert refused.returncode == 3
    assert _run(after, "--state", STATE, *FILES, job="synthB", rr=_rr_stub(tmp_path, after, "done")).returncode == 2


def test_the_same_job_and_a_terminal_other_job_are_not_overlaps(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    live = _rr_stub(tmp_path, after, "running", exit_code=None, job="synthA")
    assert _run(after, "--state", STATE, *FILES, job="synthA", rr=live).returncode == 0
    assert _run(after, "--state", STATE, *FILES, job="synthA", rr=live).returncode == 0
    for terminal in ("done", "failed", "cancelled"):
        stub = _rr_stub(tmp_path, after, terminal)
        assert _run(after, "--state", STATE, *FILES, job="synthB", rr=stub).returncode == 0, terminal


def test_an_unpinned_pre_build_also_refuses_while_another_job_is_live(tmp_path: Path) -> None:
    project = _tree(tmp_path / "p", "dddd")
    assert _run(project, "--state", STATE, *FILES, job="unpinnedA").returncode == 0
    second = _run(project, "--state", STATE, *FILES, job="unpinnedB",
                  rr=_rr_stub(tmp_path, project, "running", exit_code=None, job="unpinnedA"))
    assert second.returncode == 3 and "unpinnedA" in second.stderr


def test_arm_and_pre_build_see_a_live_job_on_the_tree_even_without_any_pin_marker(tmp_path: Path) -> None:
    after, store = _applying(tmp_path)
    live = _rr_stub(tmp_path, after, "running", exit_code=None)
    armed = _run(after, *_apply(store), rr=live)
    assert armed.returncode == 3 and "queued-elsewhere" in armed.stderr
    elsewhere = _rr_stub(tmp_path, after, "running", exit_code=None, cwd=tmp_path / "other-tree")
    assert _run(after, *_apply(store), rr=elsewhere).returncode == 0
    assert _run(after, "--state", STATE, *FILES, job="synthB", rr=live).returncode == 3
    own = _rr_stub(tmp_path, after, "running", exit_code=None, job="synthB")
    assert _run(after, "--state", STATE, *FILES, job="synthB", rr=own).returncode == 0


def test_an_unpinned_synthesis_blocks_arm(tmp_path: Path) -> None:
    project = _tree(tmp_path / "p", "ffff")
    store = tmp_path / "store"
    assert _run(project, "--state", STATE, *FILES, job="unpinnedA").returncode == 0
    live = _rr_stub(tmp_path, project, "running", exit_code=None, job="unpinnedA")
    refused = _run(project, "arm", "record", str(store), rr=live)
    assert refused.returncode == 3 and "unpinnedA" in refused.stderr and not (project / CTRL).exists()


def test_the_implementation_check_waits_for_the_lifecycle_lock_and_never_runs_after_a_removed_control(tmp_path: Path) -> None:
    import fcntl
    import time as clock
    after = _synthesised(tmp_path)
    lock = after / ".routertl_cache" / "pin_generated.lock"
    with lock.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        proc = subprocess.Popen([sys.executable, str(after / "tools" / "build_pin" / "pin_generated.py"), *_target_args(),
                                 "--check", RECEIPT, *FILES], cwd=after, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        clock.sleep(1.5)
        assert proc.poll() is None, "the implementation check ran while the lifecycle lock was held"
        (after / CTRL).unlink()
        fcntl.flock(handle, fcntl.LOCK_UN)
    _, err = proc.communicate(timeout=30)
    assert proc.returncode == 2 and "was removed" in err
    assert json.loads(_read(after, STATE))["phase"] == "synthesized"


def _broken_rr(tmp_path: Path, name: str, body: str) -> Path:
    stub = tmp_path / name
    stub.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    stub.chmod(0o755)
    return stub


def test_an_unreadable_queue_refuses_arm_and_pre_build_but_an_empty_queue_does_not(tmp_path: Path) -> None:
    after, store = _applying(tmp_path)
    broken = (_broken_rr(tmp_path, "rr_exit", "exit 7"),
              _broken_rr(tmp_path, "rr_error", "echo '{\"ok\": false, \"error\": \"boom\"}'"),
              _broken_rr(tmp_path, "rr_garbage", "echo not-json"),
              _broken_rr(tmp_path, "rr_exit_with_empty_list", "echo '{\"ok\": true, \"data\": {\"jobs\": []}}'; exit 5"),
              _broken_rr(tmp_path, "rr_ok_false_with_jobs", "echo '{\"ok\": false, \"data\": {\"jobs\": []}}'"),
              tmp_path / "no-such-rr")
    for rr in broken:
        for args in (_apply(store), ("--state", STATE, *FILES)):
            result = _run(after, *args, rr=rr)
            assert result.returncode == 3 and "could not be read" in result.stderr, (rr.name, args)
    assert _run(after, "--state", STATE, *FILES).returncode == 0


def test_finish_with_no_pin_state_refuses_while_a_job_is_live_on_the_tree(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    live = _rr_stub(tmp_path, after, "queued", exit_code=None, job="queuedA")
    refused = _run(after, "disarm", "--finish", rr=live)
    assert refused.returncode == 3 and "queuedA" in refused.stderr and (after / CTRL).is_file()
    assert _run(after, "disarm", "--finish").returncode == 0 and not (after / CTRL).exists()


def test_post_synthesis_refuses_when_the_control_was_removed_after_pre_build(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    _import_copies(after)
    _write_netlist(after, NETLIST_TEXT)  # valid synthesis inputs: only the removed control can refuse
    assert _run(after, "disarm").returncode == 0
    late = _run(after, "--receipt", RECEIPT, *FILES, job="synthA")
    assert late.returncode == 2 and "no longer armed" in late.stderr and not (after / RECEIPT).exists()
    assert json.loads(_read(after, STATE))["phase"] == "pre_build"


def test_post_synthesis_waits_for_the_lock_and_refuses_when_the_control_was_removed_meanwhile(tmp_path: Path) -> None:
    import fcntl
    import time as clock
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    _import_copies(after)
    _write_netlist(after, NETLIST_TEXT)  # valid inputs: the test is about lock order, not validation order
    lock = after / ".routertl_cache" / "pin_generated.lock"
    with lock.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        proc = subprocess.Popen([sys.executable, str(after / "tools" / "build_pin" / "pin_generated.py"), *_target_args(),
                                 "--receipt", RECEIPT, *FILES], cwd=after, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True,
                                env={**_clean_env(), "RR_BIN": str(_IDLE), "RR_JOB_ID": "synthA", "RR_NO_BUILD_CACHE": "1"})
        clock.sleep(1.5)
        assert proc.poll() is None, "post_synthesis ran while the lifecycle lock was held"
        (after / CTRL).unlink()
        fcntl.flock(handle, fcntl.LOCK_UN)
    _, err = proc.communicate(timeout=30)
    assert proc.returncode == 2 and "was removed before post_synthesis" in err
    assert not (after / RECEIPT).exists() and json.loads(_read(after, STATE))["phase"] == "pre_build"


def test_a_build_with_the_cache_on_gets_no_pin_no_receipt_and_lifts_no_tombstone(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    cache_on = _run(after, "--state", STATE, *FILES, job="synthA", cache_off=False)
    assert cache_on.returncode == 2 and "RR_NO_BUILD_CACHE=1" in cache_on.stderr and not (after / STATE).exists()
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    late = _run(after, "--receipt", RECEIPT, *FILES, job="synthA", cache_off=False)
    assert late.returncode == 2 and "RR_NO_BUILD_CACHE=1" in late.stderr and not (after / RECEIPT).exists()
    assert _run(after, "--receipt", RECEIPT, *FILES, job="synthA").returncode == 0


def test_a_malformed_queue_reply_refuses_while_a_real_empty_list_and_a_foreign_row_do_not(tmp_path: Path) -> None:
    after, store = _applying(tmp_path)

    def reply(name: str, body: str) -> Path:
        return _broken_rr(tmp_path, name, f"echo '{body}'")

    for name, body in (("jobs_dict", '{"ok": true, "data": {"jobs": {}}}'),
                       ("row_no_cwd", '{"ok": true, "data": {"jobs": [{"id": "x", "state": "running"}]}}'),
                       ("row_no_state", '{"ok": true, "data": {"jobs": [{"id": "x", "cwd": "/"}]}}'),
                       ("row_not_dict", '{"ok": true, "data": {"jobs": ["x"]}}'),
                       ("no_data", '{"ok": true}')):
        refused = _run(after, *_apply(store), rr=reply(name, body))
        assert refused.returncode == 3, (name, refused.stderr)
    ok = reply("terminal_row_no_cwd", '{"ok": true, "data": {"jobs": [{"id": "x", "state": "done"}]}}')
    assert _run(after, *_apply(store), rr=ok).returncode == 0


def test_a_second_implementation_is_refused_while_the_first_is_live_and_leaves_its_marker(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    first = json.loads(_read(after, STATE))
    live = _rr_stub(tmp_path, after, "running", exit_code=None, job="impl77")
    second = _run(after, "--check", RECEIPT, *FILES, job="impl88", rr=live)
    assert second.returncode == 3 and "impl77" in second.stderr
    assert json.loads(_read(after, STATE)) == first
    gone = _rr_stub(tmp_path, after, "failed", exit_code=1, job="impl77")
    assert _run(after, "--check", RECEIPT, *FILES, job="impl88", rr=gone).returncode == 0
    assert json.loads(_read(after, STATE))["impl_job"] == "impl88"


def test_an_unpinned_synthesis_with_the_cache_on_does_not_lift_the_tombstone(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    assert _run(after, "disarm", "--abandon").returncode == 0 and (after / TOMB).is_file()
    assert _run(after, "--state", STATE, *FILES, job="plainA").returncode == 0
    served = _run(after, "--receipt", RECEIPT, *FILES, job="plainA", cache_off=False)
    assert served.returncode == 2 and (after / TOMB).is_file()
    assert _run(after, "--check", RECEIPT, *FILES, job="impl9").returncode == 2
    assert _run(after, "--receipt", RECEIPT, *FILES, job="plainA").returncode == 0 and not (after / TOMB).exists()


def test_post_synthesis_records_the_control_that_is_current_under_the_lock(tmp_path: Path) -> None:
    import fcntl
    import shutil as sh
    import time as clock
    after, store = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    _import_copies(after)
    _write_netlist(after, NETLIST_TEXT)
    moved = tmp_path / "store_copy"
    sh.copytree(store, moved)
    lock = after / ".routertl_cache" / "pin_generated.lock"
    with lock.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        proc = subprocess.Popen([sys.executable, str(after / "tools" / "build_pin" / "pin_generated.py"), *_target_args(), "--receipt",
                                 RECEIPT, *FILES], cwd=after, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env={**_clean_env(), "RR_BIN": str(_IDLE), "RR_JOB_ID": "synthA", "RR_NO_BUILD_CACHE": "1"})
        clock.sleep(1.5)
        control = json.loads(_read(after, CTRL))
        control["store"] = str(moved)
        (after / CTRL).write_text(json.dumps(control), encoding="utf-8")
        fcntl.flock(handle, fcntl.LOCK_UN)
    _, err = proc.communicate(timeout=30)
    assert proc.returncode == 0, err
    assert json.loads(_read(after, RECEIPT))["store"] == str(moved)


def _load_hook_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pin_generated_under_test", HOOK_SRC)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_commit_count_and_dirty_bytes_of_the_system_version_are_volatile_but_major_minor_are_not() -> None:
    hook = _load_hook_module()
    pattern = [re.compile(r"^\s*constant C_SYSTEM_VERSION\s*:.*$")]

    def line(value: str) -> str:
        return f'  constant C_SYSTEM_VERSION  : std_logic_vector(C_ROM_DATA_WIDTH-1 downto 0) := x"{value}";'

    for base, after in (("0001dc00", "0001df00"), ("00016e00", "00016e01"), ("0001dc00", "0001df01")):  # measured pairs
        assert hook._merge_volatile("rom", line(base), line(after), pattern) == line(base), (base, after)
    for current in ("0002dc00", "0101dc00"):
        with pytest.raises(hook.Refuse, match="not the same single constant"):
            hook._merge_volatile("rom", line("0001dc00"), line(current), pattern)



def test_a_stale_or_missing_or_duplicated_imported_copy_refuses_the_receipt_and_the_check(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    _import_copies(after)
    copy = after / HDL / "rom_info_pkg.vhd"
    good = copy.read_text(encoding="utf-8")
    copy.write_text(good + "-- stale\n", encoding="utf-8")  # a warm project kept an older import
    stale = _run(after, "--receipt", RECEIPT, *FILES, job="synthA", imported=False)
    assert stale.returncode == 2 and "warm project" in stale.stderr and not (after / RECEIPT).exists()
    copy.unlink()  # control: an absent copy is refused too
    missing = _run(after, "--receipt", RECEIPT, *FILES, job="synthA", imported=False)
    assert missing.returncode == 2 and "no imported copy" in missing.stderr
    copy.write_text(good, encoding="utf-8")
    (after / HDL / "extra").mkdir()
    (after / HDL / "extra" / "rom_info_pkg.vhd").write_text(good, encoding="utf-8")
    twice = _run(after, "--receipt", RECEIPT, *FILES, job="synthA", imported=False)
    assert twice.returncode == 2 and "expected exactly" in twice.stderr
    shutil.rmtree(after / HDL / "extra")
    assert _run(after, "--receipt", RECEIPT, *FILES, job="synthA", imported=False).returncode == 0  # positive control
    copy.write_text(good + "-- swapped after synthesis\n", encoding="utf-8")
    late = _run(after, "--check", RECEIPT, *FILES, job="impl1", imported=False)
    assert late.returncode == 2 and "warm project" in late.stderr


def test_an_unpinned_synthesis_over_pinned_imported_copies_does_not_lift_the_tombstone(tmp_path: Path) -> None:
    after = _implementing(tmp_path)
    assert _run(after, "disarm", "--abandon").returncode == 0
    assert _run(after, "--state", STATE, *FILES, job="plainA").returncode == 0
    (after / ROM).write_text((after / ROM).read_text(encoding="utf-8") + "-- regenerated unpinned\n", encoding="utf-8")
    warm = _run(after, "--receipt", RECEIPT, *FILES, job="plainA", imported=False)  # copies still hold the pinned file
    assert warm.returncode == 2 and (after / TOMB).is_file()
    assert _run(after, "--receipt", RECEIPT, *FILES, job="plainA").returncode == 0 and not (after / TOMB).exists()


def test_arm_apply_refuses_a_store_that_is_not_the_one_the_base_receipt_names(tmp_path: Path) -> None:
    base, store = _recorded(tmp_path)
    after = _tree(tmp_path / "after", "bbbb")
    named = _apply(store)[-1]
    missing = _run(after, "arm", "apply", str(store))  # no expected digest: refused
    assert missing.returncode == 2 and "needs --expect-digest" in missing.stderr
    wrong = _run(after, "arm", "apply", str(store), "--expect-digest", "0" * 64)
    assert wrong.returncode == 2 and "different snapshot" in wrong.stderr and not (after / CTRL).exists()
    other = tmp_path / "other_base"
    shutil.copytree(store, other)  # a different valid snapshot with its own consistent metadata
    meta = json.loads((other / "K-meta.json").read_text(encoding="utf-8"))
    meta["head"] = "f" * 40
    (other / "K-meta.json").write_text(json.dumps(meta), encoding="utf-8")
    swapped = _run(after, "arm", "apply", str(other), "--expect-digest", named)
    assert swapped.returncode == 2 and "different snapshot" in swapped.stderr
    assert _run(after, "arm", "apply", str(store), "--expect-digest", named).returncode == 0  # control


def test_a_clean_unarmed_build_needs_no_cache_off_and_no_imported_copies(tmp_path: Path) -> None:
    project = _tree(tmp_path / "p", "ffff")
    assert _run(project, "--state", STATE, *FILES, job="plainA", cache_off=False).returncode == 0
    done = _run(project, "--receipt", RECEIPT, *FILES, job="plainA", cache_off=False, imported=False)
    assert done.returncode == 0, done.stderr


def test_a_warm_libero_project_refuses_the_pinned_pre_build(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    _import_copies(after)  # an earlier build left its project behind
    warm = _run(after, "--state", STATE, *FILES, job="synthA", cold=False)
    assert warm.returncode == 2 and "warm Libero project" in warm.stderr and not (after / STATE).exists()
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0  # control: cold start


def test_a_declaration_change_around_the_git_hash_or_build_date_literal_is_refused() -> None:
    hook = _load_hook_module()
    patterns = [re.compile(r"^\s*constant C_GIT_HASH\s*:.*$"), re.compile(r"^\s*constant C_BUILD_DATE\s*:.*$")]
    for name, value_a, value_b in (("C_GIT_HASH", "71d1c24c", "7ef8642b"), ("C_BUILD_DATE", "6b12840e", "6b128500")):
        def line(value: str, kind: str = "std_logic_vector(C_ROM_DATA_WIDTH-1 downto 0)", name=name) -> str:
            return f'  constant {name}  : {kind} := x"{value}";'

        assert hook._merge_volatile("rom", line(value_a), line(value_b), patterns) == line(value_a)  # control
        with pytest.raises(hook.Refuse, match="not the same single constant"):
            hook._merge_volatile("rom", line(value_a), line(value_b, "unsigned(31 downto 0)"), patterns)


def test_a_second_constant_on_the_same_line_is_refused_and_the_file_is_left_alone() -> None:
    hook = _load_hook_module()
    patterns = [re.compile(r"^\s*constant (C_GIT_HASH|C_BUILD_DATE|C_SYSTEM_VERSION)\s*:.*$")]
    base = '  constant C_GIT_HASH : x := x"71d1c24c"; constant C_OTHER : x := x"00000001";'
    other = '  constant C_GIT_HASH : x := x"7ef8642b"; constant C_OTHER : x := x"00000002";'
    with pytest.raises(hook.Refuse, match="not the same single constant"):
        hook._merge_volatile("rom", base, other, patterns)
    same_first = '  constant C_GIT_HASH : x := x"71d1c24c"; constant C_OTHER : x := x"00000002";'
    with pytest.raises(hook.Refuse, match="not the same single constant"):
        hook._merge_volatile("rom", '  constant C_GIT_HASH : x := x"71d1c24c"; constant C_OTHER : x := x"00000001";',
                             same_first, patterns)
    with pytest.raises(hook.Refuse, match="not the same single constant"):
        hook._merge_volatile("rom", '  constant C_GIT_HASH : x := x"71d1c24c"; -- a',
                             '  constant C_GIT_HASH : x := x"71d1c24c"; -- b', patterns)
    single = '  constant C_GIT_HASH : x := x"7ef8642b"; -- note'
    ok = hook._merge_volatile("rom", '  constant C_GIT_HASH : x := x"71d1c24c"; -- note', single, patterns)
    assert ok == '  constant C_GIT_HASH : x := x"71d1c24c"; -- note'


def test_abandon_clears_an_armed_control_with_no_state_even_when_the_queue_is_unreadable(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    broken = tmp_path / "no-such-rr"
    assert _run(after, "disarm", "--finish", rr=broken).returncode == 3 and (after / CTRL).is_file()
    assert _run(after, "disarm", "--abandon", rr=broken).returncode == 0 and not (after / CTRL).exists()


def test_a_decoy_git_dir_in_the_environment_is_never_written_by_the_fixture(tmp_path: Path, monkeypatch) -> None:
    decoy = tmp_path / "decoy.git"
    subprocess.run(["git", "init", "-q", "--bare", str(decoy)], check=True, env=_clean_env())
    before = sorted(str(p.relative_to(decoy)) for p in decoy.rglob("*")), (decoy / "config").read_bytes()
    for name, value in (("GIT_DIR", str(decoy)), ("GIT_WORK_TREE", str(tmp_path)), ("GIT_INDEX_FILE", str(tmp_path / "i")),
                        ("GIT_COMMON_DIR", str(decoy)), ("GIT_OBJECT_DIRECTORY", str(decoy / "objects"))):
        monkeypatch.setenv(name, value)
    project = _tree(tmp_path / "fixture", "cccc")
    assert (project / ".git").is_dir() and _git(project, "rev-parse", "--show-toplevel") == str(project)
    after = sorted(str(p.relative_to(decoy)) for p in decoy.rglob("*")), (decoy / "config").read_bytes()
    assert after == before, "the fixture wrote into the repository named by GIT_DIR"
    assert not (tmp_path / "i").exists(), "the fixture used the index named by GIT_INDEX_FILE"
    hooked = subprocess.run([sys.executable, str(project / "tools" / "build_pin" / "pin_generated.py"), "arm", "record",
                             str(tmp_path / "store_decoy")], cwd=project, text=True, errors="replace",
                            capture_output=True, check=False, env={**_clean_env(), "GIT_DIR": str(decoy),
                                                                   "RR_BIN": str(_IDLE)})  # the hook's own git call
    assert hooked.returncode == 0, hooked.stderr
    assert json.loads(_read(project, CTRL))["head"] == _git(project, "rev-parse", "HEAD")


# DS-P3.451 item 1: the receipt hashes the synthesized netlist at the path RouteRTL stamps, and implementation refuses a swap.
def test_a_netlist_replaced_between_synthesis_and_implementation_is_refused(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    real = after / NETLIST
    stamp = real.stat().st_mtime_ns
    swapped = NETLIST_TEXT.replace("synthesized", "swapped....")  # same length, different bytes
    assert len(swapped) == len(NETLIST_TEXT) and swapped != NETLIST_TEXT
    real.write_text(swapped, encoding="utf-8")
    os.utime(real, ns=(stamp, stamp))  # metadata is identical: only the content hash can tell
    result = _run(after, "--check", RECEIPT, *FILES, job="impl77")
    assert result.returncode == 2, result.stderr
    assert "replaced between synthesis and implementation" in result.stderr
    receipt = json.loads(_read(after, RECEIPT))
    assert receipt.get("netlist") == "project/synthesis/deepskopion_pfsoc_top.vm"
    assert hashlib.sha256(NETLIST_TEXT.encode()).hexdigest() in result.stderr  # names both hashes
    assert hashlib.sha256(swapped.encode()).hexdigest() in result.stderr


def test_a_pre_existing_netlist_survives_the_fixture_untouched(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    _write_netlist(after, "REAL NETLIST\n")
    assert _run(after, "--receipt", RECEIPT, *FILES).returncode == 0
    assert _read(after, NETLIST) == "REAL NETLIST\n"  # the stub is written only when absent
    assert json.loads(_read(after, RECEIPT)).get("netlist_sha256") == hashlib.sha256(b"REAL NETLIST\n").hexdigest()


def test_an_unarmed_build_neither_needs_nor_gets_a_netlist(tmp_path: Path) -> None:
    project = _tree(tmp_path / "p", "ffff")
    _write_target(project, "deepskopion_pfsoc_top")  # the variant target exists, as it does for the real unarmed build
    assert _run(project, "--state", STATE, *FILES, job="plainA", cache_off=False).returncode == 0
    done = _run(project, "--receipt", RECEIPT, *FILES, job="plainA", cache_off=False, imported=False)
    assert done.returncode == 0, done.stderr
    assert not (project / NETLIST).exists()


def test_a_netlist_present_without_its_report_is_refused_not_guessed(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    _write_netlist(after, NETLIST_TEXT)
    (after / NETLIST).with_name("deepskopion_pfsoc_top.vm.provenance.json").unlink()  # only the report is gone
    assert (after / NETLIST).is_file()  # the file a guesser would hash is right there
    result = _run(after, "--receipt", RECEIPT, *FILES, netlist=False)
    assert result.returncode == 2 and "expected exactly one RouteRTL netlist report" in result.stderr
    assert not (after / RECEIPT).exists()


def test_the_untouched_netlist_passes_implementation_entry(tmp_path: Path) -> None:
    _implementing(tmp_path)  # the control for the swap test: same flow, no swap, accepted


def test_a_missing_or_ambiguous_netlist_report_is_refused_never_hashed_vacuously(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    missing = _run(after, "--receipt", RECEIPT, *FILES, netlist=False)
    assert missing.returncode == 2 and "expected exactly one RouteRTL netlist report" in missing.stderr
    assert not (after / RECEIPT).exists()
    _write_netlist(after, NETLIST_TEXT)
    # RouteRTL stamps every .vm of one synthesis with the same target and top: a second report differs in its artifact only
    _write_netlist(after, "a second synthesized netlist\n", name="second_top.vm", top="deepskopion_pfsoc_top")
    ambiguous = _run(after, "--receipt", RECEIPT, *FILES, netlist=False)
    assert ambiguous.returncode == 2 and "expected exactly one RouteRTL netlist report" in ambiguous.stderr
    assert not (after / RECEIPT).exists()


def test_the_netlist_is_the_one_routertl_reports_never_an_unrelated_vm_beside_it(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    _write_netlist(after, NETLIST_TEXT)
    (after / NETLIST).with_name("unrelated.vm").write_text("an old netlist\n", encoding="utf-8")
    assert _run(after, "--receipt", RECEIPT, *FILES, netlist=False).returncode == 0
    receipt = json.loads(_read(after, RECEIPT))  # control: the reported file is hashed, the unrelated one ignored
    assert receipt.get("netlist") == "project/synthesis/deepskopion_pfsoc_top.vm"
    assert receipt.get("netlist_sha256") == hashlib.sha256(NETLIST_TEXT.encode()).hexdigest()
    (after / NETLIST).unlink()  # the reported artifact is gone, an unrelated .vm remains
    result = _run(after, "--check", RECEIPT, *FILES, job="impl77")
    assert result.returncode == 2 and "is absent" in result.stderr
    assert (after / NETLIST).with_name("unrelated.vm").is_file()


def test_a_report_naming_another_artifact_or_stage_is_refused(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    sidecar = (after / NETLIST).with_name("deepskopion_pfsoc_top.vm.provenance.json")
    valid = json.loads(sidecar.read_text(encoding="utf-8"))
    assert valid["top_module"] == "deepskopion_pfsoc_top"
    for change, text in (({"target_yml": "missing_target.yml"}, "target 'missing_target.yml'"),
                         ({"target_yml": "../outside.yml"}, "target '../outside.yml'"),
                         ({"artifact_name": "other.vm"}, "RouteRTL reports artifact 'other.vm'"),
                         ({"top_module": "other_top"}, "top 'other_top'"),
                         ({"stage": "implementation"}, "stage 'implementation'")):
        sidecar.write_text(json.dumps({**valid, **change}), encoding="utf-8")  # one field differs from the valid report
        result = _run(after, "--check", RECEIPT, *FILES, job="impl77")
        assert result.returncode == 2 and text in result.stderr, (change, result.stderr)
    sidecar.write_text(json.dumps(["not", "a", "dict"]), encoding="utf-8")
    result = _run(after, "--check", RECEIPT, *FILES, job="impl77")
    assert result.returncode == 2 and "is not a JSON object" in result.stderr and "Traceback" not in result.stderr
    sidecar.write_text(json.dumps(valid), encoding="utf-8")
    assert _run(after, "--check", RECEIPT, *FILES, job="impl77").returncode == 0  # control: the valid report is accepted


def test_a_netlist_deleted_after_synthesis_is_refused_at_implementation(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    (after / NETLIST).unlink()
    result = _run(after, "--check", RECEIPT, *FILES, job="impl77")
    assert result.returncode == 2 and "is absent" in result.stderr


def test_a_receipt_without_a_netlist_hash_is_refused(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    good = json.loads(_read(after, RECEIPT))
    broken = {k: v for k, v in good.items() if k != "netlist_sha256"}  # the path and the netlist stay valid
    (after / RECEIPT).write_text(json.dumps(broken), encoding="utf-8")
    result = _run(after, "--check", RECEIPT, *FILES, job="impl77")
    assert result.returncode == 2 and "replaced between synthesis and implementation" in result.stderr
    (after / RECEIPT).write_text(json.dumps(good), encoding="utf-8")
    assert _run(after, "--check", RECEIPT, *FILES, job="impl77").returncode == 0  # control: the intact receipt is accepted
    (after / NETLIST).with_name("other.vm").write_bytes((after / NETLIST).read_bytes())  # identical bytes, no report
    wrong = {**good, "netlist": "project/synthesis/other.vm"}  # a non-empty wrong path, the hash still right
    (after / RECEIPT).write_text(json.dumps(wrong), encoding="utf-8")
    result = _run(after, "--check", RECEIPT, *FILES, job="impl77")
    assert result.returncode == 2 and "recorded project/synthesis/other.vm" in result.stderr


def test_the_receipt_follows_the_targets_top_module_not_the_usual_name(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    _write_target(after, "renamed_top")  # the target now synthesizes another top; RouteRTL opens <top>.vm
    _write_netlist(after, "the reported netlist\n", name="renamed_top.vm")
    (after / NETLIST).with_name("deepskopion_pfsoc_top.vm").write_text("a decoy at the usual path\n", encoding="utf-8")
    (after / NETLIST).with_name("deepskopion.vm").write_text("a decoy at the project-name path\n", encoding="utf-8")
    assert _run(after, "--receipt", RECEIPT, *FILES, netlist=False).returncode == 0
    receipt = json.loads(_read(after, RECEIPT))
    assert receipt.get("netlist") == "project/synthesis/renamed_top.vm"
    assert receipt.get("netlist_sha256") == hashlib.sha256(b"the reported netlist\n").hexdigest()
    assert _run(after, "--check", RECEIPT, *FILES, job="impl77", netlist=False).returncode == 0  # untouched: accepted
    real = (after / NETLIST).with_name("renamed_top.vm")
    stamp = real.stat().st_mtime_ns
    real.write_text("the swapped  netlist\n", encoding="utf-8")  # same length, other bytes
    assert len("the swapped  netlist\n") == len("the reported netlist\n")
    os.utime(real, ns=(stamp, stamp))
    result = _run(after, "--check", RECEIPT, *FILES, job="impl77", netlist=False)
    assert result.returncode == 2 and "replaced between synthesis and implementation" in result.stderr


def test_a_lone_report_for_a_decoy_netlist_is_refused_for_the_targets_top(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    _write_target(after, "deepskopion_pfsoc_top")
    # the only report names a netlist the target does not use, though it claims the target's top module
    _write_netlist(after, "a decoy\n", name="decoy_top.vm", top="deepskopion_pfsoc_top")
    (after / NETLIST).with_name("deepskopion_pfsoc_top.vm").write_text("the real top, unreported\n", encoding="utf-8")
    result = _run(after, "--receipt", RECEIPT, *FILES, netlist=False)
    assert result.returncode == 2 and "needs deepskopion_pfsoc_top.vm" in result.stderr
    assert not (after / RECEIPT).exists()


def test_a_report_whose_netlist_file_is_missing_gives_no_receipt(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    _write_netlist(after, NETLIST_TEXT)
    (after / NETLIST).unlink()  # the report stays, the file is gone
    result = _run(after, "--receipt", RECEIPT, *FILES, netlist=False)
    assert result.returncode == 2 and "is absent" in result.stderr
    assert not (after / RECEIPT).exists()


def test_the_hooks_own_target_argument_selects_the_top_not_the_report(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)  # control: the report and the hook's target agree, accepted
    other = after / "other_target.yml"
    other.write_text(yaml.safe_dump({"project": {"top_module": "other_top"}}), encoding="utf-8")
    sidecar_dir = (after / NETLIST).parent  # a lone, internally consistent report for ANOTHER in-tree target and top
    (sidecar_dir / "deepskopion_pfsoc_top.vm.provenance.json").unlink()
    (sidecar_dir / "other_top.vm").write_text(NETLIST_TEXT, encoding="utf-8")
    (sidecar_dir / "other_top.vm.provenance.json").write_text(json.dumps(
        {"artifact_name": "other_top.vm", "stage": "synthesis", "top_module": "other_top",
         "target_yml": "other_target.yml"}), encoding="utf-8")
    result = _run(after, "--check", RECEIPT, *FILES, job="impl77")  # the hook serves fixture_target.yml
    assert result.returncode == 2 and "target 'other_target.yml'" in result.stderr, result.stderr


def test_a_hook_with_no_or_a_bad_target_argument_is_refused_while_armed(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    for target, text in ((None, "not told which target it serves"), ("../outside.yml", "is outside the tree"),
                         ("absent_target.yml", "cannot read project.top_module")):
        result = _run(after, "--check", RECEIPT, *FILES, job="impl77", target=target)
        assert result.returncode == 2 and text in result.stderr, (target, result.stderr)
    assert _run(after, "--check", RECEIPT, *FILES, job="impl77").returncode == 0  # control: the declared target


def test_a_report_for_another_in_tree_target_with_the_same_top_is_refused_at_both_stages(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES).returncode == 0
    (after / "shared_top_target.yml").write_text(yaml.safe_dump({"project": {"top_module": "deepskopion_pfsoc_top"}}),
                                                 encoding="utf-8")  # the product and the pin target share a top
    _write_netlist(after, NETLIST_TEXT)
    sidecar = (after / NETLIST).with_name("deepskopion_pfsoc_top.vm.provenance.json")
    valid = json.loads(sidecar.read_text(encoding="utf-8"))
    sidecar.write_text(json.dumps({**valid, "target_yml": "shared_top_target.yml"}), encoding="utf-8")  # only this differs
    receipt = _run(after, "--receipt", RECEIPT, *FILES, netlist=False)
    assert receipt.returncode == 2 and "target 'shared_top_target.yml'" in receipt.stderr
    assert not (after / RECEIPT).exists()
    sidecar.write_text(json.dumps(valid), encoding="utf-8")
    assert _run(after, "--receipt", RECEIPT, *FILES, netlist=False).returncode == 0  # control: the declared target
    sidecar.write_text(json.dumps({**valid, "target_yml": "shared_top_target.yml"}), encoding="utf-8")
    check = _run(after, "--check", RECEIPT, *FILES, job="impl77")
    assert check.returncode == 2 and "target 'shared_top_target.yml'" in check.stderr


def test_the_netlist_is_found_under_the_output_dir_of_the_receipt_path_not_a_fixed_one(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    out = "build/alt_out"  # another RouteRTL-configured output dir
    alt_receipt = f"{out}/bitstream/deepskopion.pin_receipt.json"
    alt_state = f"{out}/bitstream/deepskopion.pin_state.json"
    shutil.copytree(after / "build" / "pfsoc_datalogger_pin", after / out)  # the pre_build marker moves with the dir
    (after / out / "project" / "hdl").mkdir(parents=True, exist_ok=True)
    for rel in (ROM, ID):
        shutil.copyfile(after / rel, after / out / "project" / "hdl" / Path(rel).name)
    alt = after / out / "project" / "synthesis"
    alt.mkdir(parents=True, exist_ok=True)
    (alt / "deepskopion_pfsoc_top.vm").write_text("the reported netlist\n", encoding="utf-8")
    (alt / "deepskopion_pfsoc_top.vm.provenance.json").write_text(json.dumps(
        {"artifact_name": "deepskopion_pfsoc_top.vm", "stage": "synthesis", "top_module": "deepskopion_pfsoc_top",
         "target_yml": TARGET_REL}), encoding="utf-8")
    (after / TARGET_REL).write_text(yaml.safe_dump({"project": {"top_module": "deepskopion_pfsoc_top",
                                                                 "output_dir": out}}), encoding="utf-8")
    _write_netlist(after, "a decoy at the usual output dir\n")  # the decoy sits at build/pfsoc_datalogger_pin
    args = ("--target", TARGET_REL) if HOOK_TAKES_TARGET else ()
    env = {**_clean_env(), "RR_JOB_ID": "synthA", "RR_BIN": str(_IDLE), "RR_NO_BUILD_CACHE": "1"}

    def hook(*mode: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(after / "tools" / "build_pin" / "pin_generated.py"), *args, *mode],
                              cwd=after, text=True, errors="replace", capture_output=True, check=False, env=env)
    assert (after / out / "bitstream" / "deepskopion.pin_state.json").is_file() and alt_state
    done = hook("--receipt", alt_receipt, *FILES)
    assert done.returncode == 0, done.stderr
    receipt = json.loads(_read(after, alt_receipt))
    assert receipt.get("netlist_sha256") == hashlib.sha256(b"the reported netlist\n").hexdigest()  # not the decoy's
    control = hook("--check", alt_receipt, *FILES)  # control: untouched is accepted at implementation entry
    assert control.returncode == 0, control.stderr
    (alt / "deepskopion_pfsoc_top.vm").write_text("the swapped  netlist\n", encoding="utf-8")
    swapped = hook("--check", alt_receipt, *FILES)
    assert swapped.returncode == 2 and "replaced between synthesis and implementation" in swapped.stderr


def _record_leg_ready_for_implementation(root: Path) -> Path:
    base, _ = _recorded(root)
    assert _run(base, "--state", STATE, *FILES, job="synthB").returncode == 0
    assert _run(base, "--receipt", RECEIPT, *FILES, job="synthB").returncode == 0
    return base


def test_a_record_mode_build_refuses_a_swapped_netlist_too(tmp_path: Path) -> None:
    control = _record_leg_ready_for_implementation(tmp_path / "control")  # its own tree: nothing was checked before
    receipt = json.loads(_read(control, RECEIPT))
    assert receipt["mode"] == "record" and receipt.get("netlist_sha256") == hashlib.sha256(NETLIST_TEXT.encode()).hexdigest()
    assert _run(control, "--check", RECEIPT, *FILES, job="implB").returncode == 0  # untouched: accepted at first entry
    swap = _record_leg_ready_for_implementation(tmp_path / "swap")  # a separate tree, the swap is its FIRST --check
    real = swap / NETLIST
    stamp = real.stat().st_mtime_ns
    swapped = NETLIST_TEXT.replace("synthesized", "swapped....")
    assert len(swapped) == len(NETLIST_TEXT)
    real.write_text(swapped, encoding="utf-8")  # only the bytes change: same size, same mtime, same report
    os.utime(real, ns=(stamp, stamp))
    result = _run(swap, "--check", RECEIPT, *FILES, job="implB")
    assert result.returncode == 2 and "replaced between synthesis and implementation" in result.stderr
    assert hashlib.sha256(NETLIST_TEXT.encode()).hexdigest() in result.stderr
    assert hashlib.sha256(swapped.encode()).hexdigest() in result.stderr


def test_a_receipt_dir_that_is_not_the_targets_output_dir_is_refused_even_with_valid_looking_reports(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    _write_netlist(after, "the netlist of the default dir\n")  # a valid report under build/pfsoc_datalogger_pin
    other = after / "build" / "alt_out" / "project" / "synthesis"
    other.mkdir(parents=True)
    (other / "deepskopion_pfsoc_top.vm").write_text("a valid-looking decoy\n", encoding="utf-8")
    (other / "deepskopion_pfsoc_top.vm.provenance.json").write_text(json.dumps(
        {"artifact_name": "deepskopion_pfsoc_top.vm", "stage": "synthesis", "top_module": "deepskopion_pfsoc_top",
         "target_yml": TARGET_REL}), encoding="utf-8")
    ok = _run(after, "--receipt", RECEIPT, *FILES, job="synthA", netlist=False)  # control: the target's own dir
    assert ok.returncode == 0, ok.stderr
    (after / TARGET_REL).write_text(yaml.safe_dump({"project": {"name": "deepskopion", "top_module": "deepskopion_pfsoc_top",
                                                                "output_dir": "build/alt_out"}}), encoding="utf-8")
    refused = _run(after, "--check", RECEIPT, *FILES, job="implA", netlist=False)  # the receipt dir is no longer the target's
    assert refused.returncode == 2 and "resolves its output directory to" in refused.stderr, refused.stderr
    (after / TARGET_REL).write_text(yaml.safe_dump({"project": {"name": "deepskopion", "top_module": "deepskopion_pfsoc_top",
                                                                "output_dir": "build/zzz"},
                                                    "makefile_overrides": {"output_dir": "build/pfsoc_datalogger_pin"}}),
                                    encoding="utf-8")
    assert _run(after, "--check", RECEIPT, *FILES, job="implA", netlist=False).returncode == 0  # the override wins


def _two_populated_dirs(tmp_path: Path) -> Path:
    after, _ = _applying(tmp_path)
    assert _run(after, "--state", STATE, *FILES, job="synthA").returncode == 0
    _write_netlist(after, "the netlist of the default dir\n")
    other = after / "build" / "alt_out" / "project" / "synthesis"
    other.mkdir(parents=True)
    (other / "deepskopion_pfsoc_top.vm").write_text("a valid-looking decoy\n", encoding="utf-8")
    (other / "deepskopion_pfsoc_top.vm.provenance.json").write_text(json.dumps(
        {"artifact_name": "deepskopion_pfsoc_top.vm", "stage": "synthesis", "top_module": "deepskopion_pfsoc_top",
         "target_yml": TARGET_REL}), encoding="utf-8")
    return after


def _target_dirs(project: Path, project_dir: str, override: str | None) -> None:
    config = {"project": {"name": "deepskopion", "top_module": "deepskopion_pfsoc_top", "output_dir": project_dir}}
    if override:
        config["makefile_overrides"] = {"output_dir": override}
    (project / TARGET_REL).write_text(yaml.safe_dump(config), encoding="utf-8")


def test_a_disagreeing_output_dir_publishes_no_receipt_at_post_synthesis(tmp_path: Path) -> None:
    after = _two_populated_dirs(tmp_path)
    _target_dirs(after, "build/alt_out", None)  # the target's dir is the decoy's; the receipt is under the other
    result = _run(after, "--receipt", RECEIPT, *FILES, job="synthA", netlist=False)
    assert result.returncode == 2 and "resolves its output directory to" in result.stderr
    assert not (after / RECEIPT).exists()  # nothing published, so nothing was hashed into a receipt


def test_the_override_must_win_so_a_matching_lower_priority_dir_does_not_pass(tmp_path: Path) -> None:
    after = _two_populated_dirs(tmp_path)
    _target_dirs(after, "build/pfsoc_datalogger_pin", "build/alt_out")  # project dir matches the receipt, the override does not
    result = _run(after, "--receipt", RECEIPT, *FILES, job="synthA", netlist=False)
    assert result.returncode == 2 and "resolves its output directory to" in result.stderr
    assert not (after / RECEIPT).exists()
    _target_dirs(after, "build/alt_out", "build/pfsoc_datalogger_pin")  # control: the override matches the receipt
    assert _run(after, "--receipt", RECEIPT, *FILES, job="synthA", netlist=False).returncode == 0


def test_a_target_without_an_output_dir_is_refused(tmp_path: Path) -> None:
    after = _synthesised(tmp_path)
    (after / TARGET_REL).write_text(yaml.safe_dump({"project": {"top_module": "deepskopion_pfsoc_top"}}), encoding="utf-8")
    result = _run(after, "--check", RECEIPT, *FILES, job="impl77", netlist=False)
    assert result.returncode == 2 and "declares no output_dir" in result.stderr


# DS-P3.451 item 5(c), 5(d) (T5 rv-ab4e1c7b4b mediums c and d)


def test_a_control_path_that_is_a_directory_or_a_dangling_link_is_refused_not_treated_as_unarmed(tmp_path: Path) -> None:
    project = _tree(tmp_path / "p", "ffff")
    control = project / CTRL
    control.parent.mkdir(parents=True, exist_ok=True)
    control.mkdir()
    as_dir = _run(project, "--state", STATE, *FILES, job="plainA")
    assert as_dir.returncode == 2 and "not a readable regular file" in as_dir.stderr and not (project / STATE).exists()
    control.rmdir()
    control.symlink_to(tmp_path / "nowhere.json")
    dangling = _run(project, "--state", STATE, *FILES, job="plainA")
    assert dangling.returncode == 2 and "not a readable regular file" in dangling.stderr
    control.unlink()
    assert _run(project, "--state", STATE, *FILES, job="plainA").returncode == 0  # control: no control file is unarmed


def _git_stub(tmp_path: Path, out: str, code: int) -> dict:
    bindir = tmp_path / f"gitstub_{code}_{len(out)}"
    bindir.mkdir(exist_ok=True)
    stub = bindir / "git"
    stub.write_text(f"#!/bin/sh\necho '{out}'\nexit {code}\n", encoding="utf-8")
    stub.chmod(0o755)
    return {**_clean_env(), "RR_BIN": str(_IDLE), "RR_JOB_ID": "",  # never the caller's real queue
            "PATH": f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}"}


def _arm_with_git(project: Path, store: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(project / "tools" / "build_pin" / "pin_generated.py"), "arm", "record",
                           str(store)], cwd=project, text=True, errors="replace", capture_output=True, check=False, env=env)


def test_arm_in_a_tree_whose_head_cannot_be_read_is_refused(tmp_path: Path) -> None:
    sha = "a" * 40
    ok = _tree(tmp_path / "ok", "ffff")
    assert _arm_with_git(ok, tmp_path / "s0", _git_stub(tmp_path, sha, 0)).returncode == 0  # control: a valid sha arms
    for name, out, code in (("failing git, valid sha", sha, 1), ("clean exit, empty output", "", 0),
                            ("clean exit, not a sha", "HEAD-is-not-a-sha", 0)):
        project = _tree(tmp_path / name.replace(" ", "_").replace(",", ""), "ffff")
        result = _arm_with_git(project, tmp_path / "s1", _git_stub(tmp_path, out, code))
        assert result.returncode == 2 and "cannot read the tree HEAD" in result.stderr, (name, result.stderr)
        assert not (project / CTRL).exists(), name


def test_a_queue_row_with_a_null_state_is_refused_not_skipped(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    rows = json.dumps({"ok": True, "data": {"jobs": [{"id": "x1", "state": None, "cwd": str(after)}]}})
    null_state = _broken_rr(tmp_path, "rr_null_state", f"echo '{rows}'")
    result = _run(after, "--state", STATE, *FILES, job="synthA", rr=null_state)
    assert result.returncode == 3 and "malformed row" in result.stderr
    done = json.dumps({"ok": True, "data": {"jobs": [{"id": "x1", "state": "done", "cwd": str(after)}]}})
    ok = _run(after, "--state", STATE, *FILES, job="synthA", rr=_broken_rr(tmp_path, "rr_done", f"echo '{done}'"))
    assert ok.returncode == 0, ok.stderr  # control: a terminal row on this tree is not live


def test_an_unrecognised_queue_state_is_refused_like_null(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    for state in ("", "paused", "RUNNING"):
        rows = json.dumps({"ok": True, "data": {"jobs": [{"id": "x1", "state": state, "cwd": str(after)}]}})
        odd = _broken_rr(tmp_path, f"rr_state_{len(state)}_{state}", f"echo '{rows}'")
        result = _run(after, "--state", STATE, *FILES, job="synthA", rr=odd)
        assert result.returncode == 3 and "malformed row" in result.stderr, (state, result.stderr)


def test_a_list_or_object_queue_state_is_refused_not_a_traceback(tmp_path: Path) -> None:
    after, _ = _applying(tmp_path)
    for name, state in (("list", []), ("dict", {})):
        rows = json.dumps({"ok": True, "data": {"jobs": [{"id": "x1", "state": state, "cwd": str(after)}]}})
        listing = _run(after, "--state", STATE, *FILES, job="synthA", rr=_broken_rr(tmp_path, f"rr_l_{name}", f"echo '{rows}'"))
        assert listing.returncode == 3 and "malformed row" in listing.stderr and "Traceback" not in listing.stderr, name
    (after / STATE).parent.mkdir(parents=True, exist_ok=True)
    (after / STATE).write_text(json.dumps({"phase": "pre_build", "synth_job": "oldJob"}), encoding="utf-8")
    for name, state in (("list", []), ("dict", {})):
        one = json.dumps({"ok": True, "data": {"job": {"id": "oldJob", "state": state}, "jobs": []}})
        single = _run(after, "--state", STATE, *FILES, job="synthA", rr=_broken_rr(tmp_path, f"rr_j_{name}", f"echo '{one}'"))
        assert single.returncode == 3 and "recognised job state" in single.stderr and "Traceback" not in single.stderr, name


def test_a_control_path_whose_inspection_fails_is_refused_not_read_as_unarmed(tmp_path: Path, monkeypatch) -> None:
    """Only a confirmed missing control file is unarmed: a denied lstat must not take the unpinned branch."""
    import importlib.util

    hook = Path(__file__).parents[1] / "build_pin" / "pin_generated.py"
    spec = importlib.util.spec_from_file_location("pin_generated_under_test", hook)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "CONTROL", tmp_path / "pin_generated.json")
    assert module._load_control() is None  # positive control: a genuinely missing file is unarmed

    def denied(self, *args, **kwargs):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "lstat", denied)
    with pytest.raises(module.Refuse) as err:
        module._load_control()
    assert "cannot inspect" in str(err.value)


@pytest.mark.parametrize("failing", ["is_file", "read_text"])
def test_an_oserror_on_the_control_is_a_clean_exit_2_through_main_not_a_traceback(tmp_path: Path, monkeypatch, capsys, failing) -> None:
    """A permission failure following the link or reading a regular control reaches main as exit 2 and a diagnostic."""
    import importlib.util

    hook = Path(__file__).parents[1] / "build_pin" / "pin_generated.py"
    spec = importlib.util.spec_from_file_location("pin_generated_under_test_main", hook)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    control = tmp_path / "pin_generated.json"
    control.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(module, "CONTROL", control)

    def denied(self, *args, **kwargs):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, failing, denied)
    code = module.main(["--state", str(tmp_path / "state.json"), "some_file.vhd"])
    captured = capsys.readouterr()
    assert code == 2, (code, captured.err)
    assert ("cannot inspect" in captured.err or "unreadable" in captured.err) and "Traceback" not in captured.err
