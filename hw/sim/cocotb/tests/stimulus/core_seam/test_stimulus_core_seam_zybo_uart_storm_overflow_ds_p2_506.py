# rr unknown-llm (AI-generated)
"""
test_stimulus_core_seam_zybo_uart_storm_overflow_ds_p2_506 — DS-P2.506, the system witness of DS-T3.54.

DS-T3.54 counts UART datalogger edge-FIFO entries refused while the FIFO is FULL in EDGE_OVF_CNT_UART (0x012C). Its
own witnesses drive uart_datalogger directly; this one goes through the REAL deepskopion_core on the Zynq wiring
(tb_stimulus_core_seam_zybo.vhd), glitch filter included. Before the datalogger calibrates nothing drains its edge
FIFO, so a dense storm right after the enable overflows it: the stimulus generator's breaks at STIM_UART_BAUD_DIV 5
(1 low bit-time; 5 clocks per level, above the glitch filter's 4-clock window) start 5 us after the disable->enable.

Asserted: every storm edge reaches the datalogger's UART_IN (the reach witness: the storm is not filtered); the FIFO
refuses entries (UART_EDGE_OVF pulses, > 0); and EDGE_OVF_CNT_UART, read over the core's AXI-Lite port, rises by
exactly the number of refusal pulses.

Run (from the deepskopion dir):  rr sim run test_stimulus_core_seam_zybo_uart_storm_overflow_ds_p2_506 --target targets/zybo_datalogger.yml
"""
from __future__ import annotations

import cocotb
from cocotb.triggers import RisingEdge, Timer

from _core_seam_common import (  # noqa: E402 (sets up sys.path for sdk.* too)
    SEL_BIT_UART, SLOT_EMIO_MUX_SEL, SLOT_STIM_I2C_CONTROL, SLOT_STIM_SPI_CONTROL,
    SLOT_STIM_UART_BAUD_DIV, SLOT_STIM_UART_CONTROL, SLOT_STIM_UART_DATA, start,
)
from _zybo_seam import run

SLOT_DATALOGGER_CONFIG = 0x20
SLOT_EDGE_OVF_CNT_UART = 0x012C
UART_ID = 12
CFG_DISABLE = UART_ID << 11                       # 0x6000
CFG_ENABLE_8N1 = (UART_ID << 11) | (6 << 1) | 1   # 0x600D
STORM_DIV, BREAKS = 5, 12000


def _w(v: int) -> bytes:
    return (v & 0xFFFFFFFF).to_bytes(4, "little")


@cocotb.test()
async def precalibration_storm_overflows_and_is_counted(dut):
    axi = await start(dut)
    logger = (dut.u_core.i_datalogger_gather.GEN_UART_BLOCK
              .GEN_UART_DATALOGGERS[0].i_uart_datalogger)
    n = {"uart_in": 0, "ovf_pulses": 0}

    async def edges():
        while True:
            await logger.UART_IN.value_change
            n["uart_in"] += 1
    cocotb.start_soon(edges())

    async def refusals():
        while True:
            await RisingEdge(logger.CLK)
            n["ovf_pulses"] += str(logger.UART_EDGE_OVF.value) == "1"
    cocotb.start_soon(refusals())

    async def ovf_reg():
        return int.from_bytes((await axi.read(SLOT_EDGE_OVF_CNT_UART, 4)).data, "little")

    for slot in (SLOT_STIM_UART_CONTROL, SLOT_STIM_I2C_CONTROL, SLOT_STIM_SPI_CONTROL):
        await axi.write(slot, _w(0))
    await axi.write(SLOT_EMIO_MUX_SEL, _w(SEL_BIT_UART))
    await axi.write(SLOT_DATALOGGER_CONFIG, _w(CFG_DISABLE))
    await Timer(5, unit="us")
    await axi.write(SLOT_DATALOGGER_CONFIG, _w(CFG_ENABLE_8N1))
    ovf0, in0, pulses0 = await ovf_reg(), n["uart_in"], n["ovf_pulses"]
    await axi.write(SLOT_STIM_UART_BAUD_DIV, _w(STORM_DIV))
    await axi.write(SLOT_STIM_UART_CONTROL, _w(0x1 | 0x2 | (1 << 8)))
    await Timer(5, unit="us")
    await axi.write(SLOT_STIM_UART_DATA, _w(BREAKS))
    await Timer(BREAKS * 2 * STORM_DIV * 10 // 1000 + 1500, unit="us")   # 12000 x 2 bit-times x 5 clk at 10 ns
    ovf1 = await ovf_reg()
    reached, pulses, counted = n["uart_in"] - in0, n["ovf_pulses"] - pulses0, (ovf1 - ovf0) & 0xFFFFFFFF
    dut._log.info(f"DS-P2.506 overflow: UART_IN +{reached}, UART_EDGE_OVF pulses +{pulses}, EDGE_OVF_CNT_UART +{counted}")
    assert reached == 2 * BREAKS, (
        f"{reached} of {2 * BREAKS} storm edges reached UART_IN: the storm is filtered, nothing below is a witness")
    assert pulses > 0, "the pre-calibration storm reached the datalogger but its edge FIFO refused nothing"
    assert counted == pulses, (
        f"EDGE_OVF_CNT_UART rose by {counted}, but the datalogger refused {pulses} entries (UART_EDGE_OVF pulses)")


if __name__ == "__main__":
    run("test_stimulus_core_seam_zybo_uart_storm_overflow_ds_p2_506")
