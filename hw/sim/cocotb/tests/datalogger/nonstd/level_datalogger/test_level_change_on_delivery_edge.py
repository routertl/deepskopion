# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
test_level_change_on_delivery_edge: every level change reaches LEVEL_MSG_OUT with its own
pins and change-instant timestamp, in change order, also when changes meet the frame
hand-over edge or arrive under backpressure (DS-T3.45; LEVEL-REQ-10, LEVEL-REQ-11).

Stimulus: one step per clock edge. Step i drives LEVEL_PINS, LEVEL_MSG_RDY and
TIMESTAMP = TS0 + i before edge i, so a change sampled on edge i carries TS0 + i.
A frame is DELIVERED on an edge with LEVEL_MSG_VLD=1 and LEVEL_MSG_RDY=1 and payload
type [26:24]=0 (as in test_level_frames_per_change). Frame layout: [23:8] timestamp,
[7:0] pins. Every test asserts the exact ordered list of (pins, timestamp) tuples and
LEVEL_ERRORS(0) (set only when a change is coalesced).

Cases (A = 0x00 is the baseline after enable):
- rdy_high_change_on_next_edge: B on edge 0, C on edge 1, RDY held at 1.
- backpressure_two_changes: B on 0, C on 2, RDY 0 until edge 4.
- backpressure_return_to_baseline: B on 0, back to A on 2, RDY 0 until 4.
- overflow_keeps_pending_and_latest: B, C, D on 0, 2, 4 with RDY 0 until 6: B and D
  are reported with their own timestamps, C is coalesced, LEVEL_ERRORS(0)=1.
- overflow_back_to_pending_level: B, A, B on 0, 2, 4 with RDY 0 until 6: the net change
  after B is nil, so only B is reported, and LEVEL_ERRORS(0)=1.
- handover_with_both_slots_full_and_a_new_change: B on 0, C on 2 (RDY 0), D on edge 4,
  the first edge with RDY=1: D takes the slot freed by the hand-over of B.
- first_enabled_edge_reports_a_nonzero_level_once: a guard. With pins at 0x3C through
  the enable, exactly one frame 0x3C (the baseline after enable is 0x00); with pins at
  0x00, no frame.
"""
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

import routertl_core as _rrc
sys.path.insert(0, str(Path(_rrc.__file__).resolve().parents[1] / "sim" / "cocotb"))

try:
    from engine.simulation import run_simulation
except ImportError:
    print("Error: Could not import engine. Run via `rr sim run`.")
    sys.exit(1)

from sdk.cocotb_helpers import requires  # noqa: E402

DEEPSKOPION_ROOT = Path(__file__).resolve().parents[7]
DEEPSKOPION_RTL = DEEPSKOPION_ROOT / "hw" / "rtl"

GENERICS = {
    "G_LEVEL_ID_WIDTH": 5,
    "G_LEVEL_DEV_ID": 24,
    "G_TIMESTAMP_WIDTH": 16,
    "G_CONFIG_WIDTH": 16,
    "G_ERROR_WIDTH": 2,
    "G_SIM_EN": 0,
}
DEV_ID = GENERICS["G_LEVEL_DEV_ID"]
A, B, C, D = 0x00, 0x5A, 0xA5, 0x3C
TS0 = 0x4000
TAIL = 40


def _cfg_word(dev_id: int, payload: int) -> int:
    return ((dev_id & 0x1F) << 11) | (payload & 0x7FF)


async def _bring_up(dut, pins=0):
    cocotb.start_soon(Clock(dut.CLK, 10, units="ns").start())
    dut.RST.value = 1
    dut.LEVEL_PINS.value = pins
    dut.LEVEL_MSG_RDY.value = 1
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0x1111
    await ClockCycles(dut.CLK, 5)
    dut.RST.value = 0
    await ClockCycles(dut.CLK, 3)
    dut.CONFIG.value = _cfg_word(DEV_ID, 0x001)    # enable
    await ClockCycles(dut.CLK, 20)                 # ENABLED frame drains


async def _run(dut, steps):
    """steps: (pins, rdy) per edge, then TAIL edges with the last pins and RDY=1.
    Returns the delivered level frames as (pins, timestamp) and LEVEL_ERRORS(0) at the end."""
    frames = []
    steps = list(steps) + [(steps[-1][0], 1)] * TAIL
    for i, (pins, rdy) in enumerate(steps):
        dut.LEVEL_PINS.value = pins
        dut.LEVEL_MSG_RDY.value = rdy
        dut.TIMESTAMP.value = TS0 + i
        await RisingEdge(dut.CLK)
        if int(dut.LEVEL_MSG_VLD.value) == 1 and rdy == 1:
            raw = int(dut.LEVEL_MSG_OUT.value)
            if ((raw >> 24) & 0x7) == 0:
                frames.append((raw & 0xFF, (raw >> 8) & 0xFFFF))
    return frames, int(dut.LEVEL_ERRORS.value) & 0x1


def _fmt(frames):
    return "[" + ", ".join(f"({p:#04x}, {t:#06x})" for p, t in frames) + "]"


def _check(scenario, frames, err, want, want_err):
    assert frames, f"{scenario}: no level payload frame at all (nothing exercised)"
    assert frames == want, f"{scenario}: frames {_fmt(frames)}, expected {_fmt(want)}"
    assert err == want_err, f"{scenario}: LEVEL_ERRORS(0) = {err}, expected {want_err}"


@cocotb.test()
@requires("LEVEL-REQ-10", "LEVEL-REQ-11")
async def rdy_high_change_on_next_edge(dut):
    await _bring_up(dut)
    frames, err = await _run(dut, [(B, 1), (C, 1)])
    _check("RDY 1, C on the edge after B", frames, err, [(B, TS0), (C, TS0 + 1)], 0)


@cocotb.test()
@requires("LEVEL-REQ-10", "LEVEL-REQ-11")
async def backpressure_two_changes(dut):
    await _bring_up(dut)
    frames, err = await _run(dut, [(B, 0), (B, 0), (C, 0), (C, 0), (C, 1)])
    _check("RDY 0 across B and C", frames, err, [(B, TS0), (C, TS0 + 2)], 0)


@cocotb.test()
@requires("LEVEL-REQ-10", "LEVEL-REQ-11")
async def backpressure_return_to_baseline(dut):
    await _bring_up(dut)
    frames, err = await _run(dut, [(B, 0), (B, 0), (A, 0), (A, 0), (A, 1)])
    _check("RDY 0 across B and the return to A", frames, err, [(B, TS0), (A, TS0 + 2)], 0)


@cocotb.test()
@requires("LEVEL-REQ-11")
async def overflow_keeps_pending_and_latest(dut):
    await _bring_up(dut)
    frames, err = await _run(dut, [(B, 0), (B, 0), (C, 0), (C, 0), (D, 0), (D, 0), (D, 1)])
    _check("RDY 0 across B, C and D", frames, err, [(B, TS0), (D, TS0 + 4)], 1)


@cocotb.test()
@requires("LEVEL-REQ-11")
async def overflow_back_to_pending_level(dut):
    await _bring_up(dut)
    frames, err = await _run(dut, [(B, 0), (B, 0), (A, 0), (A, 0), (B, 0), (B, 0), (B, 1)])
    _check("RDY 0 across B, A and B", frames, err, [(B, TS0)], 1)


@cocotb.test()
@requires("LEVEL-REQ-10", "LEVEL-REQ-11")
async def handover_with_both_slots_full_and_a_new_change(dut):
    await _bring_up(dut)
    frames, err = await _run(dut, [(B, 0), (B, 0), (C, 0), (C, 0), (D, 1)])
    _check("B, C pending, D on the first RDY edge", frames, err, [(B, TS0), (C, TS0 + 2), (D, TS0 + 4)], 0)


@cocotb.test()
@requires("LEVEL-REQ-11", "LEVEL-REQ-52")
async def first_enabled_edge_reports_a_nonzero_level_once(dut):
    """Guard: detection against the previous sample cannot invent a change at enable."""
    await _bring_up(dut, pins=D)                   # pins at D through reset and enable
    frames, err = await _run(dut, [(D, 1)] * 10)
    # the enable frame was delivered during _bring_up; what follows must be silent
    assert frames == [], f"pins steady at {D:#04x} after enable: frames {_fmt(frames)}, expected none"
    dut.CONFIG.value = _cfg_word(DEV_ID, 0x000)   # disable, then enable again with pins at D
    await ClockCycles(dut.CLK, 6)
    dut.CONFIG.value = _cfg_word(DEV_ID, 0x001)
    frames, err = await _run(dut, [(D, 1)] * 10)
    assert [p for p, _t in frames] == [D], f"re-enable with pins at {D:#04x}: frames {_fmt(frames)}, expected one {D:#04x}"
    dut.LEVEL_PINS.value = A
    await ClockCycles(dut.CLK, 6)
    dut.CONFIG.value = _cfg_word(DEV_ID, 0x000)
    await ClockCycles(dut.CLK, 6)
    dut.CONFIG.value = _cfg_word(DEV_ID, 0x001)
    frames2, err2 = await _run(dut, [(A, 1)] * 10)
    assert [p for p, _t in frames2] == [], f"re-enable with pins at 0x00: frames {_fmt(frames2)}, expected none"
    assert err == 0 and err2 == 0, f"LEVEL_ERRORS(0) set without a coalesce ({err}, {err2})"


def main():
    run_simulation(
        top_level="level_datalogger",
        module="test_level_change_on_delivery_edge",
        custom_libraries={
            "tich": [
                f"{DEEPSKOPION_RTL}/pkg_ip/datalogger/datalogger_config_pkg.vhd",
                f"{DEEPSKOPION_RTL}/pkg_ip/datalogger/datalogger_pkg.vhd",
                f"{DEEPSKOPION_RTL}/datalogger/infra/config_control/config_control.vhd",
                f"{DEEPSKOPION_RTL}/datalogger/infra/datalogger_lifecycle/datalogger_lifecycle.vhd",
                f"{DEEPSKOPION_RTL}/datalogger/nonstd/level_datalogger/level_datalogger.vhd",
            ]
        },
        generics=GENERICS,
        waves=False,
    )


if __name__ == "__main__":
    main()
