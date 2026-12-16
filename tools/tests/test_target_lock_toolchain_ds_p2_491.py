#!/usr/bin/env python3
# rr unknown-llm (AI-generated)
"""DS-P2.491 — a target lock records the toolchain the target pins, never the one PATH happens to name.

`rr lock` records the version of the quartus_sh it resolves. Its order is hardware.tool_path, then the
toolchain registry (by part), then a pinned hardware.tool_version, and only then PATH (routertl
sdk/api/tools.py resolve_tool_binary_with_source). A target that pins none of these, for a part no
registry entry supports, gets whichever Quartus the invoking shell names first. On 2026-12-11 the
same tree locked bench/targets/de25_core_baseline at Quartus Standard 22.1 from one shell and 23.1
from another. Neither edition can build its Agilex 5 part (RTL-P2.3078 for the rr side).

This file holds the checker and runs it over the product targets. The bench targets and the
installed-toolchain check are in the _bench sibling, because the public export drops bench/.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from target_files import product_target_files  # noqa: E402

#: Parts that only Quartus Pro builds: Agilex 3/5 (A3*, A5*) and Agilex 7/9 (AG*).
QUARTUS_PRO_ONLY_PART = re.compile(r"^(A[35][A-Z]|AG[A-Z])")


def resolved_hardware(target_yml: Path) -> dict:
    """The target's `hardware:` block after its `extends:` chain (child keys win)."""
    data = yaml.safe_load(target_yml.read_text(encoding="utf-8")) or {}
    hw = dict(data.get("hardware") or {})
    base = data.get("extends")
    if base:
        hw = {**resolved_hardware((target_yml.parent / base).resolve()), **hw}
    return hw


def lock_for(target_yml: Path, root: Path = ROOT) -> Path:
    """rr keeps every target's lock at targets/<stem>.routertl.lock (product or bench target)."""
    return root / "targets" / f"{target_yml.stem}.routertl.lock"


def pin_problems(target_yml: Path) -> list[str]:
    """A Quartus-Pro-only part must pin tool quartus_pro and a tool_version (or a tool_path): either skips PATH."""
    hw = resolved_hardware(target_yml)
    part = str(hw.get("part") or "")
    if str(hw.get("vendor") or "") not in ("altera", "intel") or not QUARTUS_PRO_ONLY_PART.match(part):
        return []
    problems = []
    if hw.get("tool") != "quartus_pro":
        problems.append(f"{target_yml.name}: part {part} needs tool: quartus_pro, has {hw.get('tool')!r}")
    if not hw.get("tool_version") and not hw.get("tool_path"):
        problems.append(f"{target_yml.name}: part {part} pins no hardware.tool_version, so the lock follows PATH")
    return problems


def lock_problems(target_yml: Path, lock: Path) -> list[str]:
    """The lock must record the tool_version the target pins."""
    pinned = resolved_hardware(target_yml).get("tool_version")
    if not pinned or not lock.is_file():
        return []
    locked = ((yaml.safe_load(lock.read_text(encoding="utf-8")) or {}).get("toolchain") or {}).get("version")
    if str(locked) != str(pinned):
        return [f"{lock.name}: toolchain.version {locked!r} but {target_yml.name} pins tool_version {pinned!r}"]
    return []


# --- the checker, proven able to fail ---------------------------------------------------------

def _write(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_an_unpinned_agilex_target_is_reported(tmp_path):
    t = _write(tmp_path / "variants/t.yml", {"hardware": {"vendor": "altera", "part": "A5ED013BB32AE4SCS"}})
    problems = pin_problems(t)
    assert len(problems) == 2, problems
    assert any("tool_version" in p and "PATH" in p for p in problems)


def test_a_pinned_agilex_target_and_a_non_agilex_one_pass(tmp_path):
    pinned = _write(tmp_path / "targets/p.yml", {"hardware": {
        "vendor": "altera", "part": "A5ED013BB32AE4SCS", "tool": "quartus_pro",
        "tool_version": "25.3"}})
    cyclone = _write(tmp_path / "targets/c.yml", {"hardware": {"vendor": "altera", "part": "5CSEBA6U23I7"}})
    assert pin_problems(pinned) == []
    assert pin_problems(cyclone) == []


def test_a_pin_inherited_through_extends_counts(tmp_path):
    _write(tmp_path / "targets/base.yml", {"hardware": {
        "vendor": "altera", "part": "A5ED013BB32AE4SCS", "tool": "quartus_pro",
        "tool_version": "25.3"}})
    child = _write(tmp_path / "variants/child.yml",
                   {"extends": "../targets/base.yml", "hardware": {"idcode": "0x1"}})
    assert pin_problems(child) == []


def test_a_lock_that_disagrees_with_the_pin_is_reported(tmp_path):
    t = _write(tmp_path / "targets/p.yml", {"hardware": {
        "vendor": "altera", "part": "A5ED013BB32AE4SCS", "tool": "quartus_pro",
        "tool_version": "25.3"}})
    lock = _write(tmp_path / "targets/p.routertl.lock", {"toolchain": {"version": "23.1"}})
    assert lock_problems(t, lock) == [
        "p.routertl.lock: toolchain.version '23.1' but p.yml pins tool_version '25.3'"]
    _write(lock, {"toolchain": {"version": "25.3"}})
    assert lock_problems(t, lock) == []


# --- the rule, on the product targets -----------------------------------------------------------

def test_every_product_target_pins_quartus_pro_for_its_part_and_its_lock_agrees():
    targets = product_target_files()
    assert targets, "no product target found: the rule would pass vacuously"
    problems = [p for t in targets for p in pin_problems(t) + lock_problems(t, lock_for(t))]
    assert not problems, problems
