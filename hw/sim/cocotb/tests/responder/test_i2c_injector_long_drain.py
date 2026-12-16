# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
test_i2c_injector_long_drain: i2c_injector at the largest supported depth (G_FIFO_DEPTH = 11, 2048 entries), where a
drain lasts longer than one byte of a fast master (DS-T3.46, T5 rv-74c6cb9069 finding 1).

I2C-INJ-REQ-5: every byte decided before a written byte is offered is 0xFF; the written byte is offered no later than
c = 2^G_FIFO_DEPTH + 3 (c = 1 is the edge that first samples CONTROL[9]) and goes out whole, in FIFO order, on the
first byte decided while it is offered; so with byte decisions T clk_sys cycles apart at most
ceil((2^G_FIFO_DEPTH + 3) / T) bytes decided from c = 1 on are 0xFF before it.

The schedule is fixed here: CLK 10 ns, SCL period 1000 ns, so a byte (8 data bits plus ACK, each bit the 250 ns setup
plus one SCL period) takes 1125 clk_sys cycles. A full FIFO is drained during the master ACK clock after the first
data byte; the SCL pin falls before edge c = 2, so the slave decides the next byte at c = 5. That byte's first low
phase is 36 cycles longer than the driver's own (the test holds SCL low to edge 12, then the driver's 250 ns SDA setup
and a half period), so the next decisions are at c = 5 + 1125 + 36 = 1166 and 2291 (the test checks these edges as
its stimulus, within 20 cycles; measured 5, 1166, 2291, 3416). The bound c = 2051 lies between the
second and third decisions, so on the wire the bytes after the drain must be exactly: 0xFF, 0xFF, the marker, then
0xFF; ceil(2051 / 1125) = 2 is the REQ-5 bound and the count is pinned at it. A DUT that offers the marker later than
c = 2051 sends a third 0xFF and fails.

Run: rr sim run test_i2c_injector_long_drain --queue --wait
"""
import sys
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, RisingEdge, ReadOnly, FallingEdge, Timer

import routertl_core as _rrc
sys.path.insert(0, str(Path(_rrc.__file__).resolve().parents[1] / "sim" / "cocotb"))

_ds_root = Path(__file__).resolve().parents[5]
_vip_parent = _ds_root / "hw" / "sim"
if str(_vip_parent) not in sys.path:
    sys.path.insert(0, str(_vip_parent))

from sdk.cocotb_helpers import requires  # noqa: E402
from rr_cocotb_tb.env import TbEnv  # noqa: E402
from rr_cocotb_tb.drivers.i2c_master import I2cMasterDriver, I2cTiming  # noqa: E402

GENERICS = {"G_FIFO_DEPTH": 11, "G_CLK_FREQ_HZ": 100_000}
SLAVE_ADDR = 0x50
CTRL_FIFO_RESET = 1 << 9
SCL_PERIOD_NS = 1000
BYTE_CLK = 9 * (SCL_PERIOD_NS + 250) // 10        # 1125 clk_sys cycles per byte decision
BOUND = 2 ** GENERICS["G_FIFO_DEPTH"] + 3          # 2051: the REQ-5 offer deadline, counted from c = 1
FIRST_DECISION = 5                                 # SCL pin falls before edge 2; the slave detects it 3 edges later
FIRST_LOW_EXTRA = 36                               # the hand-driven first low phase is 360 ns longer than the driver's
MARKER = 0x6D
# T5 rv-b66f8f8665 finding 1 (MC): no discarded byte equals the marker or the byte after it on the wire (0xFF), so a
# stale head at the deadline cannot pass for the marker
PRELOAD = [b for b in range(256) if b not in (MARKER, 0xFF)]


def make_control(enable=True, addr=SLAVE_ADDR):
    return (int(enable) & 0x1) | ((addr & 0x7F) << 1)


@cocotb.test()
@requires("I2C-INJ-REQ-5", "I2C-INJ-REQ-6")
async def a_drain_longer_than_a_byte_costs_at_most_the_bounded_number_of_fallback_bytes(dut):
    """See the module docstring: wire after the drain = 0xFF, 0xFF, marker, 0xFF; decisions at c = 5, 1166, 2291."""
    env = TbEnv(dut, clk="CLK", rst="RST", period_ns=10)
    i2c = I2cMasterDriver(env, sda=dut.M_SDA_OUT, sda_in=dut.M_SDA_IN, scl=dut.M_SCL,
                          timing=I2cTiming(period_ns=SCL_PERIOD_NS))
    await env.start_clock()
    dut.ENABLE.value = 0
    dut.CONTROL.value = 0
    dut.DATAIN.value = 0
    dut.DATAIN_VLD.value = 0
    dut.M_SDA_OUT.value = 1
    dut.M_SCL.value = 1
    await env.reset(cycles=5)
    await i2c.initialize()
    dut.CONTROL.value = make_control()
    dut.ENABLE.value = 1
    await ClockCycles(env.clk, 4)

    n = 0
    while int(dut.i_injector.i_tx_fifo.FULL.value) == 0 and n < 3000:
        dut.DATAIN.value = PRELOAD[n % len(PRELOAD)]
        dut.DATAIN_VLD.value = 1
        await ClockCycles(env.clk, 1)
        dut.DATAIN_VLD.value = 0
        await ClockCycles(env.clk, 1)
        n += 1
    assert n == 2 ** GENERICS["G_FIFO_DEPTH"], f"positive control: the FIFO took {n} bytes before FULL, expected 2048"

    # first data byte: the FIFO head (0x00); then the master ACK clock is driven by hand with SCL high
    await i2c.start()
    assert await i2c.write_byte((SLAVE_ADDR << 1) | 1), "positive control: slave did not ACK its address"
    first = 0
    for _ in range(8):
        first = (first << 1) | await i2c.read_bit()
    assert first == 0x00, f"positive control: the first byte read was 0x{first:02x}, not the FIFO head 0x00"
    await i2c._set_sda(0)
    i2c._scl_val = 1
    i2c._update_bus()
    await ClockCycles(env.clk, 20)
    # T5 rv-af77eeed48 finding 2: the first data byte popped one entry; refill so the drain starts from a FULL FIFO
    # (2^11 = 2048 discards)
    dut.DATAIN.value = 0xEE
    dut.DATAIN_VLD.value = 1
    await ClockCycles(env.clk, 1)
    dut.DATAIN_VLD.value = 0
    await ClockCycles(env.clk, 4)
    assert int(dut.i_injector.i_tx_fifo.FULL.value) == 1, "positive control: the FIFO is not FULL before the drain"

    decisions, c, stop, at = [], 0, False, {}

    async def count_edges():
        nonlocal c
        prev = None
        while not stop:
            await RisingEdge(env.clk)
            c += 1
            await ReadOnly()
            fsm = (dut.i_injector.i_slave.DBG.value.integer >> 16) & 0xF
            at[c] = (int(dut.i_injector.i_tx_fifo.FULL.value), (dut.STATUS.value.integer >> 15) & 1,
                     int(dut.i_injector.i2cTxVld.value), int(dut.i_injector.discardCnt_r.value),
                     int(dut.i_injector.i_slave.I2C_TX_DIN.value))   # the byte the slave would take
            if prev == 8 and fsm == 5:                 # WAIT_INTERNAL_DATA -> SEND_DATA: a byte decision
                decisions.append(c)
            prev = fsm

    await FallingEdge(env.clk)
    prev_ctrl = dut.CONTROL.value.integer
    dut.CONTROL.value = prev_ctrl | CTRL_FIFO_RESET
    cocotb.start_soon(count_edges())
    while c < 12:
        await FallingEdge(env.clk)
        if c == 1:                                     # before edge 2: the SCL pin falls (ACK clock ends)
            i2c._scl_val = 0
            i2c._update_bus()
        if c == 3:
            dut.CONTROL.value = prev_ctrl
        if c == 9:                                     # the marker is strobed at edge c = 10, during the drain
            dut.DATAIN.value = MARKER
            dut.DATAIN_VLD.value = 1
        if c == 10:
            dut.DATAIN_VLD.value = 0
    await i2c._set_sda(1)
    await Timer(i2c.timing.half_period_ns, unit="ns")
    got = [await i2c.read_byte(send_ack=(k < 3)) for k in range(4)]
    await i2c.stop()
    await ClockCycles(env.clk, 200)
    stop = True
    count = (dut.STATUS.value.integer >> 3) & ((1 << (GENERICS["G_FIFO_DEPTH"] + 1)) - 1)
    dut._log.info(f"decision edges from c = 1: {decisions}; bytes after the drain: {[hex(b) for b in got]}; count {count}")

    dut._log.info(f"(FULL, STATUS[15], TX valid, discards, slave TX byte) at c = 1: {at.get(1)}, 2: {at.get(2)}, {BOUND - 1}: {at.get(BOUND - 1)}, "
                  f"{BOUND}: {at.get(BOUND)}")
    assert at[1][0] == 1, f"positive control: the FIFO is not FULL at c = 1 ({at[1]}), so the drain is shorter than 2048"
    assert at[2][3] == 2 ** GENERICS["G_FIFO_DEPTH"], f"positive control: {at[2][3]} discards loaded at the drain start, expected 2048"
    assert all(b not in (MARKER, 0xFF) for b in PRELOAD) and 0xEE not in (MARKER, 0xFF), (
        "positive control: a discarded byte equals the marker or 0xFF")
    assert at[BOUND][1] == 0 and at[BOUND][2] == 1 and at[BOUND][4] == MARKER, (
        f"at c = {BOUND} STATUS[15] = {at[BOUND][1]}, TX valid = {at[BOUND][2]}, slave TX byte 0x{at[BOUND][4]:02x}: the "
        f"marker 0x{MARKER:02x} must be offered by 2^G_FIFO_DEPTH + 3 (I2C-INJ-REQ-5)")
    # stimulus check: the decisions fall where the schedule puts them, far from the bound on both sides
    want = [FIRST_DECISION] + [FIRST_DECISION + FIRST_LOW_EXTRA + k * BYTE_CLK for k in (1, 2)]
    assert len(decisions) >= 3 and all(abs(d - w) <= 20 for d, w in zip(decisions, want)), (
        f"stimulus: byte decisions at {decisions[:4]}, scheduled near {want}; the pinned count below assumes them")
    assert decisions[1] < BOUND - 100 and decisions[2] > BOUND + 100, (
        f"stimulus: the bound c = {BOUND} is not well between the second and third decisions {decisions[:3]}")
    fallback_max = -(-BOUND // BYTE_CLK)                # ceil(2051 / 1125) = 2
    assert fallback_max == 2
    assert got == [0xFF, 0xFF, MARKER, 0xFF], (
        f"bytes after the drain {[hex(b) for b in got]}, expected 0xff 0xff 0x{MARKER:02x} 0xff: at most "
        f"ceil({BOUND} / {BYTE_CLK}) = {fallback_max} bytes are 0xFF before the marker, which then goes out once, whole "
        f"(I2C-INJ-REQ-5, -6)")
    assert count == 0, f"data count {count} after the reads, expected 0 (the marker consumed once, the rest drained)"


if __name__ == "__main__":
    from engine.simulation import run_simulation
    from engine.paths import SDK_SRC_PATH

    DEEPSKOPION_ROOT = Path(__file__).resolve().parents[5]
    DEEPSKOPION_RTL = DEEPSKOPION_ROOT / "hw" / "rtl"
    from hw.sim.portable_fifo_sources import olo_fifo_sources

    run_simulation(
        top_level="tb_i2c_injector",
        module="test_i2c_injector_long_drain",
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
