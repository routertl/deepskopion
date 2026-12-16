# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
test_jtag_reference_model: the exact ordered message stream and the exact JTAG_ERRORS value of jtag_datalogger
against a cycle-level reference model (DS-T3.47, DS-T3.50; JTAG-REQ-2, JTAG-REQ-9, JTAG-REQ-11).

The model is written from the FDD (Per-cycle processing, Staging queue, Message FIFO): every CLK cycle it pushes
the oldest staged message to the FIFO (a full FIFO drops it and counts), forms this cycle's messages (an
ENABLED/DISABLED event for a change of configEnable, stamped with this cycle's TIMESTAMP, then up to four TAP-step
messages for a detected TCK rise while enabled) and appends them in order to an 8-entry staging ring (a full ring
drops the message and counts); JTAG_ERRORS saturates at 3. A monitor records, in ReadOnly after every rising edge,
the inputs the RTL's combinational process uses at the next edge: JTAG_PINS, RST, TIMESTAMP, JTAG_MSG_RDY and the
internal configEnable and verboseTap (configEnable is read from the DUT so the config_control latch latency is
not modelled; every other register is). The model replays them and the test compares every word, in order.

Scenarios:
- enable_change_on_a_full_byte_edge: an ENABLED event on the TCK edge that completes a byte (TDI 0xA5, TDO 0x3C,
  distinct so a swap shows), each trial from a TAP reset, a disable swept over the last two edges; positive
  control: the model sees an event and a full byte in one cycle.
- worst_case_verbose_bursts_with_enable_changes: TCK = clk_sys/4, one-bit DR shifts that end in Exit1-DR (TDI,
  TDO, dr_shift_end and tap_state on one edge), each trial from a TAP reset, and a disable of 2 or 3 cycles
  whose start is swept over the Shift and Exit1 edges. Exact stream, JTAG_ERRORS 0, and (positive control) at least one cycle
  where the model appended five messages: an enable change on the same cycle as a four-message TAP step.
- staging_ring_overflow_is_counted: outside the documented rate (TCK every other cycle, the enable toggled every
  cycle for a window of 8..40 cycles, one trial per window with a reset between) the ring overflows. Exact
  stream (the dropped words are missing from both) and JTAG_ERRORS equal to the model's count in every trial;
  at least one trial drops 1..2 words, so the count is checked below saturation.

Run: rr sim run test_jtag_reference_model --queue --wait
"""
from __future__ import annotations

from collections import deque
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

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

_RTL = Path(__file__).resolve().parents[5] / "rtl"

PERIOD = 10
DEV_ID = 16
CFG_VERBOSE = (DEV_ID << 11) | 0b101
CFG_VERBOSE_DIS = (DEV_ID << 11) | 0b100
GENERICS = {
    "G_JTAG_ID_WIDTH": 5, "G_JTAG_DEV_ID": DEV_ID, "G_JTAG_PINS": 4,
    "G_TIMESTAMP_WIDTH": 16, "G_CONFIG_WIDTH": 16, "G_ERROR_WIDTH": 2,
    "G_FIFO_DEPTH_LOG2": 4,
}
STG_DEPTH, FIFO_DEPTH, ERR_MAX = 8, 16, 3

TLR, RTI, SDR, CDR, SHDR, E1DR, PDR, E2DR, UDR, SIR, CIR, SHIR, E1IR, PIR, E2IR, UIR = range(16)
NEXT = {TLR: (RTI, TLR), RTI: (RTI, SDR), SDR: (CDR, SIR), CDR: (SHDR, E1DR), SHDR: (SHDR, E1DR),
        E1DR: (PDR, UDR), PDR: (PDR, E2DR), E2DR: (SHDR, UDR), UDR: (RTI, SDR), SIR: (CIR, TLR),
        CIR: (SHIR, E1IR), SHIR: (SHIR, E1IR), E1IR: (PIR, UIR), PIR: (PIR, E2IR), E2IR: (SHIR, UIR),
        UIR: (RTI, SDR)}
T_TDI, T_TDO, T_TAP, T_EVENT = 0b001, 0b010, 0b011, 0b100
EV_DISABLED, EV_ENABLED, EV_TAP_RESET = 0x00, 0x03, 0x0C
EV_IR_BEGIN, EV_IR_END, EV_DR_BEGIN, EV_DR_END = 0x10, 0x20, 0x30, 0x40


def msg(mtype, ts, pl):
    return (DEV_ID << 27) | (mtype << 24) | ((ts & 0xFFFF) << 8) | (pl & 0xFF)


class Model:
    """jtag_datalogger, one call of step() per CLK rising edge, from the inputs of the cycle before it."""

    def __init__(self):
        self.reset()
        self.out = []
        self.max_parts = 0
        self.max_queue = 0
        self.collide_full = 0
        self.trace = []
        self.cycle = 0

    def reset(self):
        self.tck = [0, 0, 0]          # TckM, TckS, TckQ
        self.tms = [0, 0]
        self.tdi = [0, 0]
        self.tdo = [0, 0]
        self.en_q = 0
        self.tap = TLR
        self.bc = 0
        self.acc_i = 0
        self.acc_o = 0
        self.stg = deque()
        self.fifo = deque()
        self.err = 0

    def _count(self):
        self.err = min(ERR_MAX, self.err + 1)

    def step(self, pins, rst, ts, en, verbose, rdy):
        if rst:
            self.reset()
            return
        tck_rise = self.tck[1] == 1 and self.tck[2] == 0
        tms_s, tdi_s, tdo_s = self.tms[1], self.tdi[1], self.tdo[1]
        fifo_len = len(self.fifo)
        # push: one staged message into the FIFO
        if self.stg:
            w = self.stg.popleft()
            if fifo_len < FIFO_DEPTH:
                self.fifo.append(w)
            else:
                self._count()
        # capture
        parts = []
        if en != self.en_q:
            parts.append(msg(T_EVENT, ts, EV_ENABLED if en else EV_DISABLED))
        bc, acc_i, acc_o, full = self.bc, self.acc_i, self.acc_o, False
        if en and tck_rise:
            nxt = NEXT[self.tap][tms_s]
            if self.tap in (SHDR, SHIR):
                acc_i = (tdi_s << 7) | (acc_i >> 1)
                acc_o = (tdo_s << 7) | (acc_o >> 1)
                if bc == 7:
                    parts += [msg(T_TDI, ts, acc_i), msg(T_TDO, ts, acc_o)]
                    bc, full = 0, True
                else:
                    bc += 1
            if nxt == SHIR and self.tap == CIR:
                parts.append(msg(T_EVENT, ts, EV_IR_BEGIN)); bc = 0
            elif self.tap == SHIR and nxt == E1IR:
                if not full and bc != 0:
                    parts += [msg(T_TDI, ts, acc_i), msg(T_TDO, ts, acc_o)]
                parts.append(msg(T_EVENT, ts, EV_IR_END | bc)); bc = 0
            elif nxt == SHDR and self.tap == CDR:
                parts.append(msg(T_EVENT, ts, EV_DR_BEGIN)); bc = 0
            elif self.tap == SHDR and nxt == E1DR:
                if not full and bc != 0:
                    parts += [msg(T_TDI, ts, acc_i), msg(T_TDO, ts, acc_o)]
                parts.append(msg(T_EVENT, ts, EV_DR_END | bc)); bc = 0
            elif nxt == TLR and self.tap != TLR:
                parts.append(msg(T_EVENT, ts, EV_TAP_RESET))
            if verbose and nxt != self.tap:
                parts.append(msg(T_TAP, ts, nxt))
            self.tap = nxt
        self.bc, self.acc_i, self.acc_o = bc, acc_i, acc_o
        if en != self.en_q and full:
            self.collide_full += 1                           # an enable event and a full byte in one cycle
        self.max_parts = max(self.max_parts, len(parts))
        if en != self.en_q and tck_rise:
            self.trace.append((self.cycle, en, len(parts)))
        self.cycle += 1
        # append to the staging ring
        for p in parts:
            if len(self.stg) < STG_DEPTH:
                self.stg.append(p)
            else:
                self._count()
        self.max_queue = max(self.max_queue, len(self.stg))
        # read side (FIFO state before this edge)
        if fifo_len > 0 and rdy:
            self.out.append(self.fifo.popleft())
        # input registers
        self.tck = [pins & 1, self.tck[0], self.tck[1]]
        self.tms = [(pins >> 1) & 1, self.tms[0]]
        self.tdi = [(pins >> 2) & 1, self.tdi[0]]
        self.tdo = [(pins >> 3) & 1, self.tdo[0]]
        self.en_q = en


async def start(dut):
    """Clock, reset, a model-input monitor and an output collector; returns (model inputs, outputs)."""
    cocotb.start_soon(Clock(dut.CLK, PERIOD, units="ns").start())
    dut.RST.value = 1
    dut.JTAG_PINS.value = 0
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0
    dut.JTAG_MSG_RDY.value = 1
    rec, out = [], []

    async def monitor():
        while True:
            await RisingEdge(dut.CLK)
            await ReadOnly()
            if int(dut.RST.value) == 1:                      # the model resets; internal signals may be U here
                rec.append((0, 1, 0, 0, 0, 1))
                continue
            rec.append((int(dut.JTAG_PINS.value), 0, int(dut.TIMESTAMP.value),
                        int(dut.configEnable.value), int(dut.verboseTap.value), int(dut.JTAG_MSG_RDY.value)))

    async def collect():
        while True:
            await RisingEdge(dut.CLK)
            await ReadOnly()
            if int(dut.RST.value) == 1:                      # registers are uninitialised before the first reset edge
                continue
            if int(dut.JTAG_MSG_VLD.value) == 1 and int(dut.JTAG_MSG_RDY.value) == 1:
                out.append(int(dut.JTAG_MSG_OUT.value))

    async def count_ts():
        # written right after each rising edge, so the monitor's ReadOnly in the same timestep sees the value
        # the next edge uses (every input of this test changes only right after a rising edge)
        n = 0
        while True:
            await RisingEdge(dut.CLK)
            n = (n + 1) & 0xFFFF
            dut.TIMESTAMP.value = n

    cocotb.start_soon(monitor())
    cocotb.start_soon(collect())
    cocotb.start_soon(count_ts())
    await ClockCycles(dut.CLK, 5)
    dut.RST.value = 0
    return rec, out


def replay(rec):
    """Model output for the recorded inputs. The collector samples the word presented in the cycle after an
    edge; the model pops at the edge, from the same FIFO state, so both lists are in the same order."""
    m = Model()
    for r in rec:
        m.step(*r)
    return m


async def edge(dut, tms, tdi=0, low=2, high=2, cfg=None, tdo=0):
    dut.JTAG_PINS.value = (tdo << 3) | (tdi << 2) | (tms << 1)
    if cfg is not None:
        dut.CONFIG.value = cfg
    await ClockCycles(dut.CLK, low)
    dut.JTAG_PINS.value = (tdo << 3) | (tdi << 2) | (tms << 1) | 1
    await ClockCycles(dut.CLK, high)


def first_diff(a, b):
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return i, f"{x:#010x}", f"{y:#010x}"
    return min(len(a), len(b)), "len", f"{len(a)} vs {len(b)}"


async def pulse(dut, at, cfg_off, cfg_on, width=2):
    """CONFIG = cfg_off for *width* cycles starting *at* cycles from now, then cfg_on."""
    await ClockCycles(dut.CLK, at)
    dut.CONFIG.value = cfg_off
    await ClockCycles(dut.CLK, width)
    dut.CONFIG.value = cfg_on


async def to_shift_dr(dut, low=2, high=2):
    for _ in range(5):                                       # TAP reset, then Run-Test/Idle
        await edge(dut, 1, low=4, high=4)
    await edge(dut, 0, low=4, high=4)
    await edge(dut, 1, low=low, high=high)                   # Select-DR
    await edge(dut, 0, low=low, high=high)                   # Capture-DR
    await edge(dut, 0, low=low, high=high)                   # Shift-DR


@cocotb.test()
@requires("JTAG-REQ-2", "JTAG-REQ-9", "JTAG-REQ-11")
async def worst_case_verbose_bursts_with_enable_changes(dut):
    rec, out = await start(dut)
    dut.CONFIG.value = CFG_VERBOSE
    await ClockCycles(dut.CLK, 6)
    for phase, width in [(ph, w) for w in (2, 3) for ph in range(12)]:
        # each trial starts from a known TAP state: a disable that covers a TCK rise skips that rise, so the TAP
        # would otherwise drift away from the TMS sequence. In Shift-DR: one edge that shifts a bit, then
        # Exit1-DR (it shifts a second bit and emits TDI, TDO, dr_shift_end and tap_state on one edge). A disable
        # of 2 or 3 cycles starts at a swept phase of those 8 cycles, so for some (phase, width) its re-enable
        # lands on the Exit1 edge: an ENABLED event and four TAP messages appended in one cycle.
        await to_shift_dr(dut)
        p = cocotb.start_soon(pulse(dut, phase, CFG_VERBOSE_DIS, CFG_VERBOSE, width))
        await edge(dut, 0, tdi=1)                            # Shift-DR, one bit
        await edge(dut, 1, tdi=phase & 1)                    # Exit1-DR
        await p
        await edge(dut, 0); await edge(dut, 1); await edge(dut, 1)   # Pause, Exit2, Update
    dut.JTAG_PINS.value = 0
    await ClockCycles(dut.CLK, 80)
    m = replay(rec)
    err = int(dut.JTAG_ERRORS.value)
    dut._log.info(f"model: {len(m.out)} words, peak queue {m.max_queue}, peak append {m.max_parts}, drops {m.err}; "
                  f"event-and-rise cycles (cycle, en, parts): {m.trace}")
    assert len(m.out) > 60, f"harness: the model produced only {len(m.out)} messages"
    assert m.max_parts == 5, (
        f"positive control: no cycle appended five messages (max {m.max_parts}); the sweep missed the "
        f"enable-change-on-an-Exit1-edge case it exists for")
    assert out == m.out, (
        f"stream differs from the model at word {first_diff(out, m.out)}: {len(out)} observed, {len(m.out)} expected")
    assert m.err == 0 and err == 0, f"JTAG_ERRORS {err}, model {m.err}, at the documented rate (expected 0)"


@cocotb.test()
@requires("JTAG-REQ-2", "JTAG-REQ-3", "JTAG-REQ-11")
async def enable_change_on_a_full_byte_edge(dut):
    """An ENABLED event in the same cycle as the TCK edge that completes a byte: TDI 0xA5 and TDO 0x3C (distinct,
    so a swap shows) after the event, in order. Each trial from a TAP reset: eight bits shifted, the eighth on the
    Exit1-DR edge (TDI, TDO, dr_shift_end, tap_state); a disable of 2 or 3 cycles swept over the last two edges."""
    rec, out = await start(dut)
    dut.CONFIG.value = CFG_VERBOSE
    await ClockCycles(dut.CLK, 6)
    tdi_b, tdo_b = 0xA5, 0x3C
    for phase, width in [(ph, w) for w in (2, 3) for ph in range(8)]:
        await to_shift_dr(dut)
        for i in range(6):
            await edge(dut, 0, tdi=(tdi_b >> i) & 1, tdo=(tdo_b >> i) & 1)
        p = cocotb.start_soon(pulse(dut, phase, CFG_VERBOSE_DIS, CFG_VERBOSE, width))
        await edge(dut, 0, tdi=(tdi_b >> 6) & 1, tdo=(tdo_b >> 6) & 1)
        await edge(dut, 1, tdi=(tdi_b >> 7) & 1, tdo=(tdo_b >> 7) & 1)   # eighth bit, Exit1-DR
        await p
        await edge(dut, 1); await edge(dut, 0)               # Update, Run-Test/Idle
    dut.JTAG_PINS.value = 0
    await ClockCycles(dut.CLK, 80)
    m = replay(rec)
    err = int(dut.JTAG_ERRORS.value)
    dut._log.info(f"model: {len(m.out)} words, full-byte-and-event cycles {m.collide_full}, peak append {m.max_parts}")
    assert m.collide_full >= 1, "positive control: no enable event landed on a full-byte edge"
    assert any(((w >> 24) & 7) == T_TDI and (w & 0xFF) == tdi_b for w in m.out), "positive control: no full 0xA5 TDI word"
    assert out == m.out, (
        f"stream differs from the model at word {first_diff(out, m.out)}: {len(out)} observed, {len(m.out)} expected")
    assert m.err == 0 and err == 0, f"JTAG_ERRORS {err}, model {m.err} (expected 0)"


async def toggle_enable(dut, cycles):
    """CONFIG alternates disable / enable every cycle (config_control reloads on every change)."""
    for i in range(cycles):
        dut.CONFIG.value = CFG_VERBOSE_DIS if i % 2 == 0 else CFG_VERBOSE
        await ClockCycles(dut.CLK, 1)
    dut.CONFIG.value = CFG_VERBOSE


@cocotb.test()
@requires("JTAG-REQ-9")
async def staging_ring_overflow_is_counted(dut):
    rec, out = await start(dut)
    trials = []
    for w in (8, 12, 16, 20, 24, 32, 40):
        dut.RST.value = 1
        await ClockCycles(dut.CLK, 3)
        dut.RST.value = 0
        dut.CONFIG.value = CFG_VERBOSE
        await ClockCycles(dut.CLK, 6)
        await to_shift_dr(dut, low=1, high=1)
        # outside the documented rate: TCK every other cycle through Exit1/Pause/Exit2/Shift, the enable
        # toggled every cycle for w cycles
        t = cocotb.start_soon(toggle_enable(dut, w))
        for i in range(w // 8 + 2):
            await edge(dut, 1, tdi=1, low=1, high=1)         # Exit1-DR
            await edge(dut, 0, low=1, high=1)                # Pause-DR
            await edge(dut, 1, low=1, high=1)                # Exit2-DR
            await edge(dut, 0, tdi=1, low=1, high=1)         # Shift-DR
        await t
        dut.JTAG_PINS.value = 0
        await ClockCycles(dut.CLK, 40)
        trials.append((w, len(rec), int(dut.JTAG_ERRORS.value)))
    m = Model()
    done, got = 0, []
    for w, n, err in trials:
        for r in rec[done:n]:
            m.step(*r)
        done = n
        got.append((w, err, m.err, m.max_queue))
        m.max_queue = 0
    dut._log.info(f"trials (window, JTAG_ERRORS, model drops, model peak queue): {got}")
    exact = [g for g in got if 1 <= g[2] <= ERR_MAX - 1]
    assert exact, f"harness: no trial overflowed the ring 1..2 times, so no count is checked below saturation: {got}"
    assert all(g[1] == g[2] for g in got), f"JTAG_ERRORS differs from the model's staging-ring count: {got}"
    for r in rec[done:]:
        m.step(*r)
    assert out == m.out, (
        f"stream differs from the model at word {first_diff(out, m.out)}: {len(out)} observed, {len(m.out)} expected")


def main():
    if run_simulation is None:
        raise RuntimeError("run via `rr sim run test_jtag_reference_model`")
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
