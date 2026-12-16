# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""DS-T3.54: a per-clock ledger of one uart_datalogger edge FIFO (i_fifo_buffer) and its refusal pulse UART_EDGE_OVF.

Every clock, in ReadOnly after the rising edge, it samples the values the FIFO acts on at the NEXT rising edge:
WR_EN (fifoUartWrEn_r), FULL, RD_EN, EMPTY, RST_BUSY, the olo RAM write enable (i_fifo_buffer.i_fifo.RamWr), the
datalogger's refusal pulse port (UART_EDGE_OVF, registered edgeOvf_r) and the two write causes (edgeDetected, timeOutEdgeDetected).
Each sample is scored as pre-edge inputs, and the next sample's settled pulse is scored against it:

  effect      RamWr == WR_EN and not FULL and not RST_BUSY: the RAM write the FIFO really makes, which olo derives
              from its internal level, not from the wrapper's FULL output (masked to 0 during RST_BUSY), so a FULL
              that is not the refusal condition shows here;
  partition   every write is exactly one of accepted (RamWr), refused (FULL, counted) or dropped in RST_BUSY (not
              counted; stated in the register description);
  pulse       UART_EDGE_OVF after an edge == WR_EN and FULL before it: one CLK per refused entry. Asserted clock samples
              are counted, not rising edges of the pulse (back-to-back refusals keep it high).

Witness counters say which conditions a run reached, so a zero-count control can prove its stimulus got there:
full + write + accepted read, full + no write, a timeout-only write while full, a write during RST_BUSY, and a write
while the playback (i_uart_streamer, streamFull) stalls the reader on a non-empty FIFO.
"""
from __future__ import annotations

from cocotb.triggers import ReadOnly, RisingEdge


def _bit(sig) -> int:
    v = sig.value
    return int(v) if v.is_resolvable else 0


def _int(sig) -> int:
    v = sig.value
    return int(v) if v.is_resolvable else 0


class EdgeFifoLedger:
    def __init__(self, h, clk, name: str = "uart_datalogger"):
        """``h``: the uart_datalogger instance handle (the dut itself, or a handle deep inside a bench)."""
        self.h, self.clk, self.name = h, clk, name
        self.ramwr = h.i_fifo_buffer.i_fifo.RamWr
        self.running = False
        self.cycles = 0
        self.writes = 0
        self.accepted = 0
        self.refused = 0          # samples with WR_EN and FULL (refused at the next edge)
        self.busy_drops = 0       # samples with WR_EN during RST_BUSY (dropped, not counted)
        self.pulses = 0           # samples with UART_EDGE_OVF high
        self.reads = 0
        self.peak = 0
        self.full_cycles = 0
        self.w_full_wr_rd = 0     # full + write + accepted read in the same cycle
        self.w_full_no_wr = 0     # full + no write
        self.w_timeout_full = 0   # a timeout-only write while full
        self.w_wr_busy = 0        # a write during RST_BUSY
        self.w_stall_wr = 0       # a write while streamFull stalls the reader (no read) on a non-empty FIFO
        self._stream_full = getattr(h, "streamFull", None)
        self.pulse_mismatch = []  # (cycle, expected, seen)
        self.effect_mismatch = []  # (cycle, wr, full, busy, ramwr)
        self.first_refusal_cycle = None
        self.pulse_trace = []     # cycle index of every high pulse sample
        self._last_refused = 0

    def _sample(self):
        h = self.h
        return dict(wr=_bit(h.fifoUartWrEn_r), full=_bit(h.fifoUartFull), rd=_bit(h.fifoUartRdEn_r),
                    empty=_bit(h.fifoUartEmpty), busy=_bit(h.fifoUartRstBusy), ramwr=_bit(self.ramwr),
                    ovf=_bit(h.UART_EDGE_OVF), edge=_bit(h.edgeDetected), tout=_bit(h.timeOutEdgeDetected),
                    cnt=_int(h.fifoUartDataCnt),
                    sfull=_bit(self._stream_full) if self._stream_full is not None else 0)

    async def run(self):
        self.running = True
        prev = None
        while self.running:
            await RisingEdge(self.clk)
            await ReadOnly()
            s = self._sample()
            # pulse: the refusal decided at this edge (prev's WR_EN and FULL) is the pulse seen now
            self.pulses += s["ovf"]
            if s["ovf"]:
                self.pulse_trace.append(self.cycles)
            expected = (prev["wr"] & prev["full"]) if prev is not None else 0
            if s["ovf"] != expected and prev is not None and len(self.pulse_mismatch) < 20:
                self.pulse_mismatch.append((self.cycles, expected, s["ovf"]))
            # this sample's inputs act at the next edge
            wr, full, busy = s["wr"], s["full"], s["busy"]
            eff = wr & (1 - full) & (1 - busy)
            if s["ramwr"] != eff and len(self.effect_mismatch) < 20:
                self.effect_mismatch.append((self.cycles, wr, full, busy, s["ramwr"]))
            self.writes += wr
            self.accepted += s["ramwr"]
            self._last_refused = wr & full
            self.refused += self._last_refused
            if self._last_refused and self.first_refusal_cycle is None:
                self.first_refusal_cycle = self.cycles
            self.busy_drops += wr & busy
            self.reads += s["rd"] & (1 - s["empty"])
            self.full_cycles += full
            self.peak = max(self.peak, s["cnt"])
            if full and wr and s["rd"] and not s["empty"]:
                self.w_full_wr_rd += 1
            if full and not wr:
                self.w_full_no_wr += 1
            if wr and busy:
                self.w_wr_busy += 1
            if wr and s["sfull"] and not s["rd"] and not s["empty"]:
                self.w_stall_wr += 1
            # WR_EN in this sample was set at the last edge from the causes sampled before it (prev)
            if wr and full and prev is not None and prev["tout"] and not prev["edge"]:
                self.w_timeout_full += 1
            prev = s
            self.cycles += 1

    def stop(self):
        self.running = False

    def summary(self) -> str:
        return (f"{self.name}: cycles {self.cycles}, writes {self.writes} = accepted {self.accepted} + refused "
                f"{self.refused} + RST_BUSY drops {self.busy_drops}; pulses {self.pulses}; reads {self.reads}; peak "
                f"{self.peak}; FULL cycles {self.full_cycles}; witnesses full+wr+rd {self.w_full_wr_rd}, full+no wr "
                f"{self.w_full_no_wr}, timeout-only+full {self.w_timeout_full}, wr+busy {self.w_wr_busy}, wr while streamFull stalls "
                f"the reader {self.w_stall_wr}; first "
                f"refusal at cycle {self.first_refusal_cycle}")

    def assert_control(self):
        """The ledger's own correctness: the RAM effect agrees every clock and the writes partition exactly."""
        assert self.cycles > 0, f"{self.name}: ledger never sampled"
        assert not self.effect_mismatch, (
            f"{self.name}: RamWr disagrees with WR_EN and not FULL and not RST_BUSY at (cycle, wr, full, busy, ramwr) "
            f"{self.effect_mismatch[:5]}; the FIFO's FULL is not its refusal condition. {self.summary()}")
        assert self.writes == self.accepted + self.refused + self.busy_drops, (
            f"{self.name}: writes do not partition into accepted + refused + RST_BUSY drops. {self.summary()}")

    def assert_pulse(self):
        """UART_EDGE_OVF is high exactly one CLK per refused entry, on the clock after the refusal."""
        assert not self.pulse_mismatch, (
            f"{self.name}: refusal pulse wrong at (cycle, expected, seen) {self.pulse_mismatch[:5]}. {self.summary()}")
        # the last sample's refusal (if any) has not produced its pulse yet
        assert self.pulses == self.refused - self._last_refused, (
            f"{self.name}: {self.pulses} pulse samples for {self.refused} refused entries. {self.summary()}")
