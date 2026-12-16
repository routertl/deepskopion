# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P1.138: the PolarFire fit e2e leg finds Libero the way rr does.

The shipped pfsoc target pins no install. tools/ci/pfsoc_fit_e2e_leg.py
libero_binary() therefore takes a target-level hardware.tool_path (a user's own
override) when it holds Libero, and otherwise rr's own lookup, which rejects a
tool_path without Libero and continues (LIBERO_DIR, the EDA registry, PATH,
install discovery). check_prerequisites() refuses when nothing is found.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
LEG = ROOT / "tools" / "ci" / "pfsoc_fit_e2e_leg.py"


def _leg():
    spec = importlib.util.spec_from_file_location("pfsoc_fit_e2e_leg_p1_138", LEG)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _target(tmp_path: Path, hardware: dict) -> Path:
    t = tmp_path / "pfsoc_datalogger.yml"
    t.write_text(yaml.safe_dump({"hardware": hardware}), encoding="utf-8")
    return t


def _fake_libero(root: Path) -> Path:
    exe = root / "Designer" / "bin64" / "libero"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    exe.chmod(0o755)
    return exe


def test_a_tool_path_holding_libero_wins(tmp_path: Path, monkeypatch) -> None:
    leg = _leg()
    exe = _fake_libero(tmp_path / "pinned")
    seen = []
    monkeypatch.setattr(leg, "_rr_libero", lambda cfg, target: seen.append(cfg) or Path("/elsewhere/libero"))
    assert leg.libero_binary(_target(tmp_path, {"tool_path": str(tmp_path / "pinned")})) == exe
    assert seen == []


def test_a_tool_path_without_libero_falls_through_to_rr(tmp_path: Path, monkeypatch) -> None:
    leg = _leg()
    other = _fake_libero(tmp_path / "found_by_rr")
    seen = []
    monkeypatch.setattr(leg, "_rr_libero", lambda cfg, target: seen.append(cfg) or other)
    target = _target(tmp_path, {"tool_path": str(tmp_path / "empty_root")})
    assert leg.libero_binary(target) == other
    assert seen and seen[0]["hardware"]["tool_path"] == str(tmp_path / "empty_root")


def test_no_tool_path_uses_rr(tmp_path: Path, monkeypatch) -> None:
    leg = _leg()
    other = _fake_libero(tmp_path / "found_by_rr")
    monkeypatch.setattr(leg, "_rr_libero", lambda cfg, target: other)
    assert leg.libero_binary(_target(tmp_path, {"tool": "libero"})) == other


def test_nothing_found_refuses_naming_libero_dir(tmp_path: Path, monkeypatch) -> None:
    leg = _leg()
    monkeypatch.setattr(leg, "_rr_libero", lambda cfg, target: None)
    monkeypatch.setattr(leg.shutil, "which", lambda name: "/usr/bin/rr")
    with pytest.raises(RuntimeError, match="Libero binary not found.*LIBERO_DIR"):
        leg.check_prerequisites(_target(tmp_path, {"tool": "libero"}))


def test_a_lookup_that_cannot_run_fails_closed(tmp_path: Path, monkeypatch) -> None:
    """rr on PATH whose interpreter cannot be found: a refusal, never a None that a caller would read as
    'Libero not installed' and skip on."""
    leg = _leg()
    fake_rr = tmp_path / "rr"
    fake_rr.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    monkeypatch.setattr(leg.shutil, "which", lambda name: str(fake_rr))
    with pytest.raises(RuntimeError, match="Libero binary not found: rr's lookup could not run"):
        leg.libero_binary(_target(tmp_path, {"tool": "libero"}))


def test_the_shipped_target_resolves_through_rr_where_libero_is_installed() -> None:
    """Positive control on a host with Libero: the shipped (unpinned) target still finds it through rr."""
    leg = _leg()
    if leg.shutil.which("rr") is None:
        pytest.skip("NOT EXERCISED: rr CLI not on PATH")
    found = leg.libero_binary()
    if found is None:
        pytest.skip("NOT EXERCISED: rr's lookup finds no Libero on this host")
    assert found.is_file() and found.name == "libero" and found.parent.name == "bin64"
