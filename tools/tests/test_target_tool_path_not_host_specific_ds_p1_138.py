# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P1.138: no shipped target pins a host-specific vendor-tool install.

A ``hardware.tool_path`` names one machine's install root (``/opt/...``,
``/home/...``, ``~/...``). On any other machine that root is absent: rr rejects
it and falls back to its own lookup, so the pin does no good there and its
refusal text names a path the user never had. The clean-machine trial of the
release candidate failed its PolarFire leg with such a pin in the rejected
list. Where an install lives is the user's fact, not the project's: rr finds
it through the vendor environment variable (``LIBERO_DIR``,
``QUARTUS_ROOTDIR``, ``XILINX_VIVADO``), PATH, the EDA registry or install
discovery, and the README's Requirements section says how to point rr at a
non-default install.

Scope: ``project.yml`` and every ``targets/*.yml`` tracked in git.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _shipped_configs() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "--", "project.yml", "targets/*.yml"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.split()
    return sorted(out)


def host_specific_tool_path(cfg: object) -> str | None:
    """The hardware.tool_path value when it names a host install, else None."""
    hw = cfg.get("hardware") if isinstance(cfg, dict) else None
    tp = hw.get("tool_path") if isinstance(hw, dict) else None
    if tp is None:
        return None
    s = str(tp).strip()
    if s.startswith(("/", "~", "$")) or (len(s) > 2 and s[1] == ":" and s[2] in "\\/"):
        return s
    return None


def test_the_scan_covers_every_shipped_target() -> None:
    files = _shipped_configs()
    assert "project.yml" in files
    targets = [f for f in files if f.startswith("targets/")]
    # the three shipped targets; each must parse with a hardware section, or the guard below proves nothing
    assert {"targets/zybo_datalogger.yml", "targets/de25_datalogger.yml",
            "targets/pfsoc_datalogger.yml"} <= set(targets)
    for f in targets:
        cfg = yaml.safe_load((ROOT / f).read_text(encoding="utf-8"))
        assert isinstance(cfg, dict) and isinstance(cfg.get("hardware"), dict), f"{f}: no hardware section parsed"


def test_the_detector_flags_host_install_roots() -> None:
    for pinned in ("/opt/microchip/libero_soc/Libero_SoC", "/opt/altera_pro/25.3",
                   "~/microchip/libero_soc/Libero_SoC", "$HOME/xilinx", "C:\\Xilinx\\Vivado"):
        assert host_specific_tool_path({"hardware": {"tool_path": pinned}}) == pinned
    assert host_specific_tool_path({"hardware": {"tool": "libero"}}) is None
    assert host_specific_tool_path({"hardware": None}) is None


def test_no_shipped_target_pins_a_host_tool_path() -> None:
    pinned = []
    for f in _shipped_configs():
        tp = host_specific_tool_path(yaml.safe_load((ROOT / f).read_text(encoding="utf-8")))
        if tp is not None:
            pinned.append(f"{f}: hardware.tool_path {tp}")
    assert not pinned, (
        "shipped targets pin a host-specific vendor-tool install (the user's install location belongs in their "
        "environment, e.g. LIBERO_DIR / QUARTUS_ROOTDIR / XILINX_VIVADO, see README Requirements):\n  "
        + "\n  ".join(pinned))
