# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P2.455: every product target generates the REA BUILD_ID package before a sim, not only before a build.

generated/rr_rea_build_id_pkg.vhd is gitignored; rr_rea_regbank `use`s it. zybo_datalogger generated it only in
pre_build, so on a fresh tree with that target active the DS-P1.65 mix benches failed "design unit
RR_REA_BUILD_ID_PKG not found in library WORK" (20 tests in DS-P1.134 D1), passing only after some earlier test had
run a build hook. de25_datalogger and pfsoc_datalogger already generate it in pre_sim.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import datalogger_mix_bench as bench  # noqa: E402  (a sim-driving module: xdist_group rr_sim_one_checkout)
from target_files import product_target_files  # noqa: E402

PKG = "generated/rr_rea_build_id_pkg.vhd"


def _hooks_writing(target: Path, stage: str) -> list[dict]:
    hooks = ((yaml.safe_load(target.read_text(encoding="utf-8")) or {}).get("hooks") or {}).get(stage) or []
    return [h for h in hooks if PKG in (h.get("expected_outputs") or [])]


def test_a_target_that_builds_the_package_also_generates_it_before_sim():
    targets = list(product_target_files(ROOT))
    building = [t for t in targets if _hooks_writing(t, "pre_build")]
    assert {t.stem for t in building} >= {"zybo_datalogger", "de25_datalogger", "pfsoc_datalogger"}, building
    missing = [t.stem for t in building if not _hooks_writing(t, "pre_sim")]
    assert missing == [], f"targets that generate {PKG} only before a build, not before a sim: {missing}"


def test_the_zybo_sim_hook_runs_the_build_hook_command():
    """A sim and a build of one target stamp the same BUILD_ID: same script, same arguments."""
    target = ROOT / "targets" / "zybo_datalogger.yml"
    sims, builds = _hooks_writing(target, "pre_sim"), _hooks_writing(target, "pre_build")
    assert len(sims) == 1 and len(builds) == 1, (
        f"zybo_datalogger: {len(sims)} pre_sim and {len(builds)} pre_build hooks write {PKG}; expected one of each")
    assert (sims[0]["script"], sims[0]["args"]) == (builds[0]["script"], builds[0]["args"])


@pytest.fixture(scope="module", autouse=True)
def _ensure_workspace_synced():
    yield from bench.workspace_synced()


def test_a_mix_bench_on_zybo_passes_with_the_package_deleted(monkeypatch):
    """Done-when 2: delete the generated package first; the bench still analyses, elaborates and passes."""
    monkeypatch.setenv("RR_TARGET", "targets/zybo_datalogger.yml")
    (ROOT / PKG).unlink(missing_ok=True)
    assert not (ROOT / PKG).exists()
    assert bench.bench_failure("default") is None
    assert (ROOT / PKG).is_file(), f"the bench passed but nothing regenerated {PKG}"
