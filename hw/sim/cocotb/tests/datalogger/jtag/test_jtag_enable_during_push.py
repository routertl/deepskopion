# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
test_jtag_enable_during_push: a disable that takes effect in any cycle must produce
a DISABLED event (DS-T3.47; JTAG-REQ-2 lifecycle, the disable half).

In jtag_datalogger.vhd EnableQ follows the latched enable in every cycle
(:208), but the ENABLED/DISABLED edge test runs only in the capture branch
(StgCnt = 0, :225-233). While staged parts are pushed (:215), an enable change
is absorbed into EnableQ and no lifecycle event is staged.

Method: one DR shift of a byte per trial. The disable word (CONFIG with this
device id and enable=0) is written at an offset swept across the cycles around
the last shift bit, where the TDI and TDO parts of the byte are pushed. Every
trial must produce a DISABLED event. Between trials the datalogger is enabled
again and the TAP is returned to Run-Test/Idle.

Presence checks: the harness asserts that at least one offset does produce a
DISABLED event, so a broken collector or a wrong disable word cannot pass as
"every offset lost".

Two more sweeps cover the enable edge. A re-enable after a disable that started before the
shift always meets a capture-mode cycle, because no part is pushed while disabled; that test
documents it. A one-cycle disable pulse swept across the window puts both edges near the
push cycles; both events are required. A disable/enable/disable burst swept across the same
window is reported in full, in order, with JTAG_ERRORS unchanged.

Lifecycle events carry the TIMESTAMP of the cycle the enable change is seen, not of the cycle
they are staged: with TIMESTAMP counting clock cycles, a one-cycle disable pulse gives an
ENABLED stamp one above the DISABLED stamp, and the DISABLED stamp keeps the same distance to
the write at every offset.

TAP edges are not lost while staged parts are pushed: with verbose_tap set and TCK at clk_sys/4
(two cycles low, two high, the rate the RTL header allows), two DR byte shifts report every
TAP transition and both TDI bytes. The same TCK rate with the densest verbose bursts (a
one-bit DR shift ends in Exit1-DR: TDI, TDO, dr_shift_end and a tap_state on one edge, looped
through Pause-DR and Exit2-DR) and a two-cycle disable in every Pause-DR self-loop reports
every message, every lifecycle event, and leaves JTAG_ERRORS at 0.

Run: rr sim run test_jtag_enable_during_push --queue --wait
"""
from __future__ import annotations

import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

try:
    from engine.simulation import run_simulation
except ImportError:
    run_simulation = None

try:
    from sdk.cocotb_helpers import requires
except ImportError:
    def requires(*_a, **_k):
        def _d(f):
            return f
        return _d

_RTL = Path(__file__).resolve().parents[5] / "rtl"   # deepskopion/hw/rtl

PERIOD = 10           # ns, 100 MHz clk_sys
HALF = 4              # clk_sys cycles per TCK half-period
DEV_ID = 16
CFG_EN = (DEV_ID << 11) | 1      # device_id[15:11]=16, enable[0]=1
CFG_DIS = (DEV_ID << 11) | 0     # same device, enable=0
T_EVENT = 0b100
EV_DISABLED = 0x00
EV_ENABLED = 0x03
STEP = 2 * HALF + 1              # clk cycles per TAP step in TapMaster.edge
# The last shift bit's TAP step starts after SELECT-DR, CAPTURE, SHIFT entry and 7 bits.
LAST_BIT_START = (3 + 7) * STEP
OFFSETS = range(LAST_BIT_START - 4, LAST_BIT_START + 2 * STEP + 4)

GENERICS = {
    "G_JTAG_ID_WIDTH": 5, "G_JTAG_DEV_ID": DEV_ID, "G_JTAG_PINS": 4,
    "G_TIMESTAMP_WIDTH": 16, "G_CONFIG_WIDTH": 16, "G_ERROR_WIDTH": 2,
    "G_FIFO_DEPTH_LOG2": 4,
}


def mtype(m):
    return (m >> 24) & 0x7


def payload(m):
    return m & 0xFF


class TapMaster:
    """JTAG_PINS = [0]TCK [1]TMS [2]TDI [3]TDO, each TCK phase held HALF clk cycles."""

    def __init__(self, dut):
        self.dut = dut

    async def edge(self, tms, tdi=0, tdo=0):
        self.dut.JTAG_PINS.value = (tdo << 3) | (tdi << 2) | (tms << 1)
        await ClockCycles(self.dut.CLK, HALF)
        self.dut.JTAG_PINS.value = (tdo << 3) | (tdi << 2) | (tms << 1) | 1
        await ClockCycles(self.dut.CLK, HALF)
        self.dut.JTAG_PINS.value = (tdo << 3) | (tdi << 2) | (tms << 1)
        await ClockCycles(self.dut.CLK, 1)

    async def to_idle(self):
        for _ in range(5):
            await self.edge(1)          # Test-Logic-Reset
        await self.edge(0)              # Run-Test/Idle

    async def shift_dr_byte(self, byte):
        await self.edge(1)              # Select-DR
        await self.edge(0)              # Capture-DR
        await self.edge(0)              # Shift-DR entry
        for i in range(8):
            await self.edge(1 if i == 7 else 0, (byte >> i) & 1, (~byte >> i) & 1)
        await self.edge(1)              # Exit1 -> Update
        await self.edge(0)              # Run-Test/Idle


async def write_config(dut, word, at):
    await ClockCycles(dut.CLK, at)
    dut.CONFIG.value = word
    await ClockCycles(dut.CLK, 4)
    dut.CONFIG.value = 0               # another id: ignored by this device


async def bring_up(dut):
    """Clock, reset and a message collector; returns the collected-message list."""
    cocotb.start_soon(Clock(dut.CLK, PERIOD, units="ns").start())
    dut.RST.value = 1
    dut.JTAG_PINS.value = 0
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0
    dut.JTAG_MSG_RDY.value = 1
    await ClockCycles(dut.CLK, 5)
    dut.RST.value = 0
    await ClockCycles(dut.CLK, 3)
    msgs = []

    async def collect():
        while True:
            await FallingEdge(dut.CLK)
            try:
                if int(dut.JTAG_MSG_VLD.value) == 1 and int(dut.JTAG_MSG_RDY.value) == 1:
                    msgs.append(int(dut.JTAG_MSG_OUT.value))
            except ValueError:
                pass
    cocotb.start_soon(collect())
    return msgs


def events(msgs, code):
    return [m for m in msgs if mtype(m) == T_EVENT and payload(m) == code]


async def pulse_disable(dut, at):
    """A one-cycle disable on the CONFIG bus at clock offset *at*, then enable again."""
    await ClockCycles(dut.CLK, at)
    dut.CONFIG.value = CFG_DIS
    await ClockCycles(dut.CLK, 1)
    dut.CONFIG.value = CFG_EN
    await ClockCycles(dut.CLK, 4)
    dut.CONFIG.value = 0


@cocotb.test()
@requires("JTAG-REQ-2")
async def disable_in_any_cycle_emits_disabled(dut):
    msgs = await bring_up(dut)
    tap = TapMaster(dut)
    lost, seen = [], []
    for k in OFFSETS:
        await write_config(dut, CFG_EN, 0)
        await ClockCycles(dut.CLK, 8)
        await tap.to_idle()
        await ClockCycles(dut.CLK, 20)
        i0 = len(msgs)
        dis = cocotb.start_soon(write_config(dut, CFG_DIS, k))
        await tap.shift_dr_byte(0xA5)
        await dis
        await ClockCycles(dut.CLK, 30)
        (seen if events(msgs[i0:], EV_DISABLED) else lost).append(k)
    assert seen, f"harness: no offset produced a DISABLED event (offsets {list(OFFSETS)})"
    assert not lost, (
        f"a disable written at clock offset(s) {lost} after the shift start produced no DISABLED event "
        f"({len(lost)} of {len(OFFSETS)} offsets; DISABLED seen at {seen})")


@cocotb.test()
@requires("JTAG-REQ-2")
async def enable_in_any_cycle_emits_enabled(dut):
    """Re-enable written at every offset of the same window, the device disabled before the shift.
    No part is pushed while disabled, so this edge always meets a capture-mode cycle."""
    msgs = await bring_up(dut)
    tap = TapMaster(dut)
    lost, seen = [], []
    for k in OFFSETS:
        await write_config(dut, CFG_EN, 0)
        await ClockCycles(dut.CLK, 8)
        await tap.to_idle()
        await write_config(dut, CFG_DIS, 0)
        await ClockCycles(dut.CLK, 20)
        i0 = len(msgs)
        en = cocotb.start_soon(write_config(dut, CFG_EN, k))
        await tap.shift_dr_byte(0xA5)
        await en
        await ClockCycles(dut.CLK, 30)
        (seen if events(msgs[i0:], EV_ENABLED) else lost).append(k)
    assert seen, f"harness: no offset produced an ENABLED event (offsets {list(OFFSETS)})"
    assert not lost, f"an enable written at clock offset(s) {lost} produced no ENABLED event (ENABLED seen at {seen})"


@cocotb.test()
@requires("JTAG-REQ-2")
async def short_disable_in_any_cycle_emits_both_events(dut):
    """A one-cycle disable swept across the push window: the disable edge and the enable
    edge one cycle later must each produce their event. Positive control: the pulse reaches
    the device (a DISABLED event at one offset or more)."""
    msgs = await bring_up(dut)
    tap = TapMaster(dut)
    bad, good = [], []
    for k in OFFSETS:
        await write_config(dut, CFG_EN, 0)
        await ClockCycles(dut.CLK, 8)
        await tap.to_idle()
        await ClockCycles(dut.CLK, 20)
        i0 = len(msgs)
        pulse = cocotb.start_soon(pulse_disable(dut, k))
        await tap.shift_dr_byte(0xA5)
        await pulse
        await ClockCycles(dut.CLK, 30)
        dis, ena = bool(events(msgs[i0:], EV_DISABLED)), bool(events(msgs[i0:], EV_ENABLED))
        (good if dis and ena else bad).append((k, int(dis), int(ena)))
    assert any(b[1] for b in bad) or good, (
        f"harness: the disable pulse produced no DISABLED event at any offset ({bad[:5]} ...)")
    assert not bad, (
        f"a one-cycle disable at clock offset(s) {[b[0] for b in bad]} lost an event "
        f"((offset, DISABLED, ENABLED) = {bad}; both seen at {[g[0] for g in good]})")


TS_RTI, TS_SEL_DR, TS_CAP_DR, TS_SHIFT_DR, TS_EXIT1_DR, TS_UPDATE_DR = 0x1, 0x2, 0x3, 0x4, 0x5, 0x8
T_TDI, T_TAP_STATE = 0b001, 0b011
CFG_VERBOSE = (DEV_ID << 11) | 0b101   # enable[0] + verbose_tap[2]


def stamp(m):
    return (m >> 8) & 0xFFFF


async def burst_dis_en_dis(dut, at):
    """Disable, enable, disable on three consecutive cycles at clock offset *at*."""
    await ClockCycles(dut.CLK, at)
    for word in (CFG_DIS, CFG_EN, CFG_DIS):
        dut.CONFIG.value = word
        await ClockCycles(dut.CLK, 1)
    await ClockCycles(dut.CLK, 3)
    dut.CONFIG.value = 0


@cocotb.test()
@requires("JTAG-REQ-2", "JTAG-REQ-9")
async def burst_of_three_changes_is_reported_in_full(dut):
    """A disable/enable/disable burst swept across the push window: all three events, in order,
    at every offset, and JTAG_ERRORS unchanged (no event is dropped, so none is counted). A
    global reset before each trial keeps the 2-bit count from saturating."""
    msgs = await bring_up(dut)
    tap = TapMaster(dut)
    full, bad = [], []
    for k in OFFSETS:
        dut.RST.value = 1
        await ClockCycles(dut.CLK, 2)
        dut.RST.value = 0
        await ClockCycles(dut.CLK, 2)
        await write_config(dut, CFG_EN, 0)
        await ClockCycles(dut.CLK, 8)
        await tap.to_idle()
        await ClockCycles(dut.CLK, 20)
        err0 = int(dut.JTAG_ERRORS.value)
        i0 = len(msgs)
        burst = cocotb.start_soon(burst_dis_en_dis(dut, k))
        await tap.shift_dr_byte(0xA5)
        await burst
        await ClockCycles(dut.CLK, 30)
        life = [payload(m) for m in msgs[i0:] if mtype(m) == T_EVENT and payload(m) in (EV_DISABLED, EV_ENABLED)]
        derr = int(dut.JTAG_ERRORS.value) - err0
        if life == [EV_DISABLED, EV_ENABLED, EV_DISABLED] and derr == 0:
            full.append(k)
        else:
            bad.append((k, [hex(e) for e in life], derr))
    assert full or any(b[1] for b in bad), "harness: the burst produced no lifecycle event at any offset"
    assert not bad, (
        f"burst not reported in full at offset(s): (offset, lifecycle events, JTAG_ERRORS delta) = {bad}; "
        f"in full at {full}")


async def count_timestamp(dut):
    """TIMESTAMP = clock cycle count, changed right after each rising edge."""
    n = 0
    while True:
        await FallingEdge(dut.CLK)
        n = (n + 1) & 0xFFFF
        dut.TIMESTAMP.value = n


@cocotb.test()
@requires("JTAG-REQ-2")
async def lifecycle_events_carry_the_change_instant(dut):
    """A one-cycle disable swept across the push window, TIMESTAMP counting cycles. At every
    offset: ENABLED stamp - DISABLED stamp = 1 (the pulse length), and DISABLED stamp - the
    TIMESTAMP at the write is the same as at every other offset."""
    msgs = await bring_up(dut)
    cocotb.start_soon(count_timestamp(dut))
    tap = TapMaster(dut)
    rows = []
    for k in OFFSETS:
        await write_config(dut, CFG_EN, 0)
        await ClockCycles(dut.CLK, 8)
        await tap.to_idle()
        await ClockCycles(dut.CLK, 20)
        i0 = len(msgs)
        written = []

        async def pulse(at):
            await ClockCycles(dut.CLK, at)
            await FallingEdge(dut.CLK)
            dut.CONFIG.value = CFG_DIS
            written.append(int(dut.TIMESTAMP.value))
            await FallingEdge(dut.CLK)
            dut.CONFIG.value = CFG_EN
            await ClockCycles(dut.CLK, 4)
            dut.CONFIG.value = 0
        p = cocotb.start_soon(pulse(k))
        await tap.shift_dr_byte(0xA5)
        await p
        await ClockCycles(dut.CLK, 30)
        dis = [stamp(m) for m in events(msgs[i0:], EV_DISABLED)]
        ena = [stamp(m) for m in events(msgs[i0:], EV_ENABLED)]
        rows.append((k, written[0], dis, ena))
    assert any(r[2] for r in rows), f"harness: the disable pulse produced no DISABLED event at any offset ({rows[:4]} ...)"
    both = [r for r in rows if len(r[2]) == 1 and len(r[3]) == 1]
    missing = [(r[0], len(r[2]), len(r[3])) for r in rows if r not in both]
    assert not missing, f"offsets without exactly one DISABLED and one ENABLED (offset, n_dis, n_en): {missing}"
    gap = [(r[0], r[3][0] - r[2][0]) for r in rows if (r[3][0] - r[2][0]) & 0xFFFF != 1]
    assert not gap, f"ENABLED stamp - DISABLED stamp != 1 for a one-cycle disable (offset, delta): {gap}"
    lat = sorted({(r[2][0] - r[1]) & 0xFFFF for r in rows})
    assert len(lat) == 1, (
        f"DISABLED stamp - write time differs between offsets: {sorted({(r[0], (r[2][0] - r[1]) & 0xFFFF) for r in rows})}")


async def fast_edge(dut, tms, tdi=0):
    """One TCK period of four clk_sys cycles: two low, two high."""
    dut.JTAG_PINS.value = (tdi << 2) | (tms << 1)
    await ClockCycles(dut.CLK, 2)
    dut.JTAG_PINS.value = (tdi << 2) | (tms << 1) | 1
    await ClockCycles(dut.CLK, 2)


async def fast_shift_dr_byte(dut, byte):
    for tms in (1, 0, 0):                          # Select-DR, Capture-DR, Shift-DR
        await fast_edge(dut, tms)
    for i in range(8):
        await fast_edge(dut, 1 if i == 7 else 0, (byte >> i) & 1)
    await fast_edge(dut, 1)                        # Exit1 -> Update
    await fast_edge(dut, 0)                        # Run-Test/Idle


@cocotb.test()
@requires("JTAG-REQ-11", "JTAG-REQ-3")
async def verbose_capture_at_tck_quarter_clk_loses_no_edge(dut):
    """verbose_tap with TCK at clk_sys/4: two DR byte shifts report every TAP transition and both
    TDI bytes. Positive control: the same trajectory at the slow TCK of the other tests."""
    want_states = [TS_SEL_DR, TS_CAP_DR, TS_SHIFT_DR, TS_EXIT1_DR, TS_UPDATE_DR, TS_RTI] * 2
    msgs = await bring_up(dut)
    tap = TapMaster(dut)
    await write_config(dut, CFG_VERBOSE, 0)
    await ClockCycles(dut.CLK, 8)
    await tap.to_idle()
    await ClockCycles(dut.CLK, 20)
    i0 = len(msgs)
    for b in (0xA5, 0x3C):
        await tap.shift_dr_byte(b)
    await ClockCycles(dut.CLK, 30)
    slow = msgs[i0:]
    assert [payload(m) & 0xF for m in slow if mtype(m) == T_TAP_STATE] == want_states and \
        [payload(m) for m in slow if mtype(m) == T_TDI] == [0xA5, 0x3C], (
        f"positive control at slow TCK failed: {[hex(m) for m in slow]}")
    i0 = len(msgs)
    for b in (0xA5, 0x3C):
        await fast_shift_dr_byte(dut, b)
    dut.JTAG_PINS.value = 0
    await ClockCycles(dut.CLK, 30)
    fast = msgs[i0:]
    states = [payload(m) & 0xF for m in fast if mtype(m) == T_TAP_STATE]
    tdi = [payload(m) for m in fast if mtype(m) == T_TDI]
    assert states == want_states and tdi == [0xA5, 0x3C], (
        f"TCK at clk_sys/4: tap_state {[hex(x) for x in states]}, TDI {[hex(x) for x in tdi]}; "
        f"expected {[hex(x) for x in want_states]}, TDI ['0xa5', '0x3c']")


TS_PAUSE_DR, TS_EXIT2_DR = 0x6, 0x7
EV_DR_END = 0x40
CFG_VERBOSE_DIS = (DEV_ID << 11) | 0b100   # verbose_tap kept, enable 0


async def fast_edge_with_disable(dut, tms, disable):
    """A clk_sys/4 TCK period; with *disable*, CONFIG disables this device for its two low cycles."""
    dut.JTAG_PINS.value = tms << 1
    if disable:
        dut.CONFIG.value = CFG_VERBOSE_DIS
    await ClockCycles(dut.CLK, 2)
    dut.JTAG_PINS.value = (tms << 1) | 1
    if disable:
        dut.CONFIG.value = CFG_VERBOSE
    await ClockCycles(dut.CLK, 2)


@cocotb.test()
@requires("JTAG-REQ-9", "JTAG-REQ-11", "JTAG-REQ-2")
async def verbose_bursts_and_enable_changes_at_tck_quarter_clk_drop_nothing(dut):
    """Worst-case verbose load at TCK = clk_sys/4 plus enable changes: nothing dropped, nothing counted."""
    loops = 6
    msgs = await bring_up(dut)
    tap = TapMaster(dut)
    await write_config(dut, CFG_VERBOSE, 0)
    await ClockCycles(dut.CLK, 8)
    await tap.to_idle()
    await ClockCycles(dut.CLK, 20)
    err0 = int(dut.JTAG_ERRORS.value)
    i0 = len(msgs)
    plan = [(1, False), (0, False), (0, False), (1, False)]            # Select, Capture, Shift, Exit1 (1 bit)
    plan += [(0, False), (0, True), (1, False), (0, False), (1, False)] * loops   # Pause, Pause+disable, Exit2, Shift, Exit1
    plan += [(1, False), (0, False)]                                    # Update, Run-Test/Idle
    for tms, dis in plan:
        await fast_edge_with_disable(dut, tms, dis)
    dut.JTAG_PINS.value = 0
    await ClockCycles(dut.CLK, 60)
    got = msgs[i0:]
    states = [payload(m) & 0xF for m in got if mtype(m) == T_TAP_STATE]
    want = [TS_SEL_DR, TS_CAP_DR, TS_SHIFT_DR, TS_EXIT1_DR]
    want += [TS_PAUSE_DR, TS_EXIT2_DR, TS_SHIFT_DR, TS_EXIT1_DR] * loops
    want += [TS_UPDATE_DR, TS_RTI]
    life = [payload(m) for m in got if mtype(m) == T_EVENT and payload(m) in (EV_DISABLED, EV_ENABLED)]
    ends = [m for m in got if mtype(m) == T_EVENT and (payload(m) & 0xF0) == EV_DR_END]
    tdi = [m for m in got if mtype(m) == T_TDI]
    derr = int(dut.JTAG_ERRORS.value) - err0
    assert len(got) > 4 * loops, f"harness: only {len(got)} messages for {loops} loops"
    assert states == want, (
        f"tap_state {[hex(x) for x in states]}, expected {[hex(x) for x in want]}")
    assert life == [EV_DISABLED, EV_ENABLED] * loops, f"lifecycle events {[hex(x) for x in life]}, expected DISABLED, ENABLED x {loops}"
    assert len(ends) == loops + 1 and len(tdi) == loops + 1, (
        f"{len(ends)} dr_shift_end and {len(tdi)} TDI messages, expected {loops + 1} of each")
    assert derr == 0, f"JTAG_ERRORS rose by {derr}: messages dropped at the documented TCK rate"


def main():
    if run_simulation is None:
        raise RuntimeError("run via `rr sim run test_jtag_enable_during_push`")
    run_simulation(
        top_level="jtag_datalogger",
        module=Path(__file__).stem,
        custom_libraries={
            "tich": [
                f"{_RTL}/pkg_ip/datalogger/datalogger_config_pkg.vhd",
                f"{_RTL}/pkg_ip/datalogger/datalogger_pkg.vhd",
                f"{_RTL}/datalogger/infra/config_control/config_control.vhd",
                f"{_RTL}/datalogger/jtag/jtag_datalogger.vhd",
            ],
        },
        generics=GENERICS,
        waves=False,
        simulator="nvc",
    )


if __name__ == "__main__":
    main()
