# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P3.523: the guides tell a Zybo user to fetch the XPM simulation models with `rr eda install-xpm` first.

rr fetches the VHDL models of the Xilinx XPM macros when a simulation source declares `library xpm;`. In DeepSkopion
only rr_ddr_stream's Xilinx FIFO bodies do, and they compile only for the Zybo target. Measured 2026-12-13 on a fresh
clone with an empty HOME and PyPI routertl 5.8.1: on the default DE25 target nothing was fetched; on the Zybo target with
XILINX_VIVADO set (Vivado's settings sourced) rr compiled Vivado's SystemVerilog xpm_cdc.sv with NVC and the simulation
failed ("no corresponding `endif before end of file"); after `rr eda install-xpm` (a one-time clone from GitHub into
~/.routertl/vendor_libs/xpm) the same simulation passed. A host without XILINX_VIVADO clones the models on the first
Zybo simulation instead, which fails offline. routertl main rejects Vivado's directory (5.9); the 5.8.x clause in the
guide went when the floor reached 5.9. The Simulation section and the floor moved from the README to the host setup
guide on 2026-12-15.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOST_SETUP = ROOT / "docs" / "getting_started" / "host_setup.md"
GUIDE = ROOT / "docs" / "getting_started" / "zybo_z7_20.md"


def _step1() -> list[str]:
    text = GUIDE.read_text(encoding="utf-8")
    blocks = [b for b in re.findall(r"```bash\n(.*?)```", text, re.S) if "# 1. Select the board" in b]
    assert len(blocks) == 1, f"expected one bash block holding step 1, found {len(blocks)}"
    block = blocks[0]
    return block[block.index("# 1."):block.index("# 2.")].splitlines()


def test_zybo_step_1_fetches_the_xpm_models_after_the_packages():
    lines = [line.strip() for line in _step1()]
    assert "rr eda install-xpm" in lines, "Zybo step 1 never runs rr eda install-xpm"
    assert lines.index("rr pkg install") < lines.index("rr eda install-xpm")


def test_zybo_step_1_says_what_the_download_is_and_why_it_comes_first():
    comment = re.sub(r"[\s#]+", " ", "\n".join(line for line in _step1() if line.lstrip().startswith("#")))
    for words in ("XPM", "GitHub", "~/.routertl/vendor_libs/xpm", "offline", "Vivado"):
        assert words in comment, f"Zybo step 1's comment does not mention {words!r}"


def test_the_simulation_section_points_zybo_users_at_the_step():
    text = re.sub(r"\s+", " ", HOST_SETUP.read_text(encoding="utf-8"))
    sim = text[text.index("rr sim run test_i2c_datalogger"):]
    sim = sim[:sim.index("RouteWave opens")]
    assert "rr eda install-xpm" in sim and "zybo_datalogger" in sim and "GitHub" in sim, sim[:600]


def test_the_5_8_clause_goes_when_the_floor_reaches_5_9():
    floor = re.search(r"`routertl >= (\d+)\.(\d+)", HOST_SETUP.read_text(encoding="utf-8"))
    assert floor, "the requirements table names no routertl floor"
    if (int(floor.group(1)), int(floor.group(2))) >= (5, 9):
        assert "5.8.x" not in "\n".join(_step1()), (
            "the floor is 5.9 or newer: drop Zybo step 1's routertl 5.8.x clause (fixed in 5.9, RTL-P2.3159)")
