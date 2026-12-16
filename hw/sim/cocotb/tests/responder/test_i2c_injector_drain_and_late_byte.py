# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
test_i2c_injector_drain_and_late_byte: i2c_injector / i2c_slave defects traced in the
source (DS-T3.46), one test each, red before their fix.

1. I2C-INJ-REQ-5: CONTROL[9] empties the TX FIFO within 2 clk_sys cycles. The
   drain starts two edges after CONTROL[9] (i2c_injector.vhd:190-191, :203-204)
   and pops one word per clock (:297), so 4 queued bytes take longer.
2. I2C-INJ-REQ-5: a DATAIN write that lands while a drain is still running (drain_busy) is kept
   (the i2c_injector source comment: concurrent writes land normally). drainMode_r
   clears only on an edge with the FIFO empty (:205-206), so such a write is
   drained too.
3. I2C-INJ-REQ-6: a byte pushed while a master read that found the FIFO empty is under way is
   kept and read intact by the next read; the empty read returns the released
   0xFF. Observed at d6b2ff62: the slave switches to the late byte one bit into
   the read (0xA7 read as 0xD3) and the byte is consumed. (The source trace in the
   ticket predicted the byte being sent twice; the simulation shows this instead.)

Added for T5 rv-bc8c348b2c (DS-T3.46):
4. I2C-INJ-REQ-6: the master ACKs the 0xFF fallback byte and reads on; the byte pushed during
   it is the next byte of the same read, STATUS[slave_error] is set, the FIFO ends empty.
5. I2C-INJ-REQ-5: a drain pulsed while SCL is still high after the address ACK wins over the
   queued byte: the byte is not sent.
6. I2C-INJ-REQ-5: a DATAIN write in the FIFO's four-clock reset-busy window (not stored by
   fifo_sync) is not counted, so a later drain ends and keeps the next byte.
Added for T5 rv-6390abdfe6:
7. I2C-INJ-REQ-4/5: a DATAIN write 0..4 clocks after the drain-start edge of a full FIFO is kept.
8. I2C-INJ-REQ-6: a STOP inside the 0xFF fallback byte is seen; the next read is ACKed at once.
Added for T5 rv-2b01b69a37:
11. I2C-INJ-REQ-6: the byte is decided at the slave's detected SCL edge, not the pin edge; a strobe sweep across it.
Added for T5 rv-fc311873a5:
9. I2C-INJ-REQ-5: from the drain-start edge STATUS counts only writes strobed on or after it, edge by edge, also
   with a write on that edge into a full FIFO; a write strobed one edge earlier is drained.
10. I2C-INJ-REQ-6 (and DS-T3.49): after a whole NACKed 0xFF fallback byte and STOP, a read that starts within one
   SCL period of the STOP (the driver's normal cadence, and 20 clock edges) is ACKed and returns the byte pushed
   during the fallback byte.

Harness copied from test_i2c_injector.py (same tb_i2c_injector wrapper, same
generics); expected values are hard-coded. Each test checks its own positive
control before its claim.

Run: rr sim run test_i2c_injector_drain_and_late_byte --queue --wait
"""
import sys
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, RisingEdge, ReadOnly, FallingEdge, Timer, Edge
from cocotb.utils import get_sim_time

import routertl_core as _rrc
sys.path.insert(0, str(Path(_rrc.__file__).resolve().parents[1] / "sim" / "cocotb"))

_ds_root = Path(__file__).resolve().parents[5]
_vip_parent = _ds_root / "hw" / "sim"
if str(_vip_parent) not in sys.path:
    sys.path.insert(0, str(_vip_parent))

from sdk.cocotb_helpers import requires  # noqa: E402
from rr_cocotb_tb.env import TbEnv  # noqa: E402
from rr_cocotb_tb.drivers.i2c_master import I2cMasterDriver, I2cTiming  # noqa: E402

GENERICS = {"G_FIFO_DEPTH": 4, "G_CLK_FREQ_HZ": 100_000}
SLAVE_ADDR = 0x50
CTRL_FIFO_RESET = 1 << 9
REQ5_MAX_CYCLES = 2
FSM_WAIT_START, FSM_SEND_DATA = 1, 5   # t_fsm_i2c positions (i2c_slave.vhd:122-123)


def make_control(enable=True, addr=SLAVE_ADDR):
    return (int(enable) & 0x1) | ((addr & 0x7F) << 1)


class Tb:
    def __init__(self, dut):
        self.dut = dut
        self.env = TbEnv(dut, clk="CLK", rst="RST", period_ns=10)
        self.i2c = I2cMasterDriver(self.env, sda=dut.M_SDA_OUT, sda_in=dut.M_SDA_IN, scl=dut.M_SCL,
                                   timing=I2cTiming(period_ns=10_000))

    async def setup(self):
        await self.env.start_clock()
        self.dut.ENABLE.value = 0
        self.dut.CONTROL.value = 0
        self.dut.DATAIN.value = 0
        self.dut.DATAIN_VLD.value = 0
        self.dut.M_SDA_OUT.value = 1
        self.dut.M_SCL.value = 1
        await self.env.reset(cycles=5)
        await self.i2c.initialize()
        self.dut.CONTROL.value = make_control()
        self.dut.ENABLE.value = 1
        await ClockCycles(self.env.clk, 4)

    async def push_byte(self, byte):
        self.dut.DATAIN.value = byte & 0xFF
        self.dut.DATAIN_VLD.value = 1
        await ClockCycles(self.env.clk, 1)
        self.dut.DATAIN_VLD.value = 0
        await ClockCycles(self.env.clk, 1)

    def fifo_empty(self):
        return self.dut.STATUS.value.integer & 0x1

    def fifo_count(self):
        return (self.dut.STATUS.value.integer >> 3) & ((1 << (GENERICS["G_FIFO_DEPTH"] + 1)) - 1)

    def slave_error(self):
        return (self.dut.STATUS.value.integer >> 2) & 0x1

    def slave_fsm(self):
        """The slave FSM state, from its DBG port [19:16] (t_fsm_i2c position)."""
        return (self.dut.i_injector.i_slave.DBG.value.integer >> 16) & 0xF

    def drain_busy(self):
        return (self.dut.STATUS.value.integer >> 15) & 0x1

    async def read(self, n):
        await self.i2c.start()
        ack = await self.i2c.write_byte((SLAVE_ADDR << 1) | 1)
        assert ack, "positive control: slave did not ACK its address"
        got = [await self.i2c.read_byte(send_ack=(i < n - 1)) for i in range(n)]
        await self.i2c.stop()
        return got


@cocotb.test()
@requires("I2C-INJ-REQ-5")
async def drain_empties_the_fifo_within_two_cycles(dut):
    tb = Tb(dut)
    await tb.setup()
    for b in (0x11, 0x22, 0x33, 0x44):
        await tb.push_byte(b)
    await ClockCycles(tb.env.clk, 4)
    assert tb.fifo_count() == 4, f"positive control: count {tb.fifo_count()} after 4 pushes"
    await FallingEdge(tb.env.clk)
    prev = dut.CONTROL.value.integer
    dut.CONTROL.value = prev | CTRL_FIFO_RESET      # sampled on the next rising edge
    cycles = None
    for k in range(1, 40):
        await RisingEdge(tb.env.clk)
        await ReadOnly()
        if tb.fifo_empty() == 1 and tb.fifo_count() == 0:
            cycles = k
            break
        await FallingEdge(tb.env.clk)
        if k == 2:
            dut.CONTROL.value = prev
    assert cycles is not None, "drain never emptied the FIFO within 40 cycles"
    assert cycles <= REQ5_MAX_CYCLES, (
        f"4 queued bytes: FIFO empty and count 0 after {cycles} clk_sys cycles from CONTROL[9], "
        f"I2C-INJ-REQ-5 allows {REQ5_MAX_CYCLES}")


@cocotb.test()
@requires("I2C-INJ-REQ-5")
async def write_during_a_drain_is_kept(dut):
    tb = Tb(dut)
    await tb.setup()
    for b in range(0x20, 0x28):                    # 8 queued bytes
        await tb.push_byte(b)
    await ClockCycles(tb.env.clk, 4)
    prev = dut.CONTROL.value.integer
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    await ClockCycles(tb.env.clk, 2)
    dut.CONTROL.value = prev
    await ClockCycles(tb.env.clk, 2)
    await ReadOnly()
    busy = tb.drain_busy()
    await FallingEdge(tb.env.clk)
    assert busy == 1, f"positive control: the write below would not meet a running drain (drain_busy={busy})"
    await tb.push_byte(0x5A)                       # written while the drain is still emptying the FIFO
    for _ in range(40):
        await ClockCycles(tb.env.clk, 1)
        if tb.drain_busy() == 0:
            break
    await ClockCycles(tb.env.clk, 4)
    assert tb.fifo_count() == 1, (
        f"a byte written during the drain was drained too: count {tb.fifo_count()} after the drain, expected 1")
    got = await tb.read(1)
    assert got == [0x5A], f"read after the drain returned {[hex(g) for g in got]}, expected the byte written during it"


@cocotb.test()
@requires("I2C-INJ-REQ-2", "I2C-INJ-REQ-6")
async def byte_pushed_during_an_empty_read_is_sent_whole_on_the_next_read(dut):
    """A read that starts with the FIFO empty returns the released level 0xFF for the whole
    byte; a byte pushed while that read is under way is kept and read intact next time.
    The second read waits past the slave's inactivity watchdog, so it does not depend on
    how fast the slave answers its address after this sequence (reported separately)."""
    tb = Tb(dut)
    await tb.setup()
    assert tb.fifo_empty() == 1, "positive control: FIFO not empty at start"
    assert tb.slave_error() == 0, "positive control: STATUS[slave_error] already set before the empty read"
    late = 0xA7

    async def push_late():
        await ClockCycles(tb.env.clk, 50)          # after the address ACK, inside the data byte
        await tb.push_byte(late)

    await tb.i2c.start()
    ack = await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1)
    assert ack, "positive control: slave did not ACK its address"
    pusher = cocotb.start_soon(push_late())
    first = await tb.i2c.read_byte(send_ack=False)
    await tb.i2c.stop()
    await pusher
    dut._log.info(f"first read: {first:#04x}; FIFO count {tb.fifo_count()}")
    await ClockCycles(tb.env.clk, 3000)
    second = (await tb.read(1))[0]
    reads = [first, second]
    assert reads == [0xFF, late], (
        f"reads {[hex(r) for r in reads]}, expected [0xff, {late:#04x}]: the read that found the FIFO empty "
        f"returns the released level, and the byte pushed during it is read intact next")
    assert tb.slave_error() == 1, "the read that found the FIFO empty did not set STATUS[slave_error] (I2C-INJ-REQ-6)"


def _take_monitor(tb, dut):
    """I2C-INJ-REQ-2 (T5 rv-0ad68ec109 finding 2): one entry per byte decision, measured at the decision edge itself.
    For each decision (slave FSM WAIT_INTERNAL_DATA -> SEND_DATA on edge d) it records whether the slave's I2C_TX_RDY
    (the FIFO read it issues) was 1 in the cycle that edge d closes. Returns (takes, state); set state['stop']."""
    takes, st = [], {"stop": False, "dec": [], "reads": [], "rdy": []}

    async def run():
        # T5 rv-deac3d8235 finding 1: also every edge the FIFO accepts a slave read on (fifoRdAcc without a discard pop)
        # and every edge the slave requests one (I2C_TX_RDY), so a read on any other edge is seen
        prev, k = None, 0
        while not st["stop"]:
            await RisingEdge(tb.env.clk)
            k += 1
            await ReadOnly()                         # settled values of the cycle that follows edge k
            cur = (tb.slave_fsm(), int(dut.i_injector.i_slave.I2C_TX_RDY.value),
                   int(dut.i_injector.fifoRdAcc.value) and not int(dut.i_injector.discardPop.value))
            if prev is not None:                     # edge k closed the cycle sampled as prev
                if prev[0] == 8 and cur[0] == 5:
                    takes.append(prev[1]); st["dec"].append(k)
                if prev[2]:
                    st["reads"].append(k)
                if prev[1]:
                    st["rdy"].append(k)
            prev = cur

    cocotb.start_soon(run())
    return takes, st


@cocotb.test()
@requires("I2C-INJ-REQ-2", "I2C-INJ-REQ-6")
async def acked_fallback_byte_then_the_late_byte_in_the_same_read(dut):
    """The master ACKs the 0xFF fallback byte and reads on in the same transaction: the byte
    pushed during the fallback byte is the next byte, intact; STATUS[slave_error] is set and the
    FIFO ends empty with count 0."""
    tb = Tb(dut)
    await tb.setup()
    assert tb.fifo_empty() == 1, "positive control: FIFO not empty at start"
    assert tb.slave_error() == 0, "positive control: STATUS[slave_error] already set before the empty read"
    late = 0xA7

    async def push_late():
        await ClockCycles(tb.env.clk, 50)          # after the address ACK, inside the first data byte
        await tb.push_byte(late)

    takes, mon = _take_monitor(tb, dut)               # running before the START: no decision can be missed
    await tb.i2c.start()
    ack = await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1)
    assert ack, "positive control: slave did not ACK its address"
    pusher = cocotb.start_soon(push_late())
    first = await tb.i2c.read_byte(send_ack=True)
    second = await tb.i2c.read_byte(send_ack=False)
    await tb.i2c.stop()
    await pusher
    await ClockCycles(tb.env.clk, 4)
    mon["stop"] = True
    dut._log.info(f"FIFO reads at the byte decisions: {takes}")
    assert takes == [0, 1], (
        f"FIFO reads at the two byte decisions {takes}, expected [0, 1]: none for the ACKed 0xFF fallback byte, one for "
        f"the FIFO-backed byte the master NACKs (I2C-INJ-REQ-2, -6)")
    backed = [d for d, t in zip(mon["dec"], takes) if t]
    assert mon["reads"] == backed, (
        f"the FIFO accepted slave reads on edges {mon['reads']}, expected exactly the FIFO-backed decision edges {backed} "
        f"(I2C-INJ-REQ-2: one entry per byte sent, on its decision edge)")
    assert mon["rdy"] == backed, (
        f"the slave requested FIFO reads on edges {mon['rdy']}, expected only on the FIFO-backed decision edges {backed}")
    assert [first, second] == [0xFF, late], (
        f"one read of two bytes returned {[hex(first), hex(second)]}, expected [0xff, {late:#04x}]")
    assert tb.slave_error() == 1, "the fallback byte did not set STATUS[slave_error] (I2C-INJ-REQ-6)"
    assert (tb.fifo_empty(), tb.fifo_count()) == (1, 0), (
        f"FIFO after the read: empty {tb.fifo_empty()} count {tb.fifo_count()}, expected empty with count 0")


@cocotb.test()
@requires("I2C-INJ-REQ-5")
async def drain_in_the_address_ack_phase_wins_over_the_queued_byte(dut):
    """A byte is queued, and CONTROL[9] pulses while SCL is high in the address ACK clock (the 9th
    SCL rising edge of the read address), before the falling edge on which the slave drives the
    first data bit. The byte is drained, not sent: the read returns 0xFF, STATUS[slave_error] is
    set, the FIFO is empty, and a byte pushed after the drain is the next byte read."""
    tb = Tb(dut)
    await tb.setup()
    await tb.push_byte(0x5A)
    await ClockCycles(tb.env.clk, 4)
    assert tb.fifo_count() == 1, f"positive control: count {tb.fifo_count()} after one push"
    seen = {}

    async def drain_in_ack_high():
        for _ in range(9):                          # 8 address bits, then the ACK clock
            await RisingEdge(dut.M_SCL)
        await ClockCycles(tb.env.clk, 20)
        await FallingEdge(tb.env.clk)
        seen["scl_at_pulse"] = int(dut.M_SCL.value)
        seen["count_at_pulse"] = tb.fifo_count()
        prev = dut.CONTROL.value.integer
        dut.CONTROL.value = prev | CTRL_FIFO_RESET
        await ClockCycles(tb.env.clk, 2)
        dut.CONTROL.value = prev
        await ReadOnly()
        seen["scl_after_pulse"] = int(dut.M_SCL.value)

    assert tb.slave_error() == 0, "positive control: STATUS[slave_error] already set before the read"
    await tb.i2c.start()
    drainer = cocotb.start_soon(drain_in_ack_high())
    ack = await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1)
    assert ack, "positive control: slave did not ACK its address"
    await drainer
    assert (seen["scl_at_pulse"], seen["scl_after_pulse"]) == (1, 1), (
        f"positive control: SCL not high through the drain pulse in the ACK clock ({seen})")
    first = await tb.i2c.read_byte(send_ack=False)
    await tb.i2c.stop()
    await ClockCycles(tb.env.clk, 4)
    dut._log.info(f"drain in the ACK clock: {seen}; read {first:#04x}")
    assert first == 0xFF, f"the drained byte was sent: read {first:#04x}, expected 0xff"
    assert tb.slave_error() == 1, "the read after the drain did not set STATUS[slave_error]"
    assert (tb.fifo_empty(), tb.fifo_count(), tb.drain_busy()) == (1, 0, 0), (
        f"after the drain: empty {tb.fifo_empty()} count {tb.fifo_count()} drain_busy {tb.drain_busy()}")
    await tb.push_byte(0x6B)
    await ClockCycles(tb.env.clk, 3000)
    got = await tb.read(1)
    assert got == [0x6B], f"read after the drain returned {[hex(g) for g in got]}, expected [0x6b]"


@cocotb.test()
@requires("I2C-INJ-REQ-5", "I2C-INJ-REQ-6")
async def a_drain_while_a_queued_byte_is_on_the_wire_completes_it_and_drops_the_rest(dut):
    """I2C-INJ-REQ-5 (T5 rv-74c6cb9069 finding 3): a byte whose first bit the slave has already driven completes; every
    other byte written before the drain-start edge is never sent. Two bytes are queued, A = 0xA5 and B = 0x3C; a read
    takes A's first bit (the master samples it), then CONTROL[9] is pulsed while A is on the wire. A must arrive whole
    and unchanged; the next byte of the same read is the 0xFF fallback (B dropped), a following read returns 0xFF
    twice, and the data count ends at 0."""
    tb = Tb(dut)
    await tb.setup()
    i2c = tb.i2c
    A, B = 0xA5, 0x3C
    await tb.push_byte(A)
    await tb.push_byte(B)
    await ClockCycles(tb.env.clk, 4)
    assert tb.fifo_count() == 2, f"positive control: count {tb.fifo_count()} after two writes, expected 2"
    await i2c.start()
    assert await i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    bits = [await i2c.read_bit()]                  # A's first bit, sampled by the master
    assert bits[0] == (A >> 7) & 1, f"positive control: A's first bit read {bits[0]}, expected {(A >> 7) & 1}"
    await FallingEdge(tb.env.clk)
    prev = dut.CONTROL.value.integer
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    await ClockCycles(tb.env.clk, 3)
    dut.CONTROL.value = prev
    for _ in range(7):
        bits.append(await i2c.read_bit())
    a = 0
    for b in bits:
        a = (a << 1) | b
    await i2c.write_bit(0)                         # ACK: ask for the next byte of the same read
    nxt = await i2c.read_byte(send_ack=False)
    await i2c.stop()
    await ClockCycles(tb.env.clk, 2000)
    follow = await tb.read(2)
    await ClockCycles(tb.env.clk, 4)
    assert a == A, f"the byte on the wire when the drain hit was 0x{a:02x}, expected A = 0x{A:02x} whole (I2C-INJ-REQ-5, -6)"
    assert nxt == 0xFF, (f"the byte after A was 0x{nxt:02x}: B = 0x{B:02x} was written before the drain-start edge and "
                         f"must never be sent; expected the 0xFF fallback (I2C-INJ-REQ-5)")
    assert follow == [0xFF, 0xFF], f"a later read returned {[hex(x) for x in follow]}, expected 0xff 0xff (B dropped)"
    assert tb.fifo_count() == 0 and tb.fifo_empty() == 1, (
        f"count {tb.fifo_count()}, fifo_empty {tb.fifo_empty()} after the reads, expected 0 and 1")


@cocotb.test()
@requires("I2C-INJ-REQ-5")
async def write_in_the_fifo_reset_window_is_not_counted(dut):
    """fifo_sync ignores writes for four clocks after RST and reports FULL = 0 meanwhile
    (fifo_sync.vhd:87-101, :135). A DATAIN write in that window is not stored, so it must not
    be counted: the count stays 0, a later drain ends, and a byte written after the drain is
    read back instead of being discarded for a byte that never existed."""
    tb = Tb(dut)
    await tb.env.start_clock()
    dut.CONTROL.value = make_control()
    dut.ENABLE.value = 1
    dut.DATAIN.value = 0
    dut.DATAIN_VLD.value = 0
    dut.M_SDA_OUT.value = 1
    dut.M_SCL.value = 1
    dut.RST.value = 1
    await ClockCycles(tb.env.clk, 5)
    await FallingEdge(tb.env.clk)
    dut.RST.value = 0
    await FallingEdge(tb.env.clk)
    dut.DATAIN.value = 0x3C
    dut.DATAIN_VLD.value = 1
    await RisingEdge(tb.env.clk)
    await ReadOnly()
    busy_at_write = int(dut.i_injector.i_tx_fifo.RST_BUSY.value)
    await FallingEdge(tb.env.clk)
    dut.DATAIN_VLD.value = 0
    assert busy_at_write == 1, "positive control: the write did not meet the FIFO reset-busy window"
    await tb.i2c.initialize()
    await ClockCycles(tb.env.clk, 8)
    assert (tb.fifo_empty(), tb.fifo_count()) == (1, 0), (
        f"a write the FIFO ignored was counted: empty {tb.fifo_empty()} count {tb.fifo_count()}")
    await tb.push_byte(0x5A)
    await ClockCycles(tb.env.clk, 4)
    assert tb.fifo_count() == 1, f"positive control: count {tb.fifo_count()} after one push"
    prev = dut.CONTROL.value.integer
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    await ClockCycles(tb.env.clk, 2)
    dut.CONTROL.value = prev
    await ClockCycles(tb.env.clk, 8)
    assert tb.drain_busy() == 0, "the drain never ended: it is waiting for a byte that was never stored"
    await tb.push_byte(0x6B)
    await ClockCycles(tb.env.clk, 4)
    assert tb.fifo_count() == 1, f"count {tb.fifo_count()} after the drain and one push, expected 1"
    got = await tb.read(1)
    assert got == [0x6B], f"read returned {[hex(g) for g in got]}, expected [0x6b]: the byte was discarded"


@cocotb.test()
@requires("I2C-INJ-REQ-4", "I2C-INJ-REQ-5")
async def write_right_after_draining_a_full_fifo_is_kept(dut):
    """The FIFO is filled until it reports FULL and CONTROL[9] drains it. One DATAIN write follows whose strobe edge is
    k = 0..4 clocks after the drain-start edge (the first edge that samples the drain pulse, internal fifoReset_r = 1),
    one trial per k, each from reset. A write on or after the drain-start edge is kept (I2C-INJ-REQ-5), also while the
    physical FIFO is still full: count 1 after the drain, and a read returns the byte."""
    results, full_at_write, held = {}, {}, {}
    for k in range(5):
        tb = Tb(dut)
        await tb.setup()
        n = 0
        while int(dut.i_injector.i_tx_fifo.FULL.value) == 0 and n < 40:
            await tb.push_byte(0x10 + n)
            n += 1
        await ClockCycles(tb.env.clk, 2)
        assert int(dut.i_injector.i_tx_fifo.FULL.value) == 1, f"positive control: the FIFO never reported FULL ({n} pushes)"
        await FallingEdge(tb.env.clk)
        prev = dut.CONTROL.value.integer
        dut.CONTROL.value = prev | CTRL_FIFO_RESET
        for _ in range(10):                          # until the drain pulse is registered
            await RisingEdge(tb.env.clk)
            await ReadOnly()
            if int(dut.i_injector.fifoReset_r.value) == 1:
                break
        assert int(dut.i_injector.fifoReset_r.value) == 1, "positive control: the drain pulse never rose"
        await FallingEdge(tb.env.clk)                # the next rising edge is the drain-start edge
        for _ in range(k):
            await FallingEdge(tb.env.clk)
        dut.DATAIN.value = 0xC3
        dut.DATAIN_VLD.value = 1
        await RisingEdge(tb.env.clk)                 # the strobe edge (DATAIN_VLD rising is edge-detected here)
        full_at_write[k] = int(dut.i_injector.i_tx_fifo.FULL.value)
        await FallingEdge(tb.env.clk)
        dut.DATAIN_VLD.value = 0
        await RisingEdge(tb.env.clk)                 # one clock after the strobe edge: the write is held if FULL
        await ReadOnly()
        held[k] = (int(dut.i_injector.i_tx_fifo.FULL.value), tb.fifo_count(), tb.fifo_empty())
        await ClockCycles(tb.env.clk, 2)
        dut.CONTROL.value = prev
        for _ in range(60):
            await ClockCycles(tb.env.clk, 1)
            if tb.drain_busy() == 0:
                break
        await ClockCycles(tb.env.clk, 4)
        cnt = tb.fifo_count()
        got = await tb.read(1)
        results[k] = (cnt, got[0])
        await ClockCycles(tb.env.clk, 3000)
    dut._log.info(f"FULL at the strobe edge per k: {full_at_write}; (FULL, count, empty) one clock later: {held}; "
                  f"(count, read) per k: {results}")
    assert full_at_write[0] == 1, "positive control: the FIFO was not FULL at the k = 0 strobe edge"
    assert held[0][0] == 1, "positive control: the physical FIFO was no longer FULL one clock after the k = 0 strobe"
    uncounted = {o: h for o, h in held.items() if h[0] == 1 and h[1:] != (1, 0)}
    assert not uncounted, (f"a write held while the FIFO is FULL was not counted: (FULL, count, empty) {uncounted}, "
                           "expected count 1 and fifo_empty 0 while it is held (I2C-INJ-REQ-4)")
    bad = {o: r for o, r in results.items() if r != (1, 0xC3)}
    assert not bad, f"a write k = {sorted(bad)} clocks after the drain-start edge of a full FIFO was lost: (count, read) {bad}, expected (1, 0xc3)"


async def _fill_and_start_drain(tb, dut):
    """Fill the FIFO until FULL, raise CONTROL[9], and return (prev CONTROL, edge e) at the falling edge before the
    drain-start edge (k = 0), i.e. just after the edge e where internal fifoReset_r rose."""
    n = 0
    while int(dut.i_injector.i_tx_fifo.FULL.value) == 0 and n < 40:
        await tb.push_byte(0x10 + n)
        n += 1
    await ClockCycles(tb.env.clk, 2)
    assert int(dut.i_injector.i_tx_fifo.FULL.value) == 1, f"positive control: the FIFO never reported FULL ({n} pushes)"
    await FallingEdge(tb.env.clk)
    prev = dut.CONTROL.value.integer
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    for _ in range(10):                              # until the drain pulse is registered
        await RisingEdge(tb.env.clk)
        await ReadOnly()
        if int(dut.i_injector.fifoReset_r.value) == 1:
            break
    assert int(dut.i_injector.fifoReset_r.value) == 1, "positive control: the drain pulse never rose"
    await FallingEdge(tb.env.clk)                    # the next rising edge is the drain-start edge (k = 0)
    return prev


async def _drain_done_then_read(tb, dut, prev, n):
    dut.CONTROL.value = prev
    for _ in range(60):
        await ClockCycles(tb.env.clk, 1)
        if tb.drain_busy() == 0:
            break
    await ClockCycles(tb.env.clk, 4)
    cnt = tb.fifo_count()
    got = await tb.read(n) if n else []
    await ClockCycles(tb.env.clk, 3000)
    return cnt, got


@cocotb.test()
@requires("I2C-INJ-REQ-4", "I2C-INJ-REQ-5")
async def back_to_back_writes_right_after_draining_a_full_fifo_are_all_kept_in_order(dut):
    """As write_right_after_draining_a_full_fifo_is_kept, with two or three DATAIN writes at the closest strobe
    spacing the edge detector allows (two clocks, as push_byte does) or one clock more: strobe edges at the listed
    k after the drain-start edge, one trial per sequence, each from reset. Every write is on or after the
    drain-start edge, so each is kept (I2C-INJ-REQ-5) and pushed in order (I2C-INJ-REQ-4): the count after the
    drain equals the number of writes, and a read returns the bytes in write order."""
    seqs = [(0, 2), (0, 3), (1, 3), (2, 4), (0, 2, 4), (1, 3, 5), (0, 3, 5)]
    data = (0xC3, 0x3C, 0xA5)
    results, full_at_first = {}, {}
    for seq in seqs:
        tb = Tb(dut)
        await tb.setup()
        prev = await _fill_and_start_drain(tb, dut)
        k = 0
        for i, at in enumerate(seq):
            while k < at:
                await FallingEdge(tb.env.clk)
                k += 1
            dut.DATAIN.value = data[i]
            dut.DATAIN_VLD.value = 1
            await RisingEdge(tb.env.clk)             # the strobe edge k
            if i == 0:
                full_at_first[seq] = int(dut.i_injector.i_tx_fifo.FULL.value)
            await FallingEdge(tb.env.clk)
            dut.DATAIN_VLD.value = 0
            k += 1
        await ClockCycles(tb.env.clk, 2)
        cnt, got = await _drain_done_then_read(tb, dut, prev, len(seq))
        results[seq] = (cnt, tuple(got))
    dut._log.info(f"FULL at the first strobe edge per sequence: {full_at_first}; (count, bytes read): {results}")
    assert full_at_first[(0, 2)] == 1, "positive control: the FIFO was not FULL at the k = 0 strobe edge"
    bad = {q: r for q, r in results.items() if r != (len(q), data[:len(q)])}
    assert not bad, (f"writes at strobe edges {sorted(bad)} after the drain-start edge of a full FIFO were not all kept "
                     f"in order: (count, bytes read) {bad}, expected the count of writes and 0xc3, 0x3c, 0xa5 in order")


@cocotb.test()
@requires("I2C-INJ-REQ-5")
async def a_second_drain_drops_a_write_still_held_from_the_first(dut):
    """The FIFO is full and CONTROL[9] drains it; a DATAIN write (0x5A) at the drain-start edge (k = 0) meets FULL.
    A second CONTROL[9] edge starts a second drain at k = 2, while the physical FIFO is still FULL, and a write
    (0xC3) lands on that second drain-start edge. 0x5A was written before the second drain, so it is never sent;
    0xC3 is on the second drain-start edge, so it is kept (I2C-INJ-REQ-5): count 1 after the drains, read 0xC3."""
    tb = Tb(dut)
    await tb.setup()
    prev = await _fill_and_start_drain(tb, dut)
    dut.DATAIN.value = 0x5A                          # strobe edge k = 0 (the first drain-start edge)
    dut.DATAIN_VLD.value = 1
    dut.CONTROL.value = prev                         # CONTROL[9] low at k = 0, so it can rise again
    await RisingEdge(tb.env.clk)
    full_k0 = int(dut.i_injector.i_tx_fifo.FULL.value)
    await FallingEdge(tb.env.clk)
    dut.DATAIN_VLD.value = 0
    dut.CONTROL.value = prev | CTRL_FIFO_RESET       # CONTROL[9] edge at k = 1: fifoReset_r is 1 after it
    await RisingEdge(tb.env.clk)
    await ReadOnly()
    assert int(dut.i_injector.fifoReset_r.value) == 1, "positive control: the second drain pulse did not rise at k = 1"
    await FallingEdge(tb.env.clk)
    dut.DATAIN.value = 0xC3                          # strobe edge k = 2 = the second drain-start edge
    dut.DATAIN_VLD.value = 1
    await RisingEdge(tb.env.clk)
    full_k2 = int(dut.i_injector.i_tx_fifo.FULL.value)
    await FallingEdge(tb.env.clk)
    dut.DATAIN_VLD.value = 0
    await ClockCycles(tb.env.clk, 2)
    cnt, got = await _drain_done_then_read(tb, dut, prev, 1)
    dut._log.info(f"FULL at k = 0: {full_k0}, at k = 2: {full_k2}; count {cnt}, read {got}")
    assert full_k0 == 1 and full_k2 == 1, (
        f"positive control: the FIFO was not FULL at both strobe edges (k = 0: {full_k0}, k = 2: {full_k2}), so "
        "neither write was held")
    assert (cnt, got) == (1, [0xC3]), (
        f"after a second drain, (count, read) was ({cnt}, {[hex(x) for x in got]}), expected (1, ['0xc3']): a write "
        "held from before the second drain was kept, or the write on its drain-start edge was lost")


@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def stop_during_the_fallback_byte_frees_the_bus_for_the_next_read(dut):
    """A read finds the FIFO empty; the master clocks one bit of the 0xFF fallback byte, then sends STOP and at once a
    new read of the same address (no watchdog wait). The slave drives nothing during the fallback byte, so it must see
    the STOP and the START: the new address is ACKed and the byte pushed meanwhile is read."""
    tb = Tb(dut)
    await tb.setup()
    assert tb.fifo_empty() == 1, "positive control: FIFO not empty at start"
    await tb.i2c.start()
    ack = await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1)
    assert ack, "positive control: slave did not ACK its address"
    bit = await tb.i2c.read_bit()
    assert bit == 1, f"positive control: the first bit of the fallback byte read {bit}, expected the released 1"
    assert tb.slave_fsm() == FSM_SEND_DATA, f"positive control: slave FSM {tb.slave_fsm()} during the fallback byte, expected I2C_SEND_DATA"
    await tb.i2c.stop()
    await ClockCycles(tb.env.clk, 4)       # the STOP passes the 2-FF synchroniser and the edge detector
    assert tb.slave_fsm() == FSM_WAIT_START, (
        f"slave FSM {tb.slave_fsm()} after a STOP inside the fallback byte, expected I2C_WAIT_START: the STOP was not seen")
    await FallingEdge(tb.env.clk)          # the I2C driver's timers end on clock edges: drive the strobe after one
    await tb.push_byte(0x6B)
    assert tb.fifo_count() == 1, f"positive control: count {tb.fifo_count()} after the push, expected 1"
    await tb.i2c.start()
    ack2 = await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1)
    assert ack2, "the read address after a STOP inside the fallback byte was not ACKed: the STOP was not seen"
    got = await tb.i2c.read_byte(send_ack=False)
    await tb.i2c.stop()
    assert got == 0x6B, f"the read after the aborted fallback byte returned {got:#04x}, expected 0x6b"



@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def repeated_start_during_the_fallback_byte_starts_a_new_read(dut):
    """A read finds the FIFO empty; the master clocks one bit of the 0xFF fallback byte, then, with no STOP, a repeated
    START and a new read of the same address. The slave drives nothing during the fallback byte, so it must see the
    repeated START: the new address is ACKed and the byte pushed meanwhile is read (I2C-INJ-REQ-6)."""
    tb = Tb(dut)
    await tb.setup()
    assert tb.fifo_empty() == 1, "positive control: FIFO not empty at start"
    await tb.i2c.start()
    ack = await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1)
    assert ack, "positive control: slave did not ACK its address"
    bit = await tb.i2c.read_bit()
    assert bit == 1, f"positive control: the first bit of the fallback byte read {bit}, expected the released 1"
    assert tb.slave_fsm() == FSM_SEND_DATA, f"positive control: slave FSM {tb.slave_fsm()} during the fallback byte, expected I2C_SEND_DATA"
    await FallingEdge(tb.env.clk)
    await tb.push_byte(0x6B)
    assert tb.fifo_count() == 1, f"positive control: count {tb.fifo_count()} after the push, expected 1"
    await tb.i2c.start()                   # repeated START: no STOP before it
    ack2 = await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1)
    assert ack2, "the read address after a repeated START inside the fallback byte was not ACKed: the START was not seen"
    got = await tb.i2c.read_byte(send_ack=False)
    await tb.i2c.stop()
    assert got == 0x6B, f"the read after the repeated START returned {got:#04x}, expected 0x6b"



@cocotb.test()
@requires("I2C-INJ-REQ-5", "I2C-INJ-REQ-6")
async def a_byte_written_while_drain_discards_are_pending_waits_for_the_next_byte(dut):
    """The drain window (I2C-INJ-REQ-5/6): a read finds the FIFO empty (fallback byte); during that byte the FIFO is
    filled to FULL with expendable bytes. On the master ACK clock, with SCL high, CONTROL[9] starts a drain and a marker
    (0x6D) is written 4 clocks later; SCL falls 8 clocks after the drain start, while the discards are still pending
    (one per clock). The marker is counted, but the FIFO offers no byte at that decision edge: the second byte is 0xFF
    and the marker comes whole on the next byte."""
    tb = Tb(dut)
    await tb.setup()
    i2c = tb.i2c
    await i2c.start()
    assert await i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    first = [await i2c.read_bit()]
    await FallingEdge(tb.env.clk)
    n = 0
    while int(dut.i_injector.i_tx_fifo.FULL.value) == 0 and n < 40:
        await tb.push_byte(0x10 + n)
        n += 1
    assert int(dut.i_injector.i_tx_fifo.FULL.value) == 1, f"positive control: the FIFO never reported FULL ({n} pushes)"
    first += [await i2c.read_bit() for _ in range(7)]
    assert first == [1] * 8, f"positive control: the first byte was not the 0xFF fallback: {first}"
    # master ACK clock, by hand, so that SCL falls a known number of clocks after the drain start
    await i2c._set_sda(0)
    i2c._scl_val = 1
    i2c._update_bus()
    await ClockCycles(tb.env.clk, 20)
    await FallingEdge(tb.env.clk)
    prev = dut.CONTROL.value.integer
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    await ClockCycles(tb.env.clk, 4)
    await FallingEdge(tb.env.clk)
    dut.CONTROL.value = prev
    await tb.push_byte(0x6D)                   # strobe edge 4 clocks after the CONTROL[9] edge
    await ClockCycles(tb.env.clk, 2)
    await FallingEdge(tb.env.clk)
    i2c._scl_val = 0                           # the SCL falling edge that starts the second byte: its decision edge
    i2c._update_bus()
    await ClockCycles(tb.env.clk, 4)           # the edge passes the 2-FF synchroniser and the edge detector
    await ReadOnly()
    busy_at_decision, count_at_decision = tb.drain_busy(), tb.fifo_count()
    c = 12                                     # rising edges since the CONTROL[9] write (4 + 2 for the push + 2 + 4)
    for _ in range(64):
        await ClockCycles(tb.env.clk, 1)
        c += 1
        await ReadOnly()
        if tb.drain_busy() == 0:
            break
    dut._log.info(f"drain_busy fell {c} rising edges after the CONTROL[9] write ({2 ** GENERICS['G_FIFO_DEPTH']} discards)")
    await ClockCycles(tb.env.clk, 1)
    await i2c._set_sda(1)
    await Timer(i2c.timing.half_period_ns, unit="ns")
    dut._log.info(f"at the decision edge: drain_busy {busy_at_decision}, count {count_at_decision}")
    assert count_at_decision == 1, f"positive control: the marker was not counted at the decision edge (count {count_at_decision})"
    assert busy_at_decision == 1, "positive control: the drain had ended by the decision edge, so the window was not hit"
    assert c <= 2 ** GENERICS["G_FIFO_DEPTH"] + 2, (
        f"drain_busy stayed 1 for {c} clock edges from the edge that first sampled CONTROL[9], more than the stated "
        f"2^G_FIFO_DEPTH + 2 = {2 ** GENERICS['G_FIFO_DEPTH'] + 2} (I2C-INJ-REQ-5)")
    second = await i2c.read_byte(send_ack=True)
    third = await i2c.read_byte(send_ack=False)
    await i2c.stop()
    assert second == 0xFF, (f"the byte decided while the drain's discards were pending was {second:#04x}, expected 0xff "
                            "(a byte behind pending discards is not offered)")
    assert third == 0x6D, f"the marker written during the drain came as {third:#04x} on the next byte, expected 0x6d"
    assert tb.fifo_count() == 0, f"count {tb.fifo_count()} after the marker was read, expected 0"



async def _drain_trial(dut, m, s, marker=0x6D):
    """One read: the first byte is the fallback, the FIFO is filled to FULL during it, and on the master ACK clock
    (SCL high, driven by hand) CONTROL[9] is written; clock edges are counted from the edge that first samples it
    (c = 1). The marker's DATAIN strobe edge is c = m; SCL falls just before edge c = s. Every edge is recorded as
    (c, drain_busy, count, TX valid, FSM). Returns the records, the slave's decision edge (WAIT_INTERNAL_DATA ->
    SEND_DATA) and the second and third bytes read."""
    tb = Tb(dut)
    await tb.setup()
    i2c = tb.i2c
    await i2c.start()
    assert await i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    await i2c.read_bit()
    await FallingEdge(tb.env.clk)
    n = 0
    while int(dut.i_injector.i_tx_fifo.FULL.value) == 0 and n < 40:
        await tb.push_byte(0x10 + n)
        n += 1
    for _ in range(7):
        await i2c.read_bit()
    await i2c._set_sda(0)
    i2c._scl_val = 1
    i2c._update_bus()
    await ClockCycles(tb.env.clk, 20)
    await FallingEdge(tb.env.clk)
    prev = dut.CONTROL.value.integer
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    rec, decision = [], None
    for c in range(1, max(s, m) + 24):
        if c > 1:
            await FallingEdge(tb.env.clk)
        if c == 4:
            dut.CONTROL.value = prev
        if c == m:
            dut.DATAIN.value = marker
            dut.DATAIN_VLD.value = 1
        if c == m + 1:
            dut.DATAIN_VLD.value = 0
        if c == s:
            i2c._scl_val = 0
            i2c._update_bus()
        await RisingEdge(tb.env.clk)
        await ReadOnly()
        rec.append((c, tb.drain_busy(), tb.fifo_count(), int(dut.i_injector.i2cTxVld.value), tb.slave_fsm(),
                    int(dut.i_injector.discardCnt_r.value)))
        if decision is None and len(rec) > 1 and rec[-2][4] == 8 and rec[-1][4] == 5:
            decision = c
    await ClockCycles(tb.env.clk, 1)
    await i2c._set_sda(1)
    await Timer(i2c.timing.half_period_ns, unit="ns")
    second = await i2c.read_byte(send_ack=True)
    third = await i2c.read_byte(send_ack=False)
    await i2c.stop()
    await ClockCycles(tb.env.clk, 2000)
    return rec, decision, second, third


@cocotb.test()
@requires("I2C-INJ-REQ-5", "I2C-INJ-REQ-6")
async def drain_busy_is_zero_only_when_a_counted_byte_is_offered(dut):
    """I2C-INJ-REQ-5: STATUS[15] (drain_busy) is 0 only when a counted byte, if any, is offered to the slave. A full
    FIFO is drained during the master ACK clock of a read whose first byte was the fallback, and a marker is written
    at strobe edges m = 14..22 around the last discard pop (the marker can meet a FIFO that has just gone empty).
    (1) On every clock edge from the drain start: drain_busy = 0 and count >= 1 imply TX valid = 1.
    (2) Exact edge on the wire, per m: SCL is timed so that the slave decides on the first edge after STATUS first
    reads drain_busy 0 with the marker counted (no idle cycle), and that byte must be the marker."""
    _, d0, _, _ = await _drain_trial(dut, m=6, s=60)
    assert d0 is not None, "positive control: the slave made no byte decision in the calibration trial"
    lat = d0 - 60                              # edges from the SCL fall to the slave's decision (synchroniser + detector)
    broken, wire, deadlines = {}, {}, {}
    for m in range(14, 23):
        rec, _, _, _ = await _drain_trial(dut, m=m, s=80)
        bad = [r for r in rec if r[1] == 0 and r[2] >= 1 and r[3] == 0]
        if bad:
            broken[m] = bad[:3]
        # the first edge at or after the marker's strobe edge where STATUS reads drain_busy 0 with a byte counted: the
        # first moment software sees the byte as ready
        fall = next((r[0] for r in rec if r[0] >= m and r[1] == 0 and r[2] >= 1), None)
        assert fall is not None, f"positive control: drain_busy never read 0 with the marker counted (m = {m}): {rec[:30]}"
        s = fall + 1 - lat                     # the decision edge is fall + 1: it sees the values recorded at edge fall
        rec2, d2, second, third = await _drain_trial(dut, m=m, s=s)
        assert d2 == fall + 1, f"positive control: decision at edge {d2}, wanted {fall + 1} (m = {m}, lat {lat})"
        at = next(r for r in rec2 if r[0] == fall)
        assert at[1] == 0 and at[2] >= 1, f"positive control: at edge {fall} the run read {at}, not drain_busy 0 with a byte counted"
        wire[m] = (fall, second, third)
        # T5 rv-2b01b69a37 finding 1: two deadlines from c = 1 (the edge that first samples CONTROL[9]): the discards end
        # by 2^G_FIFO_DEPTH + 2, and drain_busy first reads 0 by 2^G_FIFO_DEPTH + 3 (one edge later when the marker
        # lands on the last discard edge and the FIFO's EMPTY still shows it one edge late).
        disc_end = next((r[0] for r in rec if r[0] >= 3 and r[5] == 0), None)
        busy0 = next((r[0] for r in rec if r[0] >= 2 and r[1] == 0), None)
        deadlines[m] = (disc_end, busy0)
    dut._log.info(f"latency {lat}; per m (drain_busy fall edge, second, third): {wire}; (discards end, drain_busy first 0): {deadlines}")
    D = 2 ** GENERICS["G_FIFO_DEPTH"]
    assert any(r[5] > 0 for r in rec), "positive control: no discard was ever pending (the drain did not run)"
    late_dl = {m: v for m, v in deadlines.items() if v[0] is None or v[0] > D + 2 or v[1] is None or v[1] > D + 3}
    assert not late_dl, (f"(discards end, drain_busy first 0) per m {late_dl}: I2C-INJ-REQ-5 bounds them at "
                         f"2^G_FIFO_DEPTH + 2 = {D + 2} and 2^G_FIFO_DEPTH + 3 = {D + 3} edges from c = 1")
    assert any(v[1] == D + 3 for v in deadlines.values()), (
        f"positive control: no trial reached the later readiness deadline {D + 3}: {deadlines}")
    assert not broken, (f"drain_busy 0 with a counted byte not offered (TX valid 0) at (c, busy, count, txvld, fsm): "
                        f"{broken} (I2C-INJ-REQ-5)")
    late = {m: v for m, v in wire.items() if v[1] != 0x6D}
    assert not late, (f"decided on the first edge after STATUS read drain_busy 0 with the marker counted, the byte was not the marker for m = {sorted(late)}: "
                      f"(fall edge, second, third) {late}, expected second 0x6d")



async def _drain_edge_trial(dut, fill_full, k, marker=0xC3):
    """CONTROL[9] drains a FIFO holding 4 bytes (or filled to FULL); clock edges are counted from the edge that first
    samples CONTROL[9] (c = 1). The drain-start edge, the first edge that samples the internal drain pulse, is c = 2.
    One DATAIN write is strobed at edge c = 2 + k. Every edge c = 1..30 is recorded as (c, count, fifo_empty).
    Returns the records, the count before the drain, and (count, fifo_empty) once drain_busy is 0."""
    tb = Tb(dut)
    await tb.setup()
    n = 0
    while (int(dut.i_injector.i_tx_fifo.FULL.value) == 0 if fill_full else n < 4) and n < 40:
        await tb.push_byte(0x10 + n)
        n += 1
    await ClockCycles(tb.env.clk, 4)
    before = tb.fifo_count()
    await FallingEdge(tb.env.clk)
    prev = dut.CONTROL.value.integer
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    rec, strobe = [], 2 + k
    for c in range(1, 31):
        if c > 1:
            await FallingEdge(tb.env.clk)
        if c == 4:
            dut.CONTROL.value = prev
        if c == strobe:
            dut.DATAIN.value = marker
            dut.DATAIN_VLD.value = 1
        if c == strobe + 1:
            dut.DATAIN_VLD.value = 0
        await RisingEdge(tb.env.clk)
        await ReadOnly()
        if c == 1:
            assert int(dut.i_injector.fifoReset_r.value) == 1, (
                "positive control: the drain pulse is not high after edge c = 1, so c = 2 is not the drain-start edge")
        rec.append((c, tb.fifo_count(), tb.fifo_empty()))
    await FallingEdge(tb.env.clk)
    for _ in range(80):
        if tb.drain_busy() == 0:
            break
        await ClockCycles(tb.env.clk, 1)
    await ClockCycles(tb.env.clk, 4)
    return tb, rec, before, (tb.fifo_count(), tb.fifo_empty())


@cocotb.test()
@requires("I2C-INJ-REQ-4", "I2C-INJ-REQ-5")
async def drain_status_counts_only_writes_from_the_drain_start_edge(dut):
    """I2C-INJ-REQ-5, at the exact edges (T5 rv-fc311873a5 finding 1). The drain-start edge is c = 2 (c = 1 first samples
    CONTROL[9]). From c = 2 on, STATUS counts no byte written before the drain-start edge: after edge c the count is
    N(c - 1) or N(c), N(c) = the writes strobed at edges 2..c, and fifo_empty = 1 exactly when the count is 0. A write
    strobed at c = 1 is written before the drain-start edge: it is drained. Run for a FIFO holding 4 bytes and a full
    FIFO, with the write strobed at c = 1, 2, 3, 4; after the drain the count is the number of kept writes."""
    bad = {}
    for fill_full in (False, True):
        for k in (-1, 0, 1, 2):
            tb, rec, before, end = await _drain_edge_trial(dut, fill_full, k)
            assert before >= 4, f"positive control: count {before} before the drain, expected the queued bytes"
            strobe = 2 + k
            N = lambda c: int(2 <= strobe <= c)            # noqa: E731 (writes strobed at edges 2..c)
            wrong = [r for r in rec if r[0] >= 2 and (r[1] not in (N(r[0] - 1), N(r[0])) or r[2] != int(r[1] == 0))]
            want_end = (N(30), int(N(30) == 0))
            if wrong or end != want_end:
                bad[("full" if fill_full else "four", strobe)] = (wrong[:4], end, want_end)
            if end == want_end and N(30) == 1:
                got = await tb.read(1)
                if got != [0xC3]:
                    bad[("full" if fill_full else "four", strobe, "read")] = got
            await ClockCycles(tb.env.clk, 3000)
    assert not bad, (f"STATUS against the drain-start edge (c = 2): (fill, strobe edge) -> (wrong (c, count, empty) "
                     f"records, (count, empty) after the drain, expected): {bad} (I2C-INJ-REQ-5)")



@cocotb.test()
@requires("I2C-INJ-REQ-5")
async def a_second_drain_while_discards_are_pending_restarts_both_deadlines(dut):
    """I2C-INJ-REQ-5 (T5 rv-ab0a64b7a2 finding 2): a CONTROL[9] rising edge sampled while a drain is pending starts a
    new drain; its c = 1 replaces the earlier one and both deadlines count from it. A full FIFO (2^G_FIFO_DEPTH bytes) is
    drained with c = 1 at the first CONTROL[9] sample; markers are strobed at c = 6 and c = 8 (after the drain-start
    edge, so the first drain keeps them); a second CONTROL[9] rising edge is sampled at c = 17, one edge before the
    first drain's last discard. The second drain's drain-start edge is c = 18, so both markers were written before it
    and are never sent: from c = 18 on every edge STATUS reads count 0 and fifo_empty 1. Expected, from c' = c - 16: discards end by c' = 2^G_FIFO_DEPTH + 2 and STATUS[15] first reads 0
    by c' = 2^G_FIFO_DEPTH + 3; afterwards count 0, fifo_empty 1, and a read gets the 0xFF fallback, not a marker."""
    tb = Tb(dut)
    await tb.setup()
    n = 0
    while int(dut.i_injector.i_tx_fifo.FULL.value) == 0 and n < 40:
        await tb.push_byte(0x10 + n)
        n += 1
    D = 2 ** GENERICS["G_FIFO_DEPTH"]
    assert n == D, f"positive control: the FIFO took {n} bytes before FULL, expected 2^G_FIFO_DEPTH = {D}"
    await ClockCycles(tb.env.clk, 4)
    await FallingEdge(tb.env.clk)
    prev = dut.CONTROL.value.integer
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    rec = []
    second = 17
    for c in range(1, second + D + 12):
        if c > 1:
            await FallingEdge(tb.env.clk)
        if c == 4 or c == second + 3:
            dut.CONTROL.value = prev
        if c in (6, 8):
            dut.DATAIN.value = 0xA0 + c
            dut.DATAIN_VLD.value = 1
        if c in (7, 9):
            dut.DATAIN_VLD.value = 0
        if c == second:
            dut.CONTROL.value = prev | CTRL_FIFO_RESET
        await RisingEdge(tb.env.clk)
        await ReadOnly()
        rec.append((c, tb.drain_busy(), tb.fifo_count(), tb.fifo_empty(), int(dut.i_injector.discardCnt_r.value)))
    by_c = {r[0]: r for r in rec}
    dut._log.info(f"(c, busy, count, empty, discards) {rec}")
    # positive control: both markers were written and counted before the second drain
    assert by_c[second - 1][2] == 2, f"positive control: count {by_c[second - 1][2]} at c = {second - 1}, expected the 2 markers"
    # the markers were written before the second drain's drain-start edge (c = second + 1): never counted, never sent.
    # T5 rv-ab0a64b7a2 r8 finding 2: no new write follows, so from that edge on STATUS reads count 0 and fifo_empty 1 on
    # every edge, not only at the end of the trace.
    seen = [r for r in rec if r[0] >= second + 1 and (r[2] != 0 or r[3] != 1)]
    assert not seen, (f"from the second drain's drain-start edge c = {second + 1} STATUS still shows the markers at "
                      f"(c, busy, count, empty, discards) {seen[:4]} (I2C-INJ-REQ-5)")
    end = rec[-1]
    assert end[2] == 0 and end[3] == 1, (
        f"after the second drain count {end[2]}, fifo_empty {end[3]}: the markers were written before its drain-start "
        f"edge and must not be counted (I2C-INJ-REQ-5)")
    await ClockCycles(tb.env.clk, 4)
    got = await tb.read(1)
    assert got == [0xFF], f"read after the second drain returned {[hex(b) for b in got]}, expected the 0xFF fallback (no marker sent)"
    # the second drain is pending at the first drain's own readiness deadline (c = D + 3), so STATUS[15] is still 1
    assert by_c[D + 3][1] == 1, (
        f"STATUS[15] reads {by_c[D + 3][1]} at c = {D + 3} although the second drain (c' = 1 at c = {second}) is pending "
        f"(I2C-INJ-REQ-5)")
    c1 = second                                 # the second drain's c' = 1
    disc_end = next((r[0] for r in rec if r[0] > c1 + 1 and r[4] == 0), None)
    busy0 = next((r[0] for r in rec if r[0] > c1 and r[1] == 0), None)
    assert disc_end is not None and disc_end - c1 + 1 <= D + 2, (
        f"discards of the second drain end at c = {disc_end} (c' = {None if disc_end is None else disc_end - c1 + 1}); "
        f"I2C-INJ-REQ-5 bounds them at c' = 2^G_FIFO_DEPTH + 2 = {D + 2}")
    assert busy0 is not None and busy0 - c1 + 1 <= D + 3, (
        f"STATUS[15] first reads 0 at c = {busy0} (c' = {None if busy0 is None else busy0 - c1 + 1}); I2C-INJ-REQ-5 bounds "
        f"it at c' = 2^G_FIFO_DEPTH + 3 = {D + 3}")


NEXT_KEPT_BOUND = 0      # I2C-INJ-REQ-5: the FWFT TX FIFO shows the next word right after the edge that pops (TX valid
                         # with the next byte when sampled after the take edge itself: 0 edges later)


@cocotb.test()
@requires("I2C-INJ-REQ-5", "I2C-INJ-REQ-6")
async def two_kept_bytes_go_out_in_order_each_within_its_bound(dut):
    """I2C-INJ-REQ-5 (T5 rv-af77eeed48 finding 1, MC condition): the 2^G_FIFO_DEPTH + 3 deadline applies to the first
    byte the drain keeps; each later kept byte has its own bound, counted from the edge on which the slave takes its
    predecessor. A full FIFO is drained (c = 1 first samples CONTROL[9]); A = 0xA1 is written on the drain-start edge
    c = 2 and B = 0xB2 at c = 4, both kept. No read starts before c = 100. Then one read of two bytes: the wire must be
    A then B with no 0xFF, the data count 0 after; A is offered (TX valid with A on DOUT) by c = 2^G_FIFO_DEPTH + 3, and
    B from the edge that takes A on (sampled right after that edge: NEXT_KEPT_BOUND = 0 edges later)."""
    tb = Tb(dut)
    await tb.setup()
    n = 0
    while int(dut.i_injector.i_tx_fifo.FULL.value) == 0 and n < 40:
        await tb.push_byte(0x10 + n)
        n += 1
    D = 2 ** GENERICS["G_FIFO_DEPTH"]
    assert n == D, f"positive control: the FIFO took {n} bytes before FULL, expected {D}"
    await ClockCycles(tb.env.clk, 4)
    A, B = 0xA1, 0xB2
    rec, c, stop = [], 0, False

    async def record():
        nonlocal c
        while not stop:
            await RisingEdge(tb.env.clk)
            c += 1
            await ReadOnly()
            rec.append((c, int(dut.i_injector.i2cTxVld.value), int(dut.i_injector.fifoDout.value), tb.slave_fsm(),
                        tb.fifo_count(), tb.drain_busy()))

    await FallingEdge(tb.env.clk)
    prev = dut.CONTROL.value.integer
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    cocotb.start_soon(record())
    while c < 100:
        await FallingEdge(tb.env.clk)
        if c == 1:
            dut.DATAIN.value = A
            dut.DATAIN_VLD.value = 1                # strobe edge c = 2, the drain-start edge
        if c == 2:
            dut.DATAIN_VLD.value = 0
        if c == 3:
            dut.CONTROL.value = prev
            dut.DATAIN.value = B
            dut.DATAIN_VLD.value = 1                # strobe edge c = 4
        if c == 4:
            dut.DATAIN_VLD.value = 0
    assert next(r for r in rec if r[0] == 50)[4] == 2, "positive control: A and B are not both counted at c = 50"
    got = await tb.read(2)
    await ClockCycles(tb.env.clk, 4)
    stop = True
    dec = [r[0] for i, r in enumerate(rec) if i and rec[i - 1][3] == 8 and r[3] == 5]
    offer_a = next((r[0] for r in rec if r[1] == 1 and r[2] == A), None)
    d_a = dec[0] if dec else None
    offer_b = next((r[0] for r in rec if d_a is not None and r[0] >= d_a and r[1] == 1 and r[2] == B), None)
    dut._log.info(f"A offered at c = {offer_a}; decisions {dec[:3]}; B offered at c = {offer_b} "
                  f"({None if offer_b is None or d_a is None else offer_b - d_a} edges after the edge that takes A); wire {[hex(x) for x in got]}")
    assert got == [A, B], f"the two kept bytes went out as {[hex(x) for x in got]}, expected 0xa1 then 0xb2 with no 0xFF (I2C-INJ-REQ-5)"
    assert tb.fifo_count() == 0, f"count {tb.fifo_count()} after both reads, expected 0"
    assert offer_a is not None and offer_a <= D + 3, f"A offered at c = {offer_a}, after the first-kept-byte deadline {D + 3} (I2C-INJ-REQ-5)"
    assert d_a is not None and offer_b is not None, f"positive control: no decision or no B offer seen ({dec[:3]}, {offer_b})"
    assert offer_b - d_a <= NEXT_KEPT_BOUND, (
        f"B offered {offer_b - d_a} edges after the edge that takes A, later than the bound {NEXT_KEPT_BOUND} (I2C-INJ-REQ-5)")


WRITE_TO_OFFER = 1       # I2C-INJ-REQ-5: the TX FIFO raises its read level on the edge after a write and EMPTY follows it
                         # (open-logic olo_base_fifo_sync 4.4.1, olo_base_fifo_sync.vhd:103, :142-143, :148-153;
                         # fifo_sync.vhd:136): a byte whose strobe is sampled on edge w is offered from w + 1


async def _drained_then(tb, dut, writes, until):
    """Fill the FIFO to FULL, drain it (c = 1 first samples CONTROL[9]), strobe each (edge, byte) of writes so that the
    strobe is sampled on that edge, and run to c = until. Returns (rec, state) with rec rows (c, the slave's I2C_TX_VLD,
    its I2C_TX_DIN, slave FSM, data count, drain busy, sclFallingEdge) sampled right after edge c; recording continues until state['stop']."""
    n = 0
    while int(dut.i_injector.i_tx_fifo.FULL.value) == 0 and n < 40:
        await tb.push_byte(0x10 + n)
        n += 1
    D = 2 ** GENERICS["G_FIFO_DEPTH"]
    assert n == D, f"positive control: the FIFO took {n} bytes before FULL, expected {D}"
    await ClockCycles(tb.env.clk, 4)
    rec, st = [], {"c": 0, "stop": False}

    async def record():
        while not st["stop"]:
            await RisingEdge(tb.env.clk)
            st["c"] += 1
            await ReadOnly()
            # T5 rv-0ad68ec109 finding 0: the offer is read at the slave's own input ports (what it takes on a decision edge)
            rec.append((st["c"], int(dut.i_injector.i_slave.I2C_TX_VLD.value), int(dut.i_injector.i_slave.I2C_TX_DIN.value),
                        tb.slave_fsm(), tb.fifo_count(), tb.drain_busy(), int(dut.i_injector.i_slave.sclFallingEdge.value)))

    await FallingEdge(tb.env.clk)
    prev = dut.CONTROL.value.integer
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    cocotb.start_soon(record())
    want = dict(writes)
    while st["c"] < until:
        await FallingEdge(tb.env.clk)
        c = st["c"]
        if c == 3:
            dut.CONTROL.value = prev
        if c + 1 in want:                             # sampled on the next rising edge, c + 1
            dut.DATAIN.value = want[c + 1]
            dut.DATAIN_VLD.value = 1
        elif c in want:
            dut.DATAIN_VLD.value = 0
    return rec, st


async def _successor_written_on_the_take_edge(dut, nack_b):
    """I2C-INJ-REQ-5 (T5 rv-b66f8f8665 finding 0): A and B are kept by a drain (strobes on c = 2 and c = 4); a read
    takes A, then C is strobed so that its strobe is sampled on the very edge t on which the slave takes B. C is not
    readable on t: TX valid is 0 right after t and C is offered from w + 1 = t + 1 = max(t, w + WRITE_TO_OFFER), not
    earlier and not later. B is ACKed (C is read in the same read) or NACKed (C is read by the next read)."""
    tb = Tb(dut)
    await tb.setup()
    A, B, C = 0xA1, 0xB2, 0xC3
    rec, st = await _drained_then(tb, dut, [(2, A), (4, B)], 100)
    assert next(r for r in rec if r[0] == 50)[4] == 2, "positive control: A and B are not both counted at c = 50"
    strike = {"takes": 0, "t": None}

    async def strobe_c_on_the_take_of_b():
        while not st["stop"] and strike["t"] is None:
            await FallingEdge(tb.env.clk)
            r = rec[-1]
            if r[3] == 8 and r[6] == 1:               # WAIT_INTERNAL_DATA with the SCL fall detected: the next edge takes
                strike["takes"] += 1
                if strike["takes"] == 2:
                    strike["t"] = r[0] + 1
                    dut.DATAIN.value = C
                    dut.DATAIN_VLD.value = 1
                    await FallingEdge(tb.env.clk)
                    dut.DATAIN_VLD.value = 0

    cocotb.start_soon(strobe_c_on_the_take_of_b())
    if nack_b:
        got = await tb.read(2)
        await ClockCycles(tb.env.clk, 50)
        got += await tb.read(1)
    else:
        got = await tb.read(3)
    await ClockCycles(tb.env.clk, 4)
    st["stop"] = True
    t = strike["t"]
    dec = [r[0] for i, r in enumerate(rec) if i and rec[i - 1][3] == 8 and r[3] == 5]
    at_t = next((r for r in rec if r[0] == t), None)
    offer_c = next((r[0] for r in rec if t is not None and r[0] >= t and r[1] == 1 and r[2] == C), None)
    dut._log.info(f"take edges {dec[:4]}; C strobed on t = {t}; right after t {at_t}; C offered at c = {offer_c}; "
                  f"wire {[hex(x) for x in got]}")
    assert t is not None and len(dec) >= 2 and dec[1] == t, (
        f"positive control: C's strobe edge {t} is not the edge that takes B (take edges {dec[:3]})")
    assert at_t is not None and at_t[1] == 0, (
        f"right after t = {t} TX valid = {None if at_t is None else at_t[1]}: C was written on that edge and the FIFO "
        f"read side shows it one edge later (I2C-INJ-REQ-5)")
    bound = max(t, t + WRITE_TO_OFFER)
    assert offer_c == bound, (
        f"C offered at c = {offer_c}, expected exactly max(t, w + {WRITE_TO_OFFER}) = {bound} with w = t = {t} "
        f"(I2C-INJ-REQ-5)")
    assert got == [A, B, C], f"wire {[hex(x) for x in got]}, expected 0xa1 0xb2 0xc3 (kept bytes whole, in FIFO order)"
    assert tb.fifo_count() == 0, f"count {tb.fifo_count()} after the reads, expected 0"


@cocotb.test()
@requires("I2C-INJ-REQ-5", "I2C-INJ-REQ-6")
async def a_kept_byte_written_on_its_predecessors_take_edge_is_offered_one_edge_later(dut):
    """See _successor_written_on_the_take_edge: B ACKed, C read in the same read."""
    await _successor_written_on_the_take_edge(dut, nack_b=False)


@cocotb.test()
@requires("I2C-INJ-REQ-5", "I2C-INJ-REQ-6")
async def a_kept_byte_written_on_the_take_edge_of_a_nacked_byte_is_offered_one_edge_later(dut):
    """See _successor_written_on_the_take_edge: B NACKed (the read ends), C read by the next read."""
    await _successor_written_on_the_take_edge(dut, nack_b=True)


@cocotb.test()
@requires("I2C-INJ-REQ-5")
async def a_first_kept_byte_written_after_the_drain_deadline_is_offered_one_edge_after_its_write(dut):
    """I2C-INJ-REQ-5 (T5 rv-b66f8f8665 finding 0, the arrival condition): after a drain from FULL nothing is written
    until A's strobe is sampled on edge w = 40, well after c = 2^G_FIFO_DEPTH + 3. TX valid stays 0 up to w and A is
    offered at exactly max(2^G_FIFO_DEPTH + 3, w + WRITE_TO_OFFER) = 41; a later read returns A, count 0."""
    tb = Tb(dut)
    await tb.setup()
    A, W = 0xA5, 40
    D = 2 ** GENERICS["G_FIFO_DEPTH"]
    rec, st = await _drained_then(tb, dut, [(W, A)], 80)
    st["stop"] = True
    offer = next((r[0] for r in rec if r[1] == 1 and r[2] == A), None)
    early = [r[0] for r in rec if D + 3 <= r[0] <= W and r[1] == 1]
    dut._log.info(f"A strobed on edge {W}; A offered at c = {offer}; TX valid between {D + 3} and {W}: {early}")
    assert not early, f"TX valid 1 at c = {early} before A was written (edge {W}): nothing was kept to offer"
    bound = max(D + 3, W + WRITE_TO_OFFER)
    assert offer == bound, f"A offered at c = {offer}, expected exactly max({D + 3}, {W} + {WRITE_TO_OFFER}) = {bound} (I2C-INJ-REQ-5)"
    got = await tb.read(1)
    assert got == [A], f"the read after the late write returned {[hex(x) for x in got]}, expected 0xa5"
    assert tb.fifo_count() == 0, f"count {tb.fifo_count()} after the read, expected 0"

async def _queue_then_enable_low(tb, dut, data):
    for b in data:
        await tb.push_byte(b)
    await ClockCycles(tb.env.clk, 4)
    assert tb.fifo_count() == len(data), f"positive control: count {tb.fifo_count()} after {len(data)} writes"
    await FallingEdge(tb.env.clk)
    dut.ENABLE.value = 0
    await ClockCycles(tb.env.clk, 4)
    return dut.CONTROL.value.integer


@cocotb.test()
@requires("I2C-INJ-REQ-5")
async def a_drain_request_raised_while_enable_is_low_starts_no_drain(dut):
    """I2C-INJ-REQ-5 (T5 rv-0ad68ec109 finding 1): the drain request is CONTROL[9] AND ENABLE. With A, B, C queued and
    ENABLE 0, CONTROL[9] is held 1 for 40 clocks and cleared, then ENABLE returns to 1: the internal drain pulse never
    rises, the count stays 3, and one read returns A B C."""
    tb = Tb(dut)
    await tb.setup()
    data = [0xA1, 0xB2, 0xC3]
    prev = await _queue_then_enable_low(tb, dut, data)
    pulses = 0
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    for _ in range(40):
        await RisingEdge(tb.env.clk)
        await ReadOnly()
        pulses += int(dut.i_injector.fifoReset_r.value)
    await FallingEdge(tb.env.clk)
    dut.CONTROL.value = prev
    await ClockCycles(tb.env.clk, 4)
    await FallingEdge(tb.env.clk)
    dut.ENABLE.value = 1
    for _ in range(20):
        await RisingEdge(tb.env.clk)
        await ReadOnly()
        pulses += int(dut.i_injector.fifoReset_r.value)
    await ClockCycles(tb.env.clk, 2)
    assert pulses == 0, f"the drain pulse rose {pulses} times: CONTROL[9] with ENABLE 0 must start no drain (I2C-INJ-REQ-5)"
    assert tb.fifo_count() == 3, f"count {tb.fifo_count()} after the request with ENABLE 0, expected 3 (nothing drained)"
    got = await tb.read(3)
    assert got == data, f"the read returned {[hex(x) for x in got]}, expected 0xa1 0xb2 0xc3 (no drain)"
    assert tb.fifo_count() == 0, f"count {tb.fifo_count()} after the read, expected 0"


@cocotb.test()
@requires("I2C-INJ-REQ-5")
async def enable_raised_while_control9_is_held_starts_the_drain_on_that_edge(dut):
    """I2C-INJ-REQ-5 (T5 rv-0ad68ec109 finding 1): with A, B, C queued, ENABLE 0 and CONTROL[9] held 1, ENABLE is raised
    so that the first edge sampling it is c = 1. The drain pulse is 1 right after c = 1 and only then, the count is 0 by
    c = 2, STATUS[15] is 0 by c = 2^G_FIFO_DEPTH + 3, and a read returns 0xFF (all three dropped)."""
    tb = Tb(dut)
    await tb.setup()
    prev = await _queue_then_enable_low(tb, dut, [0xA1, 0xB2, 0xC3])
    dut.CONTROL.value = prev | CTRL_FIFO_RESET
    await ClockCycles(tb.env.clk, 10)
    D = 2 ** GENERICS["G_FIFO_DEPTH"]
    rec = []
    await FallingEdge(tb.env.clk)
    dut.ENABLE.value = 1                              # the next rising edge is c = 1
    for c in range(1, D + 8):
        await RisingEdge(tb.env.clk)
        await ReadOnly()
        rec.append((c, int(dut.i_injector.fifoReset_r.value), tb.fifo_count(), tb.drain_busy()))
    await FallingEdge(tb.env.clk)
    dut.CONTROL.value = prev
    pulse_at = [r[0] for r in rec if r[1] == 1]
    dut._log.info(f"drain pulse after c = {pulse_at}; (c, pulse, count, busy) {rec[:4]} ... {rec[D:D + 4]}")
    assert pulse_at == [1], f"the drain pulse was 1 after c = {pulse_at}, expected exactly after c = 1 (I2C-INJ-REQ-5)"
    assert rec[1][2] == 0, f"count {rec[1][2]} at c = 2, expected 0 (I2C-INJ-REQ-5: within 2 clk_sys cycles)"
    busy0 = next((r[0] for r in rec if r[0] > 2 and r[3] == 0), None)
    assert busy0 is not None and busy0 <= D + 3, f"STATUS[15] first 0 at c = {busy0}, after 2^G_FIFO_DEPTH + 3 = {D + 3}"
    await ClockCycles(tb.env.clk, 4)
    got = await tb.read(1)
    assert got == [0xFF], f"the read after the drain returned {[hex(x) for x in got]}, expected 0xff (A, B, C dropped)"

SCL_TIMEOUT_CYCLES = (GENERICS["G_CLK_FREQ_HZ"] // 1000) * 25    # i2c_slave.vhd:108,113 (25 ms of clk_sys cycles)
FSM_WAIT_START, FSM_WAIT_INTERNAL_DATA = 1, 8                      # t_fsm_i2c positions (i2c_slave.vhd:122-123)


def _slave_drives_low(dut):
    return int(dut.sda_slave_t.value) == 0 and int(dut.sda_slave_o.value) == 0


@cocotb.test()
@requires("I2C-INJ-REQ-6", "I2C-INJ-REQ-7")
async def a_decision_cancelled_by_the_scl_timeout_drives_nothing_and_takes_nothing(dut):
    """T5 rv-deac3d8235 finding 0, coincident edges: the master ACKs a 0xFF fallback byte, a byte Q = 0x35 (MSB 0) is
    queued during it, then SCL stays high until the SCL-inactivity timeout and falls so that the slave detects the fall
    (the decision for the next byte) on the very edge whose cycle carries the timeout flag. The timeout wins: the FSM
    goes to WAIT_START (I2C-INJ-REQ-7), and the cancelled decision must commit nothing: the slave never drives SDA low
    while in WAIT_START, Q is not taken (count stays 1), and a later read returns Q whole."""
    tb = Tb(dut)
    await tb.setup()
    Q = 0x35
    await tb.i2c.start()
    assert await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    first = 0
    for _ in range(8):                                     # the fallback byte (FIFO empty)
        first = (first << 1) | await tb.i2c.read_bit()
    assert first == 0xFF, f"positive control: the first byte was 0x{first:02x}, not the 0xFF fallback"
    await tb.i2c._set_sda(0)                               # the master ACKs it; the ACK clock is driven by hand and
    tb.i2c._scl_val = 1                                    # SCL stays high (no fall yet: no decision for the next byte)
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 20)
    await tb.push_byte(Q)
    assert tb.fifo_count() == 1, f"positive control: Q not queued (count {tb.fifo_count()})"
    seen, low_in_wait_start, st = [], [], {"stop": False}

    async def watch():
        while not st["stop"]:
            await RisingEdge(tb.env.clk)
            await ReadOnly()
            r = (tb.slave_fsm(), int(dut.i_injector.i_slave.sclLowTimeout_r.value),
                 int(dut.i_injector.i_slave.sclFallingEdge.value), int(dut.i_injector.i_slave.sclLowCnt_r.value))
            seen.append(r)
            if r[0] == FSM_WAIT_START and _slave_drives_low(dut):
                low_in_wait_start.append(len(seen))

    cocotb.start_soon(watch())
    # SCL is high now (the driver ends a bit with SCL high); fall so that the detection meets the timeout flag
    while True:
        await FallingEdge(tb.env.clk)
        if seen and seen[-1][3] == SCL_TIMEOUT_CYCLES - 3:
            i2c = tb.i2c
            i2c._scl_val = 0
            i2c._update_bus()
            break
    await ClockCycles(tb.env.clk, 40)
    hit = [i for i, r in enumerate(seen) if r[1] == 1 and r[2] == 1 and i and seen[i - 1][0] == FSM_WAIT_INTERNAL_DATA]
    dut._log.info(f"coincidence at samples {hit}; around it {seen[hit[0] - 2:hit[0] + 3] if hit else seen[-45:-35]}; "
                  f"SDA driven low in WAIT_START at samples {low_in_wait_start}; count {tb.fifo_count()}")
    assert hit, "positive control: the timeout flag and the detected SCL fall never met in one cycle in WAIT_INTERNAL_DATA"
    st["stop"] = True
    assert not low_in_wait_start, (
        f"the slave drove SDA low in WAIT_START at {len(low_in_wait_start)} cycle(s) after the cancelled decision "
        f"(I2C-INJ-REQ-7: never hold SDA low while waiting for a START)")
    assert tb.fifo_count() == 1, f"count {tb.fifo_count()} after the cancelled decision, expected 1 (Q not taken)"
    i2c = tb.i2c
    await i2c._set_sda(1)
    i2c._scl_val = 1
    i2c._update_bus()
    await ClockCycles(tb.env.clk, 20)
    await i2c.stop()
    await ClockCycles(tb.env.clk, 20)
    got = await tb.read(1)
    assert got == [Q], f"the read after the cancelled decision returned {[hex(x) for x in got]}, expected 0x35 whole"


async def _rst_on_the_decision_edge(dut, valid):
    """DS-T3.53 (T5 rv-deac3d8235 finding 0, rv-117cb69b1e finding 1): RST = 1 for exactly the clock edge that decides
    the first data byte of a read; with valid = True the FIFO offers Q = 0x35 on that edge, else it is empty (a 0xFF
    fallback decision). RST wins the whole decision: while RST is 1 in the cycle that edge closes, I2C_TX_RDY is 0; from
    the reset edge itself the slave never drives SDA low; right after it DBG_SHIFT holds the reset value 0x00; and
    STATUS[2] (slave_error, sticky, cleared by RST) stays 0 on every later clock."""
    tb = Tb(dut)
    await tb.setup()
    if valid:
        await tb.push_byte(0x35)
    assert tb.slave_error() == 0 and tb.fifo_count() == (1 if valid else 0), "positive control: not the planned start"
    rec, st = [], {"stop": False, "d": None, "rdy_at_reset": None}

    async def watch():
        while not st["stop"]:
            await RisingEdge(tb.env.clk)
            await ReadOnly()
            rec.append((tb.slave_fsm(), int(dut.i_injector.i_slave.sclFallingEdge.value), tb.slave_error(),
                        int(_slave_drives_low(dut)), int(dut.RST.value), int(dut.i_injector.i_slave.DBG_SHIFT.value),
                        int(dut.i_injector.i_slave.I2C_TX_VLD.value)))

    async def reset_on_the_decision():
        while not st["stop"] and st["d"] is None:
            await FallingEdge(tb.env.clk)
            if rec and rec[-1][0] == FSM_WAIT_INTERNAL_DATA and rec[-1][1] == 1:
                st["d"] = len(rec) + 1                       # the next rising edge decides the byte
                dut.RST.value = 1
                await ReadOnly()                             # the decision cycle, with RST already 1
                st["rdy_at_reset"] = int(dut.i_injector.i_slave.I2C_TX_RDY.value)
                await FallingEdge(tb.env.clk)
                dut.RST.value = 0

    cocotb.start_soon(watch())
    cocotb.start_soon(reset_on_the_decision())
    await tb.i2c.start()
    assert await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    await ClockCycles(tb.env.clk, 3000)
    st["stop"] = True
    d = st["d"]
    assert d is not None, "positive control: RST was never placed on a decision edge"
    after = rec[d - 1:d + 2500]                               # from the sample right after the decision (reset) edge on
    err = [i for i, r in enumerate(after) if r[2] == 1]
    low = [i for i, r in enumerate(after) if r[3] == 1]
    dut._log.info(f"RST on decision edge {d} (TX valid {rec[d - 2][6]}); I2C_TX_RDY with RST 1: {st['rdy_at_reset']}; right "
                  f"after it {rec[d - 1:d + 2]}; STATUS[2] = 1 at {err[:3]}; SDA driven low at {low[:3]}")
    assert rec[d - 1][4] == 1, f"positive control: RST was not 1 on the decision edge ({rec[d - 1]})"
    assert rec[d - 2][6] == int(valid), f"positive control: TX valid {rec[d - 2][6]} in the decision cycle, expected {int(valid)}"
    assert st["rdy_at_reset"] == 0, "I2C_TX_RDY was 1 while RST was 1 in the decision cycle: reset must win the whole decision"
    assert rec[d - 1][5] == 0, f"DBG_SHIFT 0x{rec[d - 1][5]:02x} right after the reset edge, expected the reset value 0x00"
    assert not err, f"STATUS[2] rose {err[0]} clock(s) after the reset that cancelled the byte (I2C-INJ-REQ-6: a cancelled decision has no effect)"
    assert not low, f"the slave drove SDA low {low[0]} clock(s) after the reset edge that cancelled the byte"


@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def a_decision_cancelled_by_rst_sets_no_slave_error(dut):
    """RST on the decision edge of a 0xFF fallback byte (empty FIFO); see _rst_on_the_decision_edge."""
    await _rst_on_the_decision_edge(dut, valid=False)


@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def a_decision_cancelled_by_rst_with_a_byte_offered_takes_nothing(dut):
    """RST on the decision edge of a FIFO-backed byte (Q = 0x35 offered); see _rst_on_the_decision_edge."""
    await _rst_on_the_decision_edge(dut, valid=True)


@cocotb.test()
@requires("I2C-INJ-REQ-2", "I2C-INJ-REQ-6")
async def a_decision_cancelled_by_disable_on_its_edge_takes_nothing(dut):
    """DS-T3.53 (T5 rv-117cb69b1e finding 0): D0 = 0x5A is read and ACKed (ACK clock by hand, SCL held high), Q = 0xA6
    is queued; CONTROL[0] is cleared so that configEnable first reads 0 in the cycle the next decision edge d closes,
    while the registered disable pulse (configEnableFe) is still 0 there. The disable must win: no I2C_TX_RDY and no FIFO
    read on d, the count stays 1, and after re-enabling a new read returns Q whole."""
    tb = Tb(dut)
    await tb.setup()
    prev = dut.CONTROL.value.integer
    D0, Q = 0x5A, 0xA6
    await tb.push_byte(D0)
    await tb.push_byte(Q)
    await tb.i2c.start()
    assert await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    first = 0
    for _ in range(8):
        first = (first << 1) | await tb.i2c.read_bit()
    assert first == D0, f"positive control: the first byte was 0x{first:02x}, not 0x5a"
    await tb.i2c._set_sda(0)
    tb.i2c._scl_val = 1
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 40)
    cnt0 = tb.fifo_count()
    await FallingEdge(tb.env.clk)
    tb.i2c._scl_val = 0                               # the next rising edge p = 1 samples the low pin; d = p + 3 = 4
    tb.i2c._update_bus()
    d_edge = 4
    # configEnable follows CONTROL[0] combinationally (i2c_slave.vhd:245) and its registered falling-edge pulse
    # (configEnableFe) rises one edge later; so CONTROL[0] is cleared at the falling edge right before d, and the
    # decision cycle is read in that same timestep, after the write
    cyc, k = None, 0
    while k < d_edge + 4:
        await RisingEdge(tb.env.clk)
        k += 1
        await FallingEdge(tb.env.clk)
        if k + 1 == d_edge:
            dut.CONTROL.value = prev & ~1
            await ReadOnly()
            cyc = (tb.slave_fsm(), int(dut.i_injector.i_slave.configEnable.value),
                   int(dut.i_injector.i_slave.configEnableFe.value), int(dut.i_injector.i_slave.sclFallingEdge.value),
                   int(dut.i_injector.i_slave.I2C_TX_RDY.value),
                   int(dut.i_injector.fifoRdAcc.value) and not int(dut.i_injector.discardPop.value))
    dut._log.info(f"decision cycle (fsm, cfgEn, cfgEnFe, sclFall, TX_RDY, FIFO read): {cyc}")
    assert cyc is not None and cyc[0] == FSM_WAIT_INTERNAL_DATA and cyc[3] == 1 and cyc[1] == 0 and cyc[2] == 0, (
        f"positive control: the decision cycle {cyc} is not WAIT_INTERNAL_DATA + SCL fall with configEnable 0 and no "
        f"registered disable pulse yet")
    cyc = (None, None, None, None, None, cyc[4], cyc[5])
    assert cyc[5] == 0, "I2C_TX_RDY was 1 in the decision cycle while configEnable was 0: the disabled slave took the byte"
    assert cyc[6] == 0, "the FIFO accepted a slave read on the decision edge while the slave was disabled"
    await tb.i2c._set_sda(1)
    tb.i2c._scl_val = 1
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 20)
    assert tb.fifo_count() == cnt0, f"count {tb.fifo_count()} after the disabled decision, expected {cnt0} (Q not taken)"
    dut.CONTROL.value = prev
    await tb.i2c.stop()
    await ClockCycles(tb.env.clk, 50)
    got = await tb.read(1)
    assert got == [Q], f"the read after re-enabling returned {[hex(x) for x in got]}, expected 0xa6 whole"


FSM_DISABLED = 0                                                       # t_fsm_i2c position (i2c_slave.vhd:122)

@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def a_disable_pulse_one_edge_before_the_decision_still_cancels_it(dut):
    """DS-T3.53 (T5 rv-5124a6ac18 finding 0): CONTROL[0] is 0 for exactly the cycle before the decision edge d and 1
    again in the decision cycle, so configEnable reads 1 on d while the registered disable pulse (configEnableFe) is 1
    there. The registered disable must win: no I2C_TX_RDY and no FIFO read on d, the FSM goes to DISABLED, the count
    stays 1, and after the disable the next read returns Q = 0xA6 whole."""
    tb = Tb(dut)
    await tb.setup()
    prev = dut.CONTROL.value.integer
    D0, Q = 0x5A, 0xA6
    await tb.push_byte(D0)
    await tb.push_byte(Q)
    await tb.i2c.start()
    assert await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    first = 0
    for _ in range(8):
        first = (first << 1) | await tb.i2c.read_bit()
    assert first == D0, f"positive control: the first byte was 0x{first:02x}, not 0x5a"
    await tb.i2c._set_sda(0)
    tb.i2c._scl_val = 1
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 40)
    cnt0 = tb.fifo_count()
    await FallingEdge(tb.env.clk)
    tb.i2c._scl_val = 0                               # the next rising edge p = 1 samples the low pin; d = p + 3 = 4
    tb.i2c._update_bus()
    d_edge = 4
    cyc, after, k = None, None, 0
    while k < d_edge + 4:
        await RisingEdge(tb.env.clk)
        k += 1
        if k == d_edge:
            await ReadOnly()
            after = tb.slave_fsm()
        await FallingEdge(tb.env.clk)
        if k + 2 == d_edge:
            dut.CONTROL.value = prev & ~1             # configEnable 0 in the cycle before the decision cycle
        if k + 1 == d_edge:
            dut.CONTROL.value = prev                  # configEnable 1 again in the decision cycle
            await ReadOnly()
            cyc = (tb.slave_fsm(), int(dut.i_injector.i_slave.configEnable.value),
                   int(dut.i_injector.i_slave.configEnableFe.value), int(dut.i_injector.i_slave.sclFallingEdge.value),
                   int(dut.i_injector.i_slave.I2C_TX_RDY.value),
                   int(dut.i_injector.fifoRdAcc.value) and not int(dut.i_injector.discardPop.value))
    dut._log.info(f"decision cycle (fsm, cfgEn, cfgEnFe, sclFall, TX_RDY, FIFO read): {cyc}; FSM after d: {after}")
    assert cyc is not None and cyc[0] == FSM_WAIT_INTERNAL_DATA and cyc[3] == 1 and cyc[1] == 1 and cyc[2] == 1, (
        f"positive control: the decision cycle {cyc} is not WAIT_INTERNAL_DATA + SCL fall with configEnable 1 and the "
        f"registered disable pulse 1")
    assert cyc[4] == 0, "I2C_TX_RDY was 1 in the decision cycle while the registered disable pulse was 1: the disable was lost"
    assert cyc[5] == 0, "the FIFO accepted a slave read on the decision edge while the registered disable pulse was 1"
    assert after == FSM_DISABLED, f"the FSM after the decision edge is {after}, expected DISABLED ({FSM_DISABLED})"
    await tb.i2c._set_sda(1)
    tb.i2c._scl_val = 1
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 20)
    assert tb.fifo_count() == cnt0, f"count {tb.fifo_count()} after the cancelled decision, expected {cnt0} (Q not taken)"
    await tb.i2c.stop()
    await ClockCycles(tb.env.clk, 50)
    got = await tb.read(1)
    assert got == [Q], f"the read after the disable returned {[hex(x) for x in got]}, expected 0xa6 whole"


async def _one_clock_disable_before_the_decision(dut, q):
    """T5 rv-c49806b1d6 finding 1: as a_disable_pulse_one_edge_before_the_decision_still_cancels_it, with the head after
    D0 = 0x5A either q (queued) or nothing (q None: the FIFO is empty, the decision would be the 0xFF fallback). Returns
    the decision-cycle record (fsm, cfgEn, cfgEnFe, sclFall, TX_RDY, FIFO read, DBG_SHIFT) and the per-edge records
    from the decision edge d on (fsm, DBG_SHIFT, slave drives SDA low, slave error pulse, STATUS[2]), 40 edges."""
    tb = Tb(dut)
    await tb.setup()
    prev = dut.CONTROL.value.integer
    await tb.push_byte(0x5A)
    if q is not None:
        await tb.push_byte(q)
    await tb.i2c.start()
    assert await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    first = 0
    for _ in range(8):
        first = (first << 1) | await tb.i2c.read_bit()
    assert first == 0x5A, f"positive control: the first byte was 0x{first:02x}, not 0x5a"
    await tb.i2c._set_sda(0)
    tb.i2c._scl_val = 1
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 40)
    assert tb.fifo_count() == (0 if q is None else 1) and tb.slave_error() == 0, "positive control: not the planned start"
    await FallingEdge(tb.env.clk)
    tb.i2c._scl_val = 0                               # the next rising edge p = 1 samples the low pin; d = p + 3 = 4
    tb.i2c._update_bus()
    d_edge, cyc, rec, k = 4, None, [], 0
    sl = dut.i_injector.i_slave
    while k < d_edge + 40:
        await RisingEdge(tb.env.clk)
        k += 1
        if k >= d_edge:
            await ReadOnly()
            rec.append((tb.slave_fsm(), int(sl.DBG_SHIFT.value), int(_slave_drives_low(dut)), int(sl.errorIntFifo_r.value),
                        tb.slave_error()))
        await FallingEdge(tb.env.clk)
        if k + 2 == d_edge:
            dut.CONTROL.value = prev & ~1             # configEnable 0 in the cycle before the decision cycle
        if k + 1 == d_edge:
            dut.CONTROL.value = prev                  # configEnable 1 again in the decision cycle
            await ReadOnly()
            cyc = (tb.slave_fsm(), int(sl.configEnable.value), int(sl.configEnableFe.value), int(sl.sclFallingEdge.value),
                   int(sl.I2C_TX_RDY.value), int(dut.i_injector.fifoRdAcc.value) and not int(dut.i_injector.discardPop.value),
                   int(sl.DBG_SHIFT.value))
    await tb.i2c._set_sda(1)
    tb.i2c._scl_val = 1
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 20)
    await tb.i2c.stop()
    await ClockCycles(tb.env.clk, 50)
    dut._log.info(f"q {q}: decision cycle {cyc}; from d (fsm, DBG_SHIFT, SDA low, error pulse, STATUS[2]): {rec[:6]}")
    assert cyc is not None and cyc[0] == FSM_WAIT_INTERNAL_DATA and cyc[3] == 1 and cyc[1] == 1 and cyc[2] == 1, (
        f"positive control: the decision cycle {cyc} is not WAIT_INTERNAL_DATA + SCL fall with configEnable 1 and the "
        f"registered disable pulse 1")
    return tb, cyc, rec


@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def a_disable_pulse_one_edge_before_the_decision_loads_and_drives_nothing(dut):
    """T5 rv-c49806b1d6 finding 1 (a): the one-clock disable before the decision edge, with an MSB-0 head Q = 0x26
    queued. The cancelled decision loads nothing and drives nothing: from the decision edge d on, DBG_SHIFT keeps the
    value it had in the decision cycle and the slave never drives SDA low (an MSB-0 byte taken or loaded would drive bit
    7 low on d); the FSM is DISABLED right after d."""
    tb, cyc, rec = await _one_clock_disable_before_the_decision(dut, 0x26)
    assert rec[0][0] == FSM_DISABLED, f"the FSM after the cancelled decision edge is {rec[0][0]}, expected DISABLED"
    moved = [i for i, r in enumerate(rec) if r[1] != cyc[6]]
    assert not moved, (f"DBG_SHIFT changed {moved[0]} edge(s) after the cancelled decision edge (0x{rec[moved[0]][1]:02x}, "
                       f"was 0x{cyc[6]:02x}): the cancelled byte was loaded")
    low = [i for i, r in enumerate(rec) if r[2]]
    assert not low, f"the slave drove SDA low {low[0]} edge(s) after the cancelled decision edge (MSB-0 byte 0x26)"


@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def a_disable_pulse_one_edge_before_a_fallback_decision_sets_no_error(dut):
    """T5 rv-c49806b1d6 finding 1 (b): the one-clock disable before the decision edge with the FIFO empty (the decision
    would be the 0xFF fallback). The cancelled decision has no effect: no slave error pulse and STATUS[2] stays 0 on
    every edge from d on."""
    tb, cyc, rec = await _one_clock_disable_before_the_decision(dut, None)
    pulse = [i for i, r in enumerate(rec) if r[3]]
    assert not pulse, f"the slave error pulse rose {pulse[0]} edge(s) after the cancelled fallback decision"
    err = [i for i, r in enumerate(rec) if r[4]]
    assert not err, f"STATUS[2] rose {err[0]} edge(s) after the cancelled fallback decision"
    assert tb.slave_error() == 0, "STATUS[2] is set after the cancelled fallback decision"


async def _sticky_trace_on_a_drain(dut, offset):
    """T5 rv-c49806b1d6 finding 0: STATUS[2] is first set by a fallback read; then D0 = 0x5A is read, the FIFO is
    empty, and the next byte (a 0xFF fallback) is decided on d = 4 with the drain request first sampled on c1 =
    d - offset. Returns STATUS[2] after each edge 1..12, the decision edge and the drain-pulse edge."""
    tb = Tb(dut)
    await tb.setup()
    got = await tb.read(1)
    assert got == [0xFF] and tb.slave_error() == 1, f"positive control: the first read {got} did not set STATUS[2]"
    await ClockCycles(tb.env.clk, 50)
    await tb.push_byte(0x5A)
    await tb.i2c.start()
    assert await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    first = 0
    for _ in range(8):
        first = (first << 1) | await tb.i2c.read_bit()
    assert first == 0x5A, f"positive control: the byte was 0x{first:02x}, not 0x5a"
    await tb.i2c._set_sda(0)
    tb.i2c._scl_val = 1
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 40)
    assert tb.fifo_count() == 0 and tb.slave_error() == 1, "positive control: FIFO not empty or STATUS[2] not set"
    prev = dut.CONTROL.value.integer
    await FallingEdge(tb.env.clk)
    tb.i2c._scl_val = 0
    tb.i2c._update_bus()
    d_edge = 4
    c1 = d_edge - offset
    st, dec_at, pulse_at, fsm_prev, k = [], [], [], FSM_WAIT_INTERNAL_DATA, 0
    while k < 12:
        if k + 1 == c1:
            dut.CONTROL.value = prev | CTRL_FIFO_RESET
        if k == c1 + 2:
            dut.CONTROL.value = prev
        await RisingEdge(tb.env.clk)
        k += 1
        await ReadOnly()
        st.append(tb.slave_error())
        fsm = tb.slave_fsm()
        if fsm_prev == FSM_WAIT_INTERNAL_DATA and fsm == FSM_SEND_DATA:
            dec_at.append(k)
        if int(dut.i_injector.fifoReset_r.value):
            pulse_at.append(k)
        fsm_prev = fsm
        await FallingEdge(tb.env.clk)
    await tb.i2c._set_sda(1)
    await Timer(tb.i2c.timing.half_period_ns, unit="ns")
    await tb.i2c.read_byte(send_ack=False)
    await tb.i2c.stop()
    dut._log.info(f"offset {offset}: STATUS[2] after edges 1..12 {st}; decision at {dec_at}; drain pulse at {pulse_at}")
    assert dec_at == [d_edge] and pulse_at == [c1], (
        f"positive control: decision at {dec_at} (want [{d_edge}]), drain pulse at {pulse_at} (want [{c1}])")
    return st


@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def slave_error_through_a_drain_edge_by_edge(dut):
    """I2C-INJ-REQ-6 (T5 rv-c49806b1d6 finding 0), STATUS[2] already set, sampled after every edge. A fallback decided on
    c = 1 (its error pulse registered in the cycle of the drain pulse): the error wins over the drain clear, STATUS[2]
    stays 1 on every edge. A fallback decided on c = 2 (the drain-clear edge): the drain clears the earlier error on
    c = 2 and the new error, registered one edge later, sets it on c = 3: STATUS[2] reads 0 on exactly that one edge, by
    design."""
    st1 = await _sticky_trace_on_a_drain(dut, 0)
    assert st1 == [1] * 12, f"decision on c = 1: STATUS[2] after edges 1..12 {st1}, expected 1 on every edge"
    st2 = await _sticky_trace_on_a_drain(dut, 1)
    assert st2 == [1, 1, 1, 0] + [1] * 8, (f"decision on c = 2 (edge 4): STATUS[2] after edges 1..12 {st2}, expected 1 "
                                           f"except 0 on edge 4 only")

@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def a_disable_right_after_the_take_aborts_the_byte_in_flight(dut):
    """I2C-INJ-REQ-6 (T5 rv-6e600eb176 finding 0, MC ruling): a disable, like RST, aborts a byte in flight, and a byte
    already taken is lost. D0 = 0x5A is read; Q = 0x35 (MSB 0) is taken on the decision edge d; CONTROL[0] is cleared
    right after d (configEnable 0 from the cycle after d). Pinned: Q is popped on d (I2C_TX_RDY and a FIFO read in the
    decision cycle), the FSM is DISABLED two edges later and SDA is released from then on, the master reads the rest
    of the byte as 0xFF, and the next read after re-enabling returns R = 0xA6, not Q."""
    tb = Tb(dut)
    await tb.setup()
    prev = dut.CONTROL.value.integer
    D0, Q, R = 0x5A, 0x35, 0xA6
    for b in (D0, Q, R):
        await tb.push_byte(b)
    await tb.i2c.start()
    assert await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    first = 0
    for _ in range(8):
        first = (first << 1) | await tb.i2c.read_bit()
    assert first == D0, f"positive control: the first byte was 0x{first:02x}, not 0x5a"
    await tb.i2c._set_sda(0)
    tb.i2c._scl_val = 1
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 40)
    assert tb.fifo_count() == 2, f"positive control: count {tb.fifo_count()}, expected 2 (Q and R queued)"
    await FallingEdge(tb.env.clk)
    tb.i2c._scl_val = 0                               # the next rising edge p = 1 samples the low pin; d = p + 3 = 4
    tb.i2c._update_bus()
    d_edge, take, rec, k = 4, None, [], 0
    sl = dut.i_injector.i_slave
    while k < d_edge + 8:
        await RisingEdge(tb.env.clk)
        k += 1
        if k >= d_edge:
            await ReadOnly()
            rec.append((tb.slave_fsm(), int(_slave_drives_low(dut))))
        await FallingEdge(tb.env.clk)
        if k + 1 == d_edge:
            await ReadOnly()
            take = (tb.slave_fsm(), int(sl.sclFallingEdge.value), int(sl.I2C_TX_RDY.value),
                    int(dut.i_injector.fifoRdAcc.value) and not int(dut.i_injector.discardPop.value))
        if k == d_edge:
            dut.CONTROL.value = prev & ~1             # configEnable 0 from the cycle right after the decision edge
        if k == d_edge + 6:
            dut.CONTROL.value = prev                  # re-enabled before the master clocks the byte
    dut._log.info(f"decision cycle (fsm, sclFall, TX_RDY, FIFO read): {take}; from d (fsm, SDA low): {rec}")
    assert take == (FSM_WAIT_INTERNAL_DATA, 1, 1, 1), f"positive control: Q was not taken on d ({take})"
    assert rec[0] == (FSM_SEND_DATA, 1), f"positive control: right after d the slave is not driving Q's MSB 0 ({rec[0]})"
    assert rec[2][0] == FSM_DISABLED, f"the FSM two edges after d is {rec[2][0]}, expected DISABLED (the disable aborts)"
    low = [i for i, r in enumerate(rec) if i >= 2 and r[1]]
    assert not low, f"the slave drove SDA low {low[0]} edge(s) after d, after the disable aborted the byte"
    assert tb.fifo_count() == 1, f"count {tb.fifo_count()} after the aborted byte, expected 1 (Q taken and lost, R kept)"
    await tb.i2c._set_sda(1)
    await Timer(tb.i2c.timing.half_period_ns, unit="ns")
    wire = await tb.i2c.read_byte(send_ack=False)
    await tb.i2c.stop()
    await ClockCycles(tb.env.clk, 50)
    assert wire == 0xFF, f"the master read 0x{wire:02x} for the aborted byte, expected 0xff (SDA released)"
    got = await tb.read(1)
    assert got == [R], f"the next read returned {[hex(x) for x in got]}, expected 0xa6 (Q was lost with the abort)"


@cocotb.test()
@requires("I2C-INJ-REQ-6", "I2C-INJ-REQ-7")
async def a_fallback_decision_cancelled_by_the_scl_timeout_sets_no_error(dut):
    """T5 rv-6e600eb176 finding 1: as a_decision_cancelled_by_the_scl_timeout_drives_nothing_and_takes_nothing, with the
    FIFO empty at the coincident decision (a 0xFF fallback decision) and STATUS[2] clear before it: D0 = 0x5A is read,
    then SCL stays high until the SCL-inactivity timeout and falls so that the slave detects the fall on the edge whose
    cycle carries the timeout flag. The timeout wins: the FSM is WAIT_START right after that edge, no slave error pulse
    rises, STATUS[2] stays 0, and the slave never drives SDA low in WAIT_START."""
    tb = Tb(dut)
    await tb.setup()
    await tb.push_byte(0x5A)
    await tb.i2c.start()
    assert await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    first = 0
    for _ in range(8):
        first = (first << 1) | await tb.i2c.read_bit()
    assert first == 0x5A, f"positive control: the first byte was 0x{first:02x}, not 0x5a"
    await tb.i2c._set_sda(0)
    tb.i2c._scl_val = 1
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 20)
    assert tb.fifo_count() == 0 and tb.slave_error() == 0, "positive control: FIFO not empty or STATUS[2] already set"
    seen, st = [], {"stop": False}
    sl = dut.i_injector.i_slave

    async def watch():
        while not st["stop"]:
            await RisingEdge(tb.env.clk)
            await ReadOnly()
            seen.append((tb.slave_fsm(), int(sl.sclLowTimeout_r.value), int(sl.sclFallingEdge.value),
                         int(sl.sclLowCnt_r.value), int(sl.errorIntFifo_r.value), tb.slave_error(),
                         int(_slave_drives_low(dut))))

    cocotb.start_soon(watch())
    while True:
        await FallingEdge(tb.env.clk)
        if seen and seen[-1][3] == SCL_TIMEOUT_CYCLES - 3:
            tb.i2c._scl_val = 0
            tb.i2c._update_bus()
            break
    await ClockCycles(tb.env.clk, 40)
    st["stop"] = True
    hit = [i for i, r in enumerate(seen) if r[1] == 1 and r[2] == 1 and i and seen[i - 1][0] == FSM_WAIT_INTERNAL_DATA]
    dut._log.info(f"coincidence at samples {hit}; around it {seen[hit[0] - 2:hit[0] + 3] if hit else seen[-45:-35]}")
    assert hit, "positive control: the timeout flag and the detected SCL fall never met in one cycle in WAIT_INTERNAL_DATA"
    h = hit[0]
    assert seen[h + 1][0] == FSM_WAIT_START, f"the FSM right after the coincident edge is {seen[h + 1][0]}, expected WAIT_START"
    pulse = [i - h for i in range(h, len(seen)) if seen[i][4]]
    assert not pulse, f"the slave error pulse rose {pulse[0]} edge(s) after the cancelled fallback decision"
    err = [i - h for i in range(h, len(seen)) if seen[i][5]]
    assert not err, f"STATUS[2] rose {err[0]} edge(s) after the cancelled fallback decision"
    low = [i for i, r in enumerate(seen) if r[0] == FSM_WAIT_START and r[6]]
    assert not low, f"the slave drove SDA low in WAIT_START at {len(low)} cycle(s)"
    i2c = tb.i2c
    await i2c._set_sda(1)
    i2c._scl_val = 1
    i2c._update_bus()
    await ClockCycles(tb.env.clk, 20)
    await i2c.stop()
    await ClockCycles(tb.env.clk, 20)
    assert tb.slave_error() == 0, "STATUS[2] is set after the cancelled fallback decision"

async def _fallback_decision_on_the_drain_request_edge(dut):
    """T5 rv-5124a6ac18 finding 2: D0 = 0x5A is read, the FIFO is then empty; the master's ACK clock is driven by hand
    (SCL high), then the SCL pin falls so the slave decides the next byte on d = p + 3 = 4, with CONTROL[9] raised so
    that c = 1 (the edge that first samples the drain request) is d. The decision is the 0xFF fallback with its error
    pulse. Returns (edges where the slave error pulse and the drain pulse are both 1, STATUS[2] after, wire byte)."""
    tb = Tb(dut)
    await tb.setup()
    await tb.push_byte(0x5A)
    await tb.i2c.start()
    assert await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    first = 0
    for _ in range(8):
        first = (first << 1) | await tb.i2c.read_bit()
    assert first == 0x5A, f"positive control: the first byte was 0x{first:02x}, not 0x5a"
    await tb.i2c._set_sda(0)
    tb.i2c._scl_val = 1
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 40)
    assert tb.fifo_count() == 0 and tb.slave_error() == 0, "positive control: the FIFO is not empty or STATUS[2] is set"
    prev = dut.CONTROL.value.integer
    await FallingEdge(tb.env.clk)
    tb.i2c._scl_val = 0
    tb.i2c._update_bus()
    d_edge = 4
    c1 = d_edge
    both, k = [], 0
    while k < d_edge + 6:
        if k + 1 == c1:
            dut.CONTROL.value = prev | CTRL_FIFO_RESET   # sampled first on edge c1 = d
        if k == c1 + 2:
            dut.CONTROL.value = prev
        await RisingEdge(tb.env.clk)
        k += 1
        await ReadOnly()
        if int(dut.i_injector.i_slave.errorIntFifo_r.value) and int(dut.i_injector.fifoReset_r.value):
            both.append(k)
        await FallingEdge(tb.env.clk)
    await ClockCycles(tb.env.clk, 4)
    err = tb.slave_error()
    await tb.i2c._set_sda(1)
    await Timer(tb.i2c.timing.half_period_ns, unit="ns")
    got = await tb.i2c.read_byte(send_ack=False)
    await tb.i2c.stop()
    return both, err, got


@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def a_fallback_decided_on_the_drain_request_edge_still_sets_slave_error(dut):
    """I2C-INJ-REQ-6 (T5 rv-5124a6ac18 finding 2): a 0xFF fallback decided on c = 1 of a drain request registers its
    error pulse in the same cycle as the drain clear of the sticky bit; the fallback goes out on the bus, so STATUS[2]
    must be set (the error wins over the drain clear; RST alone clears it over an error)."""
    both, err, got = await _fallback_decision_on_the_drain_request_edge(dut)
    dut._log.info(f"edges with the error pulse and the drain pulse both 1: {both}; STATUS[2] after: {err}; wire 0x{got:02x}")
    assert both, "positive control: the slave error pulse and the drain pulse never coincided"
    assert got == 0xFF, f"positive control: the byte decided on c = 1 went out as 0x{got:02x}, not the 0xFF fallback"
    assert err == 1, "STATUS[2] is 0 after a 0xFF fallback decided on the drain request edge (I2C-INJ-REQ-6: the error must be set)"

async def _decision_at_request_offset(dut, offset):
    """T5 rv-deac3d8235 finding 2: a running read whose second byte decision falls on c = 1 + offset of a drain
    request. D0 = 0x5A is read first, then the master's ACK clock is driven by hand with SCL held high; the SCL pin is
    then driven low by hand, so the slave decides the next byte three clock edges after the first edge that samples the
    low pin (d = p + 3, i2c_slave's 2-FF synchroniser plus its edge detector); CONTROL[9] is raised so that c = 1 is
    d - offset. A = 0xA3, the FIFO head at that decision, is the byte at stake. Returns (wire byte, take at d, d, c1,
    count after)."""
    tb = Tb(dut)
    await tb.setup()
    D0, A = 0x5A, 0xA3
    await tb.push_byte(D0)
    await tb.push_byte(A)
    takes, mon = _take_monitor(tb, dut)
    await tb.i2c.start()
    assert await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    first = 0
    for _ in range(8):
        first = (first << 1) | await tb.i2c.read_bit()
    assert first == D0, f"positive control: the first byte was 0x{first:02x}, not 0x5a"
    await tb.i2c._set_sda(0)
    tb.i2c._scl_val = 1
    tb.i2c._update_bus()
    await ClockCycles(tb.env.clk, 40)
    prev = dut.CONTROL.value.integer
    k = 0
    await FallingEdge(tb.env.clk)
    tb.i2c._scl_val = 0                                # the pin falls; the next rising edge p samples it
    tb.i2c._update_bus()
    p_edge, d_edge = 1, 4                              # edges counted from here: p = 1, d = p + 3
    c1 = d_edge - offset
    fsm_prev, dec_at, pulse_at = 8, [], []
    while k < d_edge + 4:
        if k + 1 == c1:
            dut.CONTROL.value = prev | CTRL_FIFO_RESET   # sampled first on edge c1
        if k == c1 + 2:
            dut.CONTROL.value = prev
        await RisingEdge(tb.env.clk)
        k += 1
        await ReadOnly()
        fsm = tb.slave_fsm()
        if fsm_prev == 8 and fsm == 5:
            dec_at.append(k)
        if int(dut.i_injector.fifoReset_r.value):
            pulse_at.append(k)
        fsm_prev = fsm
        await FallingEdge(tb.env.clk)
    assert dec_at == [d_edge], f"positive control: the byte was decided on edge(s) {dec_at}, not on d = {d_edge}"
    assert pulse_at == [c1], f"positive control: the drain pulse followed edge(s) {pulse_at}, not c1 = {c1}"
    await tb.i2c._set_sda(1)
    await Timer(tb.i2c.timing.half_period_ns, unit="ns")
    got = await tb.i2c.read_byte(send_ack=False)
    await tb.i2c.stop()
    await ClockCycles(tb.env.clk, 20)
    mon["stop"] = True
    return got, takes, mon, tb.fifo_count()


@cocotb.test()
@requires("I2C-INJ-REQ-5", "I2C-INJ-REQ-6")
async def a_decision_on_the_drain_request_edge_takes_and_sends_the_old_head(dut):
    """The decision falls on c = 1 (the edge that first samples the drain request): the drain-start edge is c = 2, so
    the old head A is still offered on c = 1: it is taken there and sent whole (I2C-INJ-REQ-5: a byte whose first bit the
    slave has already driven completes; I2C-INJ-REQ-6)."""
    got, takes, mon, cnt = await _decision_at_request_offset(dut, 0)
    dut._log.info(f"decision edges {mon['dec']}, takes {takes}, reads {mon['reads']}; wire 0x{got:02x}; count {cnt}")
    assert takes[:2] == [1, 1], f"takes at the two decisions {takes}, expected [1, 1] (D0, then A on c = 1)"
    assert got == 0xA3, f"the byte decided on c = 1 went out as 0x{got:02x}, expected the old head 0xa3 whole"
    assert cnt == 0, f"count {cnt} after the read, expected 0 (A taken, nothing else kept)"


@cocotb.test()
@requires("I2C-INJ-REQ-5", "I2C-INJ-REQ-6")
async def a_decision_on_the_drain_start_edge_returns_0xff_and_takes_nothing(dut):
    """The decision falls on c = 2 (the drain-start edge): A was written before it and is dropped; nothing is offered,
    so the byte is the 0xFF fallback and the slave takes nothing (I2C-INJ-REQ-5, -6)."""
    got, takes, mon, cnt = await _decision_at_request_offset(dut, 1)
    dut._log.info(f"decision edges {mon['dec']}, takes {takes}, reads {mon['reads']}; wire 0x{got:02x}; count {cnt}")
    assert takes[:2] == [1, 0], f"takes at the two decisions {takes}, expected [1, 0] (D0, then nothing on c = 2)"
    assert got == 0xFF, f"the byte decided on c = 2 went out as 0x{got:02x}, expected the 0xFF fallback (A dropped)"
    assert cnt == 0, f"count {cnt} after the read, expected 0"

async def _cutoff_trial(dut, m, s, marker=0x6D):
    """One read whose first byte is the 0xFF fallback (the FIFO is empty); the master ACK clock after it is driven by
    hand (SCL high), and edges are counted from there (c = 1). The marker's DATAIN strobe edge is c = m; the SCL pin
    falls just before edge c = s. Returns the per-edge records (c, TX valid, FSM), the slave's decision edge
    (WAIT_INTERNAL_DATA -> SEND_DATA), the second byte read, the two bytes of a following read, and the data count
    after it."""
    tb = Tb(dut)
    await tb.setup()
    i2c = tb.i2c
    assert tb.fifo_empty() == 1, "positive control: FIFO not empty at start"
    await i2c.start()
    assert await i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    for _ in range(8):
        await i2c.read_bit()
    await i2c._set_sda(0)
    i2c._scl_val = 1
    i2c._update_bus()
    await ClockCycles(tb.env.clk, 20)
    rec, decision = [], None
    for c in range(1, max(s, m) + 12):
        await FallingEdge(tb.env.clk)
        if c == m:
            dut.DATAIN.value = marker
            dut.DATAIN_VLD.value = 1
        if c == m + 1:
            dut.DATAIN_VLD.value = 0
        if c == s:
            i2c._scl_val = 0
            i2c._update_bus()
        await RisingEdge(tb.env.clk)
        await ReadOnly()
        rec.append((c, int(dut.i_injector.i2cTxVld.value), tb.slave_fsm()))
        if decision is None and len(rec) > 1 and rec[-2][2] == 8 and rec[-1][2] == 5:
            decision = c
    await FallingEdge(tb.env.clk)
    dut.DATAIN_VLD.value = 0
    await ClockCycles(tb.env.clk, 1)
    await i2c._set_sda(1)
    await Timer(i2c.timing.half_period_ns, unit="ns")
    second = await i2c.read_byte(send_ack=False)
    await i2c.stop()
    await ClockCycles(tb.env.clk, 3000)
    follow = await tb.read(2)
    await ClockCycles(tb.env.clk, 4)
    return rec, decision, second, follow, tb.fifo_count()


@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def byte_decision_is_at_the_slave_detected_scl_edge(dut):
    """I2C-INJ-REQ-6 (T5 rv-2b01b69a37 finding 2, rv-ab0a64b7a2 finding 3): the byte is decided on the clk_sys edge at
    which the slave detects the SCL falling edge that starts its first bit: 3 edges after the pin edge in simulation
    (2-FF synchroniser plus edge detector). The FIFO is empty; the SCL pin falls just before edge c = s = 40; a marker
    is strobed at m = 34..46. Expected values are fixed here, not taken from the DUT: the decision is at c = 43 in
    every trial; a write into an empty FIFO is offered one edge after its strobe, so the marker goes out in this byte
    exactly when m <= 41 (offered at the latest at edge 42, the last edge before the decision), and for m >= 42 the
    byte is the 0xFF fallback. A following two-byte read then returns the deferred marker once and then 0xFF, or 0xFF
    twice when the marker was already sent: the marker is sent exactly once and the data count ends at 0."""
    s, marker = 40, 0x6D
    decision_edge, last_sent = s + 3, s + 1
    res, wrong = {}, {}
    for m in range(34, 47):
        rec, d, second, follow, cnt = await _cutoff_trial(dut, m, s, marker)
        res[m] = (d, second, follow, cnt)
        want_second = marker if m <= last_sent else 0xFF
        want_follow = [0xFF, 0xFF] if m <= last_sent else [marker, 0xFF]
        if d != decision_edge or second != want_second or follow != want_follow or cnt != 0:
            wrong[m] = {"decision": d, "second": second, "follow": follow, "count": cnt,
                        "want": (decision_edge, want_second, want_follow, 0)}
    dut._log.info(f"SCL pin falls before edge {s}; per m (decision edge, second byte, following read, count): {res}")
    assert not wrong, (f"I2C-INJ-REQ-6: decision expected at c = {decision_edge} and the marker sent once, in this byte "
                       f"exactly when m <= {last_sent}; mismatches: {wrong}")


SCL_PERIOD_CLK = 10_000 // 10                  # I2cTiming(period_ns=10_000) at the 10 ns CLK


async def _fallback_then_restart(dut, gap_clk, late=0xA7):
    """From reset: a read finds the FIFO empty, the master takes the whole 0xFF fallback byte, NACKs it and sends STOP;
    late is pushed during that byte. Then a new read of the same address starts: at the driver's normal cadence
    (gap_clk None) or with SDA falling gap_clk clock edges after the STOP's SDA rise (both edges driven by hand, SCL
    high). A monitor records every SDA edge while SCL is high, so the STOP-to-START gap is measured, not assumed.
    Returns (first byte, address ACKed, second byte or None, measured gap in clocks)."""
    tb = Tb(dut)
    await tb.setup()
    i2c = tb.i2c
    assert tb.fifo_empty() == 1 and tb.slave_error() == 0, "positive control: FIFO not empty, or slave_error set, at start"
    marks = []

    async def bus_mon():                           # the resolved bus (T5 rv-2b01b69a37 finding 4), not the master's drive
        while True:
            await Edge(dut.BUS_SDA)
            if int(dut.BUS_SCL.value) == 1:
                marks.append((get_sim_time("ns"), int(dut.BUS_SDA.value)))

    mon = cocotb.start_soon(bus_mon())

    async def push_late():
        await ClockCycles(tb.env.clk, 50)          # after the address ACK, inside the fallback byte
        await tb.push_byte(late)

    await i2c.start()
    assert await i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    pusher = cocotb.start_soon(push_late())
    first = await i2c.read_byte(send_ack=False)
    await pusher
    if gap_clk is None:
        await i2c.stop()
        await i2c.start()
    else:
        await i2c._set_sda(0)                      # SDA low, then SCL high: the STOP setup
        await i2c._set_scl(1)
        await FallingEdge(tb.env.clk)
        i2c._sda_val = 1                           # STOP: SDA rises while SCL is high
        i2c._update_bus()
        await ClockCycles(tb.env.clk, gap_clk)
        await FallingEdge(tb.env.clk)
        i2c._sda_val = 0                           # START: SDA falls while SCL is high
        i2c._update_bus()
        await Timer(i2c.timing.hold_ns, unit="ns")
        await i2c._set_scl(0)
    ack = await i2c.write_byte((SLAVE_ADDR << 1) | 1)
    second = await i2c.read_byte(send_ack=False) if ack else None
    await i2c.stop()
    mon.cancel()
    rise = [k for k, (_, v) in enumerate(marks) if v == 1]
    stop_k = rise[-2] if len(rise) >= 2 else None    # the STOP before the restart (the last rise is the final STOP)
    fall = next((marks[k][0] for k in range(stop_k + 1, len(marks)) if marks[k][1] == 0), None) if stop_k is not None else None
    gap = None if fall is None else round((fall - marks[stop_k][0]) / 10)
    return first, ack, second, gap


@cocotb.test()
@requires("I2C-INJ-REQ-2", "I2C-INJ-REQ-6")
async def nacked_fallback_byte_then_an_immediate_read_gets_the_late_byte(dut):
    """A read finds the FIFO empty and the master takes the whole 0xFF fallback byte, NACKs it and sends STOP; a byte
    is pushed during that byte. A new read of the same address that starts within one SCL period of the STOP, with no
    wait for the inactivity watchdog (T5 rv-fc311873a5 finding 3; DS-T3.49 done-when 2), is ACKed and returns the
    pushed byte whole. Two gaps: the driver's normal cadence and 20 clock edges (DS-T3.49's observed case). Positive
    control first: an ordinary read followed at once by a second read is ACKed."""
    tb = Tb(dut)
    await tb.setup()
    await tb.push_byte(0x3C)
    await tb.push_byte(0x4D)
    assert tb.fifo_count() == 2, f"positive control: count {tb.fifo_count()} after 2 pushes"
    assert await tb.read(1) == [0x3C], "positive control: the ordinary read did not return 0x3c"
    await tb.i2c.start()
    assert await tb.i2c.write_byte((SLAVE_ADDR << 1) | 1), (
        "positive control: the read right after an ordinary read was not ACKed")
    assert await tb.i2c.read_byte(send_ack=False) == 0x4D, "positive control: the second ordinary read did not return 0x4d"
    await tb.i2c.stop()
    await ClockCycles(tb.env.clk, 3000)
    res = {}
    for name, g in (("normal cadence", None), ("20 clocks", 20)):
        res[name] = await _fallback_then_restart(dut, g)
        await ClockCycles(tb.env.clk, 3000)
    dut._log.info(f"(first, ACK, second, STOP-to-START clocks) per gap: {res}")
    for name, (first, ack, second, gap) in res.items():
        assert gap is not None and gap <= SCL_PERIOD_CLK, (
            f"positive control ({name}): STOP-to-START gap {gap} clocks, not within one SCL period ({SCL_PERIOD_CLK})")
    assert res["20 clocks"][3] == 20, f"positive control: the hand-driven gap measured {res['20 clocks'][3]} clocks, not 20"
    nack = [n for n, r in res.items() if not r[1]]
    assert not nack, (f"the read issued within one SCL period of the STOP after a NACKed fallback byte was not ACKed "
                      f"({nack}): the slave answers its address again only after the inactivity watchdog")
    bad = {n: (hex(r[0]), None if r[2] is None else hex(r[2])) for n, r in res.items() if (r[0], r[2]) != (0xFF, 0xA7)}
    assert not bad, f"(fallback byte, next read) per gap {bad}, expected (0xff, 0xa7)"
    assert tb.slave_error() == 1, "the reads that found the FIFO empty did not set STATUS[slave_error] (I2C-INJ-REQ-6)"

if __name__ == "__main__":
    from engine.simulation import run_simulation
    from engine.paths import SDK_SRC_PATH

    DEEPSKOPION_ROOT = Path(__file__).resolve().parents[5]
    DEEPSKOPION_RTL = DEEPSKOPION_ROOT / "hw" / "rtl"
    from hw.sim.portable_fifo_sources import olo_fifo_sources

    run_simulation(
        top_level="tb_i2c_injector",
        module="test_i2c_injector_drain_and_late_byte",
        top_level_lang="vhdl",
        generics=GENERICS,
        waves=False,
        verbose=True,
        work_lib="tich",
        custom_libraries={
            "olo": olo_fifo_sources(DEEPSKOPION_ROOT),
            "tich": [
                f"{SDK_SRC_PATH}/units/edge_detector.vhd",
                f"{DEEPSKOPION_RTL}/pkg_ip/datalogger/datalogger_config_pkg.vhd",
                f"{DEEPSKOPION_RTL}/pkg_ip/datalogger/datalogger_pkg.vhd",
                f"{DEEPSKOPION_RTL}/fifo/fifo_sync.vhd",
                f"{DEEPSKOPION_RTL}/datalogger/i2c/i2c_slave.vhd",
                f"{DEEPSKOPION_RTL}/responder/i2c_injector.vhd",
                f"{DEEPSKOPION_ROOT}/hw/sim/tb_i2c_injector.vhd",
            ],
        },
    )
