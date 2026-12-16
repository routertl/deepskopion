# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""fifo_sync contract, first-word fall-through build (G_FIFO_FWFT=1): FIFO-REQ-1, 3, 4, 5, 6, 7.

Contract: hw/rtl/fifo/requirements.yml. DUT: hw/rtl/fifo/fifo_sync.vhd around the open-logic olo_base_fifo_sync.
Generics: G_FIFO_DEPTH=4 (16 words), G_FULL_SLACK=3, G_EMPTY_SLACK=2. Inputs are driven on the falling edge of CLK
and outputs are sampled in the ReadOnly phase after a rising edge, so every check sees settled values.
Expected values come from the contract and the generics, never from the DUT.

Run (ROUTERTL-001):  rr sim run --ip hw/rtl/fifo test_fifo_sync_contract
Under --ip main() is not run; the generics come from hw/rtl/fifo/ip.yml build.simulation.tests. Every test checks
the elaborated generics first.
"""

import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

import routertl_core as _rrc

sys.path.insert(0, str(Path(_rrc.__file__).resolve().parents[1] / "sim" / "cocotb"))
from engine.simulation import run_simulation  # noqa: E402
from sdk.cocotb_helpers import requires  # noqa: E402

DEPTH_BITS = 4
WORDS_MAX = 2 ** DEPTH_BITS          # 16
FULL_SLACK = 3
EMPTY_SLACK = 2


def check_build(dut):
    """Harness precondition: the DUT was elaborated with this file's generics."""
    build = (int(dut.G_FIFO_DEPTH.value), int(dut.G_FIFO_FWFT.value), int(dut.G_FULL_SLACK.value),
             int(dut.G_EMPTY_SLACK.value))
    assert build == (DEPTH_BITS, 1, FULL_SLACK, EMPTY_SLACK), (
        f"harness: DUT elaborated with (G_FIFO_DEPTH, G_FIFO_FWFT, G_FULL_SLACK, G_EMPTY_SLACK)={build}, "
        f"this test needs {(DEPTH_BITS, 1, FULL_SLACK, EMPTY_SLACK)}; see build.simulation.tests in hw/rtl/fifo/ip.yml")


async def edge(dut):
    """One rising edge of CLK, then the settled values of that edge."""
    await RisingEdge(dut.CLK)
    await ReadOnly()


async def start(dut):
    """Clock, a 3-cycle reset and its release; returns once RST_BUSY has fallen."""
    cocotb.start_soon(Clock(dut.CLK, 10, units="ns").start())
    dut.RST.value = 1
    dut.WR_EN.value = 0
    dut.RD_EN.value = 0
    dut.DIN.value = 0
    for _ in range(3):
        await FallingEdge(dut.CLK)
    dut.RST.value = 0
    for _ in range(10):
        await edge(dut)
        if int(dut.RST_BUSY.value) == 0:
            break
    assert int(dut.RST_BUSY.value) == 0, "harness: RST_BUSY never fell after reset"
    await FallingEdge(dut.CLK)


async def write(dut, word):
    """Drive one write on the next rising edge (inputs set at the falling edge before it)."""
    dut.DIN.value = word
    dut.WR_EN.value = 1
    await edge(dut)
    await FallingEdge(dut.CLK)
    dut.WR_EN.value = 0


async def read(dut):
    """Drive one read on the next rising edge."""
    dut.RD_EN.value = 1
    await edge(dut)
    await FallingEdge(dut.CLK)
    dut.RD_EN.value = 0


async def idle(dut, n=3):
    for _ in range(n):
        await edge(dut)
    await FallingEdge(dut.CLK)


@cocotb.test()
@requires("FIFO-REQ-1")
async def fwft_shows_oldest_word_and_reads_in_order(dut):
    check_build(dut)
    await start(dut)
    words = [0xA0000000 + i for i in range(8)]
    for w in words:
        await write(dut, w)
    await idle(dut)
    await ReadOnly()
    assert int(dut.EMPTY.value) == 0, "positive control: 8 words written, EMPTY still 1"
    await FallingEdge(dut.CLK)
    got = []
    for _ in words:
        await ReadOnly()
        got.append(int(dut.DOUT.value))       # FWFT: the oldest word is on DOUT before the read
        await FallingEdge(dut.CLK)
        await read(dut)
        await idle(dut, 1)
    assert got == words, f"FWFT order or head word wrong: {[hex(g) for g in got]}, expected {[hex(w) for w in words]}"


@cocotb.test()
@requires("FIFO-REQ-3")
async def reset_busy_lasts_four_edges_and_holds_status(dut):
    check_build(dut)
    cocotb.start_soon(Clock(dut.CLK, 10, units="ns").start())
    dut.WR_EN.value = 0
    dut.RD_EN.value = 0
    dut.DIN.value = 0
    dut.RST.value = 1
    for _ in range(3):
        await edge(dut)
        assert int(dut.RST_BUSY.value) == 1, "RST_BUSY=0 while RST=1"
    await FallingEdge(dut.CLK)
    dut.RST.value = 0
    edges = 0
    while True:
        await edge(dut)
        edges += 1
        if int(dut.RST_BUSY.value) == 0:
            break
        status = (int(dut.FULL.value), int(dut.EMPTY.value), int(dut.PROG_FULL.value), int(dut.PROG_EMPTY.value),
                  int(dut.DATA_CNT.value))
        assert status == (0, 1, 0, 1, 0), f"status while RST_BUSY=1 is (FULL,EMPTY,PROG_FULL,PROG_EMPTY,DATA_CNT)={status}"
        assert edges < 10, "RST_BUSY never fell"
    assert edges == 4, f"RST_BUSY fell on edge {edges} after RST fell, expected the 4th"
    # positive control: the status outputs are live after reset-busy
    await FallingEdge(dut.CLK)
    await write(dut, 0x1234)
    await idle(dut)
    await ReadOnly()
    assert int(dut.EMPTY.value) == 0 and int(dut.DATA_CNT.value) == 1, "positive control: a write after reset-busy was not stored"


@cocotb.test()
@requires("FIFO-REQ-3")
async def reset_on_a_full_fifo_holds_status_before_the_next_edge(dut):
    check_build(dut)
    await start(dut)
    for n in range(WORDS_MAX):
        await write(dut, 0xF0000000 + n)
    await idle(dut)
    await ReadOnly()
    status = (int(dut.FULL.value), int(dut.EMPTY.value), int(dut.PROG_FULL.value), int(dut.PROG_EMPTY.value),
              int(dut.DATA_CNT.value))
    assert status == (1, 0, 1, 0, WORDS_MAX), f"positive control: status of a full FIFO is {status}"
    await FallingEdge(dut.CLK)
    dut.RST.value = 1                            # mid-cycle, half a period before the next rising edge
    await Timer(1, units="ns")
    await ReadOnly()
    status = (int(dut.RST_BUSY.value), int(dut.FULL.value), int(dut.EMPTY.value), int(dut.PROG_FULL.value),
              int(dut.PROG_EMPTY.value), int(dut.DATA_CNT.value))
    assert status == (1, 0, 1, 0, 1, 0), (
        f"1 ns after RST rose on a full FIFO, before any edge: (RST_BUSY,FULL,EMPTY,PROG_FULL,PROG_EMPTY,DATA_CNT)={status},"
        f" expected (1, 0, 1, 0, 1, 0)")
    # hold RST across a rising edge, release it, wait for RST_BUSY: no word of the full FIFO survives
    await edge(dut)
    await FallingEdge(dut.CLK)
    dut.RST.value = 0
    for _ in range(10):
        await edge(dut)
        if int(dut.RST_BUSY.value) == 0:
            break
    assert int(dut.RST_BUSY.value) == 0, "harness: RST_BUSY never fell"
    await FallingEdge(dut.CLK)
    await idle(dut)
    await ReadOnly()
    status = (int(dut.EMPTY.value), int(dut.DATA_CNT.value), int(dut.FULL.value))
    assert status == (1, 0, 0), f"after a sampled reset of a full FIFO: (EMPTY,DATA_CNT,FULL)={status}, expected (1, 0, 0)"
    await FallingEdge(dut.CLK)
    await write(dut, 0x0F0E5A1E)                 # positive control: a fresh word is stored and is the head
    await idle(dut)
    await ReadOnly()
    assert (int(dut.DATA_CNT.value), int(dut.DOUT.value)) == (1, 0x0F0E5A1E), (
        f"fresh word after the reset: DATA_CNT={int(dut.DATA_CNT.value)} DOUT={int(dut.DOUT.value):#x}")


@cocotb.test()
@requires("FIFO-REQ-3")
async def a_reset_pulse_between_rising_edges_masks_status_only_while_high(dut):
    """DS-P3.479 part 2: RST_BUSY still asserts at once (no edge needed), but a pulse that covers no rising edge
    starts no four-edge window, clears nothing and gates no request after RST falls. Starts from a FULL FIFO so the
    FULL and PROG_FULL masks, the FWFT DOUT mask and the head word are all observable."""
    check_build(dut)
    await start(dut)
    words = [0xB0000000 + i for i in range(WORDS_MAX)]
    for w in words:
        await write(dut, w)
    await idle(dut)
    await ReadOnly()
    before = (int(dut.RST_BUSY.value), int(dut.FULL.value), int(dut.EMPTY.value), int(dut.PROG_FULL.value),
              int(dut.PROG_EMPTY.value), int(dut.DATA_CNT.value), int(dut.DOUT.value))
    assert before == (0, 1, 0, 1, 0, WORDS_MAX, words[0]), f"positive control, full FIFO: {before}"
    await FallingEdge(dut.CLK)
    dut.RST.value = 1                            # mid-cycle: rises and falls again before the next rising edge
    await Timer(1, units="ns")
    await ReadOnly()
    high = (int(dut.RST_BUSY.value), int(dut.FULL.value), int(dut.EMPTY.value), int(dut.PROG_FULL.value),
            int(dut.PROG_EMPTY.value), int(dut.DATA_CNT.value), int(dut.DOUT.value))
    assert high == (1, 0, 1, 0, 1, 0, 0), (
        f"RST high, before any edge: (RST_BUSY,FULL,EMPTY,PROG_FULL,PROG_EMPTY,DATA_CNT,DOUT)={high}, expected "
        f"(1, 0, 1, 0, 1, 0, 0)")
    await Timer(1, units="ns")
    dut.RST.value = 0
    await Timer(1, units="ns")
    await ReadOnly()
    low = (int(dut.RST_BUSY.value), int(dut.FULL.value), int(dut.EMPTY.value), int(dut.PROG_FULL.value),
           int(dut.PROG_EMPTY.value), int(dut.DATA_CNT.value), int(dut.DOUT.value))
    assert low == before, f"RST low again, still no edge: {low}, expected the status before the pulse {before}"
    await Timer(1, units="ns")                   # leave ReadOnly; a read request is up before the first rising edge
    dut.RD_EN.value = 1
    await RisingEdge(dut.CLK)
    await ReadOnly()
    first = (int(dut.RST_BUSY.value), int(dut.DATA_CNT.value))
    assert first == (0, WORDS_MAX), f"first edge after the pulse (the read is sampled on it): {first}"
    await FallingEdge(dut.CLK)
    dut.RD_EN.value = 0
    await edge(dut)
    after = (int(dut.RST_BUSY.value), int(dut.DATA_CNT.value), int(dut.DOUT.value))
    assert after == (0, WORDS_MAX - 1, words[1]), (
        f"the read on the first edge after the pulse was not accepted: (RST_BUSY,DATA_CNT,DOUT)={after}, expected "
        f"(0, {WORDS_MAX - 1}, {words[1]:#x})")
    await FallingEdge(dut.CLK)
    got = [words[0]]
    for _ in words[1:]:
        await ReadOnly()
        got.append(int(dut.DOUT.value))
        await FallingEdge(dut.CLK)
        await read(dut)
        await idle(dut, 1)
    assert got == words, f"the pulse cleared or reordered the FIFO: {[hex(g) for g in got]}"
    await ReadOnly()
    end = (int(dut.EMPTY.value), int(dut.DATA_CNT.value))
    assert end == (1, 0), f"after draining all {WORDS_MAX} words: (EMPTY,DATA_CNT)={end}, expected (1, 0)"


@cocotb.test()
@requires("FIFO-REQ-3")
async def a_reset_pulse_inside_the_busy_window_does_not_reload_it(dut):
    """DS-P3.479 part 2: a pulse of RST that covers no rising edge, inside the four-edge window of a sampled reset,
    leaves RST_BUSY falling on the original fourth edge after RST fell."""
    check_build(dut)
    await start(dut)
    await FallingEdge(dut.CLK)
    dut.RST.value = 1
    await edge(dut)                              # RST sampled: the window is armed
    await FallingEdge(dut.CLK)
    dut.RST.value = 0
    busy = []
    for n in range(1, 5):
        await edge(dut)
        busy.append(int(dut.RST_BUSY.value))
        await FallingEdge(dut.CLK)
        if n == 2:                               # mid-cycle after the 2nd edge: a pulse that covers no rising edge
            dut.RST.value = 1
            await Timer(1, units="ns")
            dut.RST.value = 0
    assert busy == [1, 1, 1, 0], f"RST_BUSY on the 1st..4th edge after RST fell: {busy}, expected [1, 1, 1, 0]"


@cocotb.test()
@requires("FIFO-REQ-4")
async def requests_during_reset_busy_are_ignored(dut):
    check_build(dut)
    cocotb.start_soon(Clock(dut.CLK, 10, units="ns").start())
    dut.RD_EN.value = 0
    dut.RST.value = 1
    dut.DIN.value = 0xBADBAD
    dut.WR_EN.value = 1                          # write requested through reset and reset-busy
    for _ in range(3):
        await FallingEdge(dut.CLK)
    dut.RST.value = 0
    busy_edges = 0
    while True:
        await edge(dut)
        if int(dut.RST_BUSY.value) == 0:
            break
        busy_edges += 1
        assert busy_edges < 10, "RST_BUSY never fell"
    await FallingEdge(dut.CLK)
    dut.WR_EN.value = 0                          # stop before the first edge with RST_BUSY=0
    assert busy_edges >= 3, f"positive control: only {busy_edges} reset-busy edges had WR_EN=1"
    await idle(dut)
    await ReadOnly()
    assert int(dut.EMPTY.value) == 1 and int(dut.DATA_CNT.value) == 0, (
        f"a write during reset-busy was stored: EMPTY={dut.EMPTY.value} DATA_CNT={int(dut.DATA_CNT.value)}")
    # positive control: the same write after reset-busy is stored
    await FallingEdge(dut.CLK)
    await write(dut, 0x5678)
    await idle(dut)
    await ReadOnly()
    assert int(dut.DATA_CNT.value) == 1, "positive control: a write after reset-busy was not stored"


@cocotb.test()
@requires("FIFO-REQ-5")
async def data_count_and_flags_follow_the_fill_level(dut):
    check_build(dut)
    await start(dut)
    for n in range(1, WORDS_MAX + 1):
        await write(dut, n)
        await idle(dut)
        await ReadOnly()
        got = (int(dut.DATA_CNT.value), int(dut.FULL.value), int(dut.PROG_FULL.value), int(dut.PROG_EMPTY.value))
        want = (n, int(n == WORDS_MAX), int(n >= WORDS_MAX - FULL_SLACK), int(n <= EMPTY_SLACK))
        assert got == want, f"{n} words stored: (DATA_CNT,FULL,PROG_FULL,PROG_EMPTY)={got}, expected {want}"
        await FallingEdge(dut.CLK)


def expected_status(w, r):
    """(DATA_CNT, FULL, PROG_FULL, EMPTY, PROG_EMPTY) for write-side count w and read-side count r (FIFO-REQ-5)."""
    return (w, int(w == WORDS_MAX), int(w >= WORDS_MAX - FULL_SLACK), int(r == 0), int(r <= EMPTY_SLACK))


def status(dut):
    return (int(dut.DATA_CNT.value), int(dut.FULL.value), int(dut.PROG_FULL.value), int(dut.EMPTY.value),
            int(dut.PROG_EMPTY.value))


@cocotb.test()
@requires("FIFO-REQ-5")
async def status_sides_move_one_edge_apart(dut):
    """Every flag on the edge that accepts a request (the two counts differ) and on the next edge, full fill and drain."""
    check_build(dut)
    await start(dut)
    for n in range(1, WORDS_MAX + 1):           # write n: W rises on its edge, R one edge later
        dut.DIN.value = 0x0BAD0000 + n
        dut.WR_EN.value = 1
        await edge(dut)
        assert status(dut) == expected_status(n, n - 1), (
            f"edge of write {n}: (DATA_CNT,FULL,PROG_FULL,EMPTY,PROG_EMPTY)={status(dut)}, expected {expected_status(n, n - 1)}")
        await FallingEdge(dut.CLK)
        dut.WR_EN.value = 0
        await edge(dut)
        assert status(dut) == expected_status(n, n), (
            f"edge after write {n}: (DATA_CNT,FULL,PROG_FULL,EMPTY,PROG_EMPTY)={status(dut)}, expected {expected_status(n, n)}")
        await FallingEdge(dut.CLK)
    for n in range(WORDS_MAX - 1, -1, -1):       # read down to n words: R falls on its edge, W one edge later
        dut.RD_EN.value = 1
        await edge(dut)
        assert status(dut) == expected_status(n + 1, n), (
            f"edge of the read to {n}: (DATA_CNT,FULL,PROG_FULL,EMPTY,PROG_EMPTY)={status(dut)}, expected {expected_status(n + 1, n)}")
        await FallingEdge(dut.CLK)
        dut.RD_EN.value = 0
        await edge(dut)
        assert status(dut) == expected_status(n, n), (
            f"edge after the read to {n}: (DATA_CNT,FULL,PROG_FULL,EMPTY,PROG_EMPTY)={status(dut)}, expected {expected_status(n, n)}")
        await FallingEdge(dut.CLK)


# (WR_EN, RD_EN) per clock: simultaneous and alternating traffic through empty and full, so both FIFO-REQ-5
# cancellation terms occur (a write on the edge after a read, a read on the edge after a write).
MIXED_TRAFFIC = ([(1, 0)] * 3 + [(1, 1)] * 6 + [(0, 1)] * 2 + [(1, 0)] * 14 + [(1, 1)] * 4 + [(1, 0)] * 3
                 + [(0, 1), (1, 0)] * 4 + [(0, 1)] * 20 + [(1, 1)] * 3 + [(1, 0), (0, 1)] * 3)


@cocotb.test()
@requires("FIFO-REQ-5")
async def mixed_traffic_counts_net_per_edge(dut):
    """Model of the FIFO-REQ-5 update rule against the DUT on every edge of simultaneous read and write traffic."""
    check_build(dut)
    await start(dut)
    w = r = 0
    w_prev = r_prev = 0                          # accepted on the previous edge
    stored, n_written = [], 0
    cancel_w = cancel_r = saw_full = saw_empty_read = 0
    for k, (wr, rd) in enumerate(MIXED_TRAFFIC):
        w_acc = int(wr == 1 and w < WORDS_MAX)
        r_acc = int(rd == 1 and r > 0)
        saw_full |= int(wr == 1 and w == WORDS_MAX)
        saw_empty_read |= int(rd == 1 and r == 0)
        head = int(dut.DOUT.value) if r_acc else None   # FWFT head, defined only while a read is accepted
        dut.DIN.value = 0x7A000000 + n_written
        dut.WR_EN.value = wr
        dut.RD_EN.value = rd
        await edge(dut)
        cancel_w += int(w_acc and r_prev)
        cancel_r += int(r_acc and w_prev)
        if w_acc:
            stored.append(0x7A000000 + n_written)
        if wr:
            n_written += 1
        if r_acc:
            want = stored.pop(0)
            assert head == want, f"clock {k}: read removed {head:#x}, expected {want:#x}"
        w, r = w + w_acc - r_prev, r - r_acc + w_prev
        w_prev, r_prev = w_acc, r_acc
        assert status(dut) == expected_status(w, r), (
            f"clock {k} (WR_EN,RD_EN)={(wr, rd)}: (DATA_CNT,FULL,PROG_FULL,EMPTY,PROG_EMPTY)={status(dut)}, "
            f"expected {expected_status(w, r)}")
        await FallingEdge(dut.CLK)
    dut.WR_EN.value = 0
    dut.RD_EN.value = 0
    assert cancel_w > 0 and cancel_r > 0 and saw_full and saw_empty_read, (
        f"harness: traffic did not reach every case (W cancels {cancel_w}, R cancels {cancel_r}, "
        f"write at full {saw_full}, read at empty {saw_empty_read})")


@cocotb.test()
@requires("FIFO-REQ-6")
async def write_on_the_edge_after_a_read_from_full_is_not_stored(dut):
    check_build(dut)
    await start(dut)
    words = [0xD0000000 + i for i in range(WORDS_MAX)]
    for w in words:
        await write(dut, w)
    await idle(dut)
    dut.RD_EN.value = 1                          # read accepted from full
    await edge(dut)
    assert int(dut.FULL.value) == 1, "positive control: FULL fell on the edge of the read, the write below would not meet FULL=1"
    await FallingEdge(dut.CLK)
    dut.RD_EN.value = 0
    dut.DIN.value = 0xBADC0DE5
    dut.WR_EN.value = 1                          # write sampled while FULL=1
    await edge(dut)
    assert int(dut.DATA_CNT.value) == WORDS_MAX - 1, (
        f"DATA_CNT {int(dut.DATA_CNT.value)} on the edge of a write while FULL=1 after a read, expected {WORDS_MAX - 1}")
    await FallingEdge(dut.CLK)
    dut.WR_EN.value = 0
    await idle(dut)
    await ReadOnly()
    assert int(dut.DATA_CNT.value) == WORDS_MAX - 1, f"the write while FULL=1 was stored: DATA_CNT={int(dut.DATA_CNT.value)}"
    await FallingEdge(dut.CLK)
    got = []
    for _ in range(WORDS_MAX - 1):
        await ReadOnly()
        got.append(int(dut.DOUT.value))
        await FallingEdge(dut.CLK)
        await read(dut)
        await idle(dut, 1)
    await ReadOnly()
    assert got == words[1:], f"words after the rejected write: {[hex(g) for g in got]}"
    assert int(dut.EMPTY.value) == 1, "the write while FULL=1 was stored after the remaining words"


@cocotb.test()
@requires("FIFO-REQ-7")
async def read_on_the_edge_after_a_first_write_removes_nothing(dut):
    check_build(dut)
    await start(dut)
    dut.DIN.value = 0x5EED0001
    dut.WR_EN.value = 1                          # first write accepted
    await edge(dut)
    assert int(dut.EMPTY.value) == 1, "positive control: EMPTY fell on the edge of the first write, the read below would not meet EMPTY=1"
    await FallingEdge(dut.CLK)
    dut.WR_EN.value = 0
    dut.RD_EN.value = 1                          # read sampled while EMPTY=1
    await edge(dut)
    assert int(dut.DATA_CNT.value) == 1, f"DATA_CNT {int(dut.DATA_CNT.value)} on the edge of a read while EMPTY=1 after a write, expected 1"
    await FallingEdge(dut.CLK)
    dut.RD_EN.value = 0
    await idle(dut)
    await ReadOnly()
    assert (int(dut.DATA_CNT.value), int(dut.EMPTY.value), int(dut.DOUT.value)) == (1, 0, 0x5EED0001), (
        f"after a read while EMPTY=1: DATA_CNT={int(dut.DATA_CNT.value)} EMPTY={int(dut.EMPTY.value)} DOUT={int(dut.DOUT.value):#x}")


@cocotb.test()
@requires("FIFO-REQ-6")
async def write_while_full_is_not_stored(dut):
    check_build(dut)
    await start(dut)
    words = [0xC0000000 + i for i in range(WORDS_MAX)]
    for w in words:
        await write(dut, w)
    await idle(dut)
    await ReadOnly()
    assert int(dut.FULL.value) == 1 and int(dut.DATA_CNT.value) == WORDS_MAX, "positive control: FIFO not full after 16 writes"
    await FallingEdge(dut.CLK)
    await write(dut, 0xDEADDEAD)                 # write while FULL=1
    await idle(dut)
    await ReadOnly()
    assert int(dut.DATA_CNT.value) == WORDS_MAX, f"write while full changed DATA_CNT to {int(dut.DATA_CNT.value)}"
    await FallingEdge(dut.CLK)
    got = []
    for _ in range(WORDS_MAX):
        await ReadOnly()
        got.append(int(dut.DOUT.value))
        await FallingEdge(dut.CLK)
        await read(dut)
        await idle(dut, 1)
    await ReadOnly()
    assert got == words, f"words after a write while full: {[hex(g) for g in got]}"
    assert int(dut.EMPTY.value) == 1, "the write while full was stored after the 16 words"


@cocotb.test()
@requires("FIFO-REQ-7")
async def read_while_empty_changes_nothing(dut):
    check_build(dut)
    await start(dut)
    dut.RD_EN.value = 1                          # reads while EMPTY=1
    for _ in range(5):
        await edge(dut)
        assert int(dut.EMPTY.value) == 1 and int(dut.DATA_CNT.value) == 0, (
            f"read while empty changed status: EMPTY={dut.EMPTY.value} DATA_CNT={int(dut.DATA_CNT.value)}")
    await FallingEdge(dut.CLK)
    dut.RD_EN.value = 0
    await write(dut, 0x0F0F0F0F)
    await write(dut, 0x1E1E1E1E)
    await idle(dut)
    await ReadOnly()
    assert int(dut.DATA_CNT.value) == 2, f"DATA_CNT {int(dut.DATA_CNT.value)} after 2 writes that followed reads while empty"
    assert int(dut.DOUT.value) == 0x0F0F0F0F, f"head word {int(dut.DOUT.value):#x}, expected the first word written"


def main():
    run_simulation(
        top_level="fifo_sync",
        module="test_fifo_sync_contract",
        generics={"G_FIFO_DEPTH": DEPTH_BITS, "G_FIFO_WIDTH": 32, "G_FIFO_FWFT": 1,
                  "G_FULL_SLACK": FULL_SLACK, "G_EMPTY_SLACK": EMPTY_SLACK},
        waves=False,
    )


if __name__ == "__main__":
    main()
