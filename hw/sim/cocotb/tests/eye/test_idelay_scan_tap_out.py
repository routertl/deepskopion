# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""idelay_scan TAP_OUT: the applied tap reads back, not the requested one (EYE-XB-REQ-7, DS-P3.442).

The classic_xb slave reports TAP_OUT in EYE_STATUS[9:5] so a sweep row is judged by the tap the IDELAYE2 actually
holds. A readback that echoed the TAP input would hide a load that never happened (LD stuck low), so the test
changes TAP without LD and requires TAP_OUT to keep the last loaded value, then loads and requires the new value.
Bound to the `xilinx` architecture (nvc binds the last analysed one, as test_idelay_scan): TAP_OUT is IDELAYE2
CNTVALUEOUT. Expected values are hard-coded.

Run: rr sim run test_idelay_scan_tap_out --queue --wait
"""
import os
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ReadOnly, RisingEdge, FallingEdge

test_dir = Path(__file__).resolve().parent
os.environ["ROUTERTL_WAVES_DIR"] = str(test_dir.parents[3] / "waves")

import sim.cocotb  # noqa: E402
_sdk_file = getattr(sim.cocotb, "__file__", None)
sdk_cocotb_path = Path(_sdk_file).parent if _sdk_file else Path(list(sim.cocotb.__path__)[0])
if sdk_cocotb_path.exists():
    sys.path.insert(0, str(sdk_cocotb_path))

from engine.simulation import run_simulation  # noqa: E402
from sdk.cocotb_helpers import requires  # noqa: E402

TAP_W = 5


async def _calibrate(dut):
    cocotb.start_soon(Clock(dut.CLK, 10, units="ns").start())
    cocotb.start_soon(Clock(dut.REFCLK, 5, units="ns").start())
    dut.RST.value = 1
    dut.LD.value = 0
    dut.TAP.value = 0
    dut.DIN.value = 0
    for _ in range(8):
        await RisingEdge(dut.CLK)
    await FallingEdge(dut.CLK)
    dut.RST.value = 0
    for _ in range(200):
        await RisingEdge(dut.REFCLK)
        if int(dut.RDY.value) == 1:
            break
    assert int(dut.RDY.value) == 1, "positive control: IDELAYCTRL never asserted RDY"
    await FallingEdge(dut.CLK)


async def _tap_out_after(dut, edges):
    for _ in range(edges):
        await RisingEdge(dut.CLK)
    await ReadOnly()
    v = int(dut.TAP_OUT.value)
    await FallingEdge(dut.CLK)
    return v


async def _load(dut, tap):
    dut.TAP.value = tap
    dut.LD.value = 1
    await FallingEdge(dut.CLK)
    dut.LD.value = 0


@cocotb.test()
@requires("EYE-XB-REQ-7")
async def tap_out_reports_the_loaded_tap_not_the_requested_one(dut):
    await _calibrate(dut)
    assert await _tap_out_after(dut, 2) == 0, "TAP_OUT not 0 after reset"
    dut.TAP.value = 19                                   # requested, never loaded
    assert await _tap_out_after(dut, 6) == 0, "TAP_OUT followed TAP without LD: it reports the request, not the load"
    await _load(dut, 19)
    assert await _tap_out_after(dut, 2) == 19, "TAP_OUT did not report the tap loaded on LD (19)"
    dut.TAP.value = 7                                    # a new request without a load
    assert await _tap_out_after(dut, 6) == 19, "TAP_OUT moved to a requested tap that was never loaded (7)"
    got = {}
    for tap in range(32):
        await _load(dut, tap)
        got[tap] = await _tap_out_after(dut, 2)
    bad = {t: v for t, v in got.items() if v != t}
    assert not bad, f"TAP_OUT after loading tap t is not t: {bad}"


def main():
    run_simulation(
        top_level="idelay_scan",
        module="test_idelay_scan_tap_out",
        top_level_lang="vhdl",
        generics={"G_TAP_W": TAP_W},
        waves=False,
        work_lib="tich",
        custom_libraries={"tich": [str(test_dir.parents[4] / "hw/rtl/eye/idelay_scan.vhd")]},
    )


if __name__ == "__main__":
    main()
