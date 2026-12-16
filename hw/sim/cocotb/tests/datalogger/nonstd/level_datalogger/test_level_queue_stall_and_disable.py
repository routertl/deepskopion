# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
test_level_queue_stall_and_disable: two guards for the level change queue (LEVEL-REQ-11,
LEVEL-REQ-52), added after review of the queue fix.

- stalled_frame_is_held: a level frame presented with LEVEL_MSG_VLD=1 is held, the whole
  32-bit word and VLD, on every edge with LEVEL_MSG_RDY=0, while LEVEL_PINS and TIMESTAMP
  change underneath; the changes made during the stall are delivered after it, in order.
- flag_survives_later_changes: after a flagged overflow drains, an ordinary change is delivered, and
  LEVEL_ERRORS(0) reads 1 on every edge from the one that set it, through every frame hand-over.
- disable_clears_the_flag_and_the_queue: with LEVEL_ERRORS(0) set by a coalesce and two
  changes still queued, a disable (LEVEL_MSG_RDY held at 0 until the DISABLED frame shows it
  took effect) clears LEVEL_ERRORS(0) and drops the queue: no level frame is delivered while
  disabled, and a re-enable delivers only the current level with a
  post-enable timestamp.

Stimulus as in test_level_change_on_delivery_edge: one step per clock edge, TIMESTAMP =
TS0 + edge index. Expected values are hard-coded.
"""
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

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


def _word(pins, ts):
    return (DEV_ID << 27) | (ts << 8) | pins           # type field [26:24] = 0 (level payload)


@cocotb.test()
@requires("LEVEL-REQ-11", "LEVEL-REQ-10")
async def stalled_frame_is_held(dut):
    await _bring_up(dut)
    # edge 0: B with RDY=0 (queued); edge 1: RDY=1 raises VLD with B (not yet accepted)
    dut.LEVEL_PINS.value = B; dut.LEVEL_MSG_RDY.value = 0; dut.TIMESTAMP.value = TS0
    await RisingEdge(dut.CLK)
    dut.LEVEL_MSG_RDY.value = 1; dut.TIMESTAMP.value = TS0 + 1
    await RisingEdge(dut.CLK)
    await ReadOnly()
    assert int(dut.LEVEL_MSG_VLD.value) == 1, "positive control: B is not presented after the RDY edge"
    want = _word(B, TS0)
    held = []
    # stall for 8 edges while the pins go C (edge 3) and D (edge 6) and TIMESTAMP advances
    pins = [B, C, C, C, D, D, D, D]
    for i, p in enumerate(pins):
        await FallingEdge(dut.CLK)
        dut.LEVEL_MSG_RDY.value = 0; dut.LEVEL_PINS.value = p; dut.TIMESTAMP.value = TS0 + 2 + i
        await RisingEdge(dut.CLK)
        await ReadOnly()
        held.append((int(dut.LEVEL_MSG_VLD.value), int(dut.LEVEL_MSG_OUT.value)))
    bad = [(i, v, f"{w:#010x}") for i, (v, w) in enumerate(held) if v != 1 or w != want]
    assert not bad, f"stalled edges where VLD or the word changed (edge, VLD, word), expected VLD 1 and {want:#010x}: {bad}"
    await FallingEdge(dut.CLK)
    frames, err = await _run(dut, [(D, 1)])
    assert frames == [(B, TS0), (C, TS0 + 3), (D, TS0 + 6)], f"after the stall: frames {_fmt(frames)}"
    assert err == 0, f"LEVEL_ERRORS(0) = {err} without a coalesce"


@cocotb.test()
@requires("LEVEL-REQ-11", "LEVEL-REQ-52")
async def disable_clears_the_flag_and_the_queue(dut):
    await _bring_up(dut)
    # B, C, D under backpressure: D replaces C, LEVEL_ERRORS(0) = 1, B and D queued
    for i, p in enumerate([B, B, C, C, D, D]):
        dut.LEVEL_PINS.value = p; dut.LEVEL_MSG_RDY.value = 0; dut.TIMESTAMP.value = TS0 + i
        await RisingEdge(dut.CLK)
    await ReadOnly()
    assert int(dut.LEVEL_ERRORS.value) & 1 == 1, "positive control: no coalesce flagged before the disable"
    await FallingEdge(dut.CLK)
    dut.CONFIG.value = _cfg_word(DEV_ID, 0x000)          # disable with B and D queued
    # RDY stays 0 while the disable is latched, so B and D are still queued when it takes
    # effect; the DISABLED lifecycle frame (valid whatever RDY is) shows that it did.
    disabled_seen = False
    for i in range(10):
        dut.LEVEL_MSG_RDY.value = 0; dut.TIMESTAMP.value = TS0 + 0x80 + i
        await RisingEdge(dut.CLK)
        if int(dut.LEVEL_MSG_VLD.value) == 1:
            raw = int(dut.LEVEL_MSG_OUT.value)
            disabled_seen |= ((raw >> 24) & 0x7) == 0b100 and (raw & 0xFF) == 0x00
    assert disabled_seen, "positive control: no DISABLED frame while LEVEL_MSG_RDY was 0"
    lv = []
    for i in range(30):
        dut.LEVEL_MSG_RDY.value = 1; dut.TIMESTAMP.value = TS0 + 0x100 + i
        await RisingEdge(dut.CLK)
        if int(dut.LEVEL_MSG_VLD.value) == 1:
            raw = int(dut.LEVEL_MSG_OUT.value)
            if ((raw >> 24) & 0x7) == 0:
                lv.append((raw & 0xFF, (raw >> 8) & 0xFFFF))
    await ReadOnly()
    err_off = int(dut.LEVEL_ERRORS.value) & 1
    await FallingEdge(dut.CLK)
    assert err_off == 0, "LEVEL_ERRORS(0) still set after the disable"
    assert lv == [], f"level frames delivered after the disable: {_fmt(lv)}"
    dut.CONFIG.value = _cfg_word(DEV_ID, 0x001)          # re-enable, pins still at D
    frames = []
    for i in range(30):                                  # collect from the re-enable write on;
        rdy = 1 if i >= 8 else 0                         # RDY 0 first, so a stale entry would be presented
        dut.LEVEL_MSG_RDY.value = rdy; dut.TIMESTAMP.value = TS0 + 0x200 + i
        await RisingEdge(dut.CLK)
        if rdy == 1 and int(dut.LEVEL_MSG_VLD.value) == 1:
            raw = int(dut.LEVEL_MSG_OUT.value)
            if ((raw >> 24) & 0x7) == 0:
                frames.append((raw & 0xFF, (raw >> 8) & 0xFFFF))
    err = int(dut.LEVEL_ERRORS.value) & 1
    assert [p for p, _t in frames] == [D], f"after re-enable: frames {_fmt(frames)}, expected one {D:#04x}"
    assert all(t >= TS0 + 0x200 for _p, t in frames), f"a pre-disable timestamp escaped: {_fmt(frames)}"
    assert err == 0, "LEVEL_ERRORS(0) set again without a coalesce"


@cocotb.test()
@requires("LEVEL-REQ-11")
async def flag_survives_later_changes(dut):
    """LEVEL_ERRORS(0) set by a coalesce stays set until reset or disable. B, C, D under RDY 0 coalesce C on edge 4;
    after the queue drains, an ordinary change E (RDY at 1, no overflow) is delivered. LEVEL_ERRORS(0) is read
    settled after every edge: 0 after edges 0..3, then 1 after edge 4 and every later edge, including every edge
    that hands over a frame (LEVEL_MSG_VLD = 1)."""
    await _bring_up(dut)
    E = 0x81
    steps = [(B, 0), (B, 0), (C, 0), (C, 0), (D, 0), (D, 0)] + [(D, 1)] * 20 + [(E, 1)] + [(E, 1)] * 20
    frames, rec = [], []                          # rec: (edge, LEVEL_ERRORS(0), LEVEL_MSG_VLD) settled after it
    for i, (pins, rdy) in enumerate(steps):
        dut.LEVEL_PINS.value = pins
        dut.LEVEL_MSG_RDY.value = rdy
        dut.TIMESTAMP.value = TS0 + i
        await RisingEdge(dut.CLK)
        if int(dut.LEVEL_MSG_VLD.value) == 1 and rdy == 1:
            raw = int(dut.LEVEL_MSG_OUT.value)
            if ((raw >> 24) & 0x7) == 0:
                frames.append((raw & 0xFF, (raw >> 8) & 0xFFFF))
        await ReadOnly()
        rec.append((i, int(dut.LEVEL_ERRORS.value) & 1, int(dut.LEVEL_MSG_VLD.value)))
        await FallingEdge(dut.CLK)
    e_at = 26                                      # E is driven before edge 26 and stamped TS0 + 26
    assert frames == [(B, TS0), (D, TS0 + 4), (E, TS0 + e_at)], (
        f"positive control: frames {_fmt(frames)}, expected B, D (C coalesced) and the later change E")
    first = next((i for i, f, _v in rec if f == 1), None)
    assert first == 4, (
        f"LEVEL_ERRORS(0) first read 1 after edge {first}; D coalesces C on edge 4, so it must read 0 after edges 0..3 "
        f"and 1 from the settled value after edge 4")
    after = [(i, f, v) for i, f, v in rec if i >= first]
    assert sum(v for _i, _f, v in after) >= 2, "positive control: no frame handed over after the flag was set"
    dropped = [i for i, f, _v in after if f != 1]
    assert not dropped, (
        f"LEVEL_ERRORS(0) read 0 on edges {dropped} after it was set on edge {first} "
        f"(VLD on those edges: {[v for i, _f, v in after if i in dropped]}); it must stay set until reset or disable")


def main():
    run_simulation(
        top_level="level_datalogger",
        module="test_level_queue_stall_and_disable",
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
