# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""rr_ddr_stream's FIFO bodies for the active target's vendor (DS-P2.507).

The core-seam runner lists deepskopion_core's sources by hand (see _core_seam_common.run_core_seam). rr_ddr_stream's
rr_fifo_sync and rr_fifo_async_mixed wrappers bind a vendor body: the real XPM wrappers for Xilinx (file-scope
``library xpm``), and entity-only stubs, with no XPM, for Altera/Intel and Microchip. The package declares which file
each vendor uses in its own ip.yml (``synthesis.sources_per_vendor``). This module reads that declaration for the
vendor of the target rr runs (tools/active_target.py resolves it as rr does: $RR_TARGET, ``rr target set``, then
project.yml), so a DE25 core-seam simulation compiles the Altera stubs and never the Xilinx XPM wrappers.

No cocotb import: the desk tests read it without a simulator.
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

#: The rr_ddr_stream wrappers deepskopion_core instantiates, each with its vendor body, in compile order.
WRAPPERS = ("rr_fifo_async_mixed", "rr_fifo_sync")


def active_vendor(root: Path) -> str:
    """``hardware.vendor`` of the active target, lower case. Refuses a target it cannot resolve or one that names no
    vendor: picking a vendor's bodies by default is what DS-P2.507 removed."""
    tools = str(root / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    from active_target import load_active_target

    path, cfg = load_active_target(root)
    hardware = cfg.get("hardware") if isinstance(cfg, dict) else None
    vendor = hardware.get("vendor") if isinstance(hardware, dict) else None
    if path is None or not vendor:
        raise RuntimeError(f"DS-P2.507: no active target with a hardware.vendor under {root} "
                           "(set RR_TARGET or `rr target set`); the rr_ddr_stream FIFO bodies depend on it")
    return str(vendor).lower()


def fifo_sources(root: Path, vendor: str | None = None) -> list[str]:
    """Absolute paths, in compile order: for each wrapper, its vendor body then the wrapper itself."""
    pkg = root / "libs" / "routertl" / "rr_ddr_stream"
    vendor = vendor or active_vendor(root)
    per_vendor = yaml.safe_load((pkg / "ip.yml").read_text(encoding="utf-8"))["synthesis"]["sources_per_vendor"]
    if vendor not in per_vendor:
        raise RuntimeError(f"DS-P2.507: rr_ddr_stream declares no FIFO bodies for vendor {vendor!r} "
                           f"(it declares {sorted(per_vendor)})")
    out: list[str] = []
    for wrapper in WRAPPERS:
        bodies = [p for p in per_vendor[vendor] if Path(p).name.startswith(f"{wrapper}_xpm_body")]
        if len(bodies) != 1:
            raise RuntimeError(f"DS-P2.507: rr_ddr_stream declares {len(bodies)} {wrapper} bodies for {vendor!r}")
        out += [str(pkg / bodies[0]), str(pkg / "rtl" / "support" / f"{wrapper}.vhd")]
    return out
