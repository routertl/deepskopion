# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
test_i2c_slave_rst_take: i2c_slave alone (DS-T3.53, T5 rv-5124a6ac18 finding 1).

In tb_i2c_injector the injector's FIFO reports EMPTY while RST is 1, so the slave's I2C_TX_VLD is already 0 on a reset
edge and a missing RST gate on I2C_TX_RDY cannot be seen there. Here the slave is the top level: I2C_TX_VLD is driven
by the test and held at 1 through the reset edge, so I2C_TX_RDY in the decision cycle depends on the slave alone.

1. Positive control: with RST 0, the slave takes the offered byte on the decision edge (I2C_TX_RDY = 1 in that cycle).
2. RST = 1 in the decision cycle with I2C_TX_VLD = 1: I2C_TX_RDY = 0 (RST wins the whole decision).

The master is bit-banged on SCL / SDA_I (open drain: SDA_I = master SDA AND the slave's SDA_T). Expected values are
hard-coded.

Run: rr sim run test_i2c_slave_rst_take --queue --wait
"""
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

import routertl_core as _rrc
sys.path.insert(0, str(Path(_rrc.__file__).resolve().parents[1] / "sim" / "cocotb"))

from sdk.cocotb_helpers import requires  # noqa: E402

GENERICS = {"G_CLK_FREQ_HZ": 100_000}
SLAVE_ADDR = 0x50
HALF = 100                                   # SCL half period in CLK cycles
FSM_WAIT_INTERNAL_DATA = 8                   # t_fsm_i2c position (i2c_slave.vhd:122-123)
TX_BYTE = 0x35


class Bus:
    """Bit-banged master; SDA_I follows the open-drain wire every clock."""

    def __init__(self, dut):
        self.dut, self.scl, self.sda = dut, 1, 1

    async def run(self):
        while True:
            self.dut.SCL.value = self.scl
            self.dut.SDA_I.value = self.sda & int(self.dut.SDA_T.value)
            await FallingEdge(self.dut.CLK)

    async def wait(self, n=HALF):
        await ClockCycles(self.dut.CLK, n)

    async def start(self):
        self.sda, self.scl = 1, 1
        await self.wait()
        self.sda = 0
        await self.wait()
        self.scl = 0
        await self.wait()

    async def bit(self, b):
        self.sda = b
        await self.wait()
        self.scl = 1
        await self.wait()
        wire = int(self.dut.SDA_I.value)
        self.scl = 0
        await self.wait()
        return wire


def fsm(dut):
    return (int(dut.DBG.value) >> 16) & 0xF


async def setup(dut):
    cocotb.start_soon(Clock(dut.CLK, 10, unit="ns").start())
    dut.RST.value = 1
    dut.SCL.value = 1
    dut.SDA_I.value = 1
    dut.TIMESTAMP.value = 0
    dut.I2C_CTRL.value = 0
    dut.I2C_TX_DIN.value = TX_BYTE
    dut.I2C_TX_VLD.value = 1                 # the byte is offered the whole time, also through RST
    dut.I2C_RX_RDY.value = 1
    await ClockCycles(dut.CLK, 5)
    dut.RST.value = 0
    dut.I2C_CTRL.value = 1 | (SLAVE_ADDR << 1)
    await ClockCycles(dut.CLK, 5)
    bus = Bus(dut)
    cocotb.start_soon(bus.run())
    return bus


async def decision_cycle(dut, bus, reset):
    """Address the slave for a read; on the first decision cycle (WAIT_INTERNAL_DATA with the detected SCL fall) set RST
    to reset and sample, in that cycle, (RST, I2C_TX_VLD, I2C_TX_RDY, FSM, SCL fall)."""
    st = {"cyc": None}

    async def watch():
        while st["cyc"] is None:
            await RisingEdge(dut.CLK)
            await ReadOnly()
            if fsm(dut) == FSM_WAIT_INTERNAL_DATA and int(dut.sclFallingEdge.value) == 1:
                await FallingEdge(dut.CLK)              # still the decision cycle: its closing edge decides the byte
                dut.RST.value = int(reset)
                await ReadOnly()
                st["cyc"] = (int(dut.RST.value), int(dut.I2C_TX_VLD.value), int(dut.I2C_TX_RDY.value), fsm(dut),
                             int(dut.sclFallingEdge.value))
                await FallingEdge(dut.CLK)
                dut.RST.value = 0

    cocotb.start_soon(watch())
    await bus.start()
    addr = (SLAVE_ADDR << 1) | 1
    for i in range(7, -1, -1):
        await bus.bit((addr >> i) & 1)
    ack = await bus.bit(1)
    assert ack == 0, "positive control: the slave did not ACK its address"
    for _ in range(3):
        await bus.bit(1)
    assert st["cyc"] is not None, "positive control: no decision cycle (WAIT_INTERNAL_DATA with the SCL fall) was seen"
    dut._log.info(f"decision cycle (RST, TX_VLD, TX_RDY, FSM, SCL fall): {st['cyc']}")
    return st["cyc"]


@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def the_slave_takes_the_offered_byte_on_the_decision_edge_without_reset(dut):
    """Positive control for test 2: the same decision cycle with RST 0 takes the byte (I2C_TX_RDY = 1)."""
    bus = await setup(dut)
    cyc = await decision_cycle(dut, bus, reset=False)
    assert cyc[0] == 0 and cyc[1] == 1 and cyc[3] == FSM_WAIT_INTERNAL_DATA and cyc[4] == 1, (
        f"positive control: the decision cycle {cyc} is not RST 0, TX valid 1, WAIT_INTERNAL_DATA with the SCL fall")
    assert cyc[2] == 1, "the slave did not take the offered byte on its decision edge (I2C_TX_RDY 0 with RST 0)"


@cocotb.test()
@requires("I2C-INJ-REQ-6")
async def rst_on_the_decision_edge_takes_nothing_with_tx_valid_held(dut):
    """RST = 1 in the decision cycle while I2C_TX_VLD stays 1: I2C_TX_RDY must be 0 (RST wins the whole decision)."""
    bus = await setup(dut)
    cyc = await decision_cycle(dut, bus, reset=True)
    assert cyc[0] == 1 and cyc[1] == 1 and cyc[3] == FSM_WAIT_INTERNAL_DATA and cyc[4] == 1, (
        f"positive control: the decision cycle {cyc} is not RST 1, TX valid 1, WAIT_INTERNAL_DATA with the SCL fall")
    assert cyc[2] == 0, "I2C_TX_RDY was 1 in the decision cycle while RST was 1 and TX valid 1: RST must win the whole decision"


if __name__ == "__main__":
    from engine.simulation import run_simulation
    from engine.paths import SDK_SRC_PATH

    DEEPSKOPION_ROOT = Path(__file__).resolve().parents[5]
    DEEPSKOPION_RTL = DEEPSKOPION_ROOT / "hw" / "rtl"

    run_simulation(
        top_level="i2c_slave",
        module="test_i2c_slave_rst_take",
        top_level_lang="vhdl",
        generics=GENERICS,
        waves=False,
        verbose=True,
        work_lib="tich",
        custom_libraries={
            "tich": [
                f"{SDK_SRC_PATH}/units/edge_detector.vhd",
                f"{DEEPSKOPION_RTL}/pkg_ip/datalogger/datalogger_config_pkg.vhd",
                f"{DEEPSKOPION_RTL}/pkg_ip/datalogger/datalogger_pkg.vhd",
                f"{DEEPSKOPION_RTL}/datalogger/i2c/i2c_slave.vhd",
            ],
        },
    )
