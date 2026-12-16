# rr unknown-llm (AI-generated)
"""
test_stimulus_core_seam_zybo_uart_storm_filtered_ds_p2_506 — DS-P2.506.

The stimulus generator's break storm at STIM_UART_BAUD_DIV 2 (one low and one high bit-time per break) toggles the line
every 2 clk_sys. The gather's glitch filter (DS-T3.5, hw/rtl/emio/glitch_filter.vhd) passes a level only after it holds
C_STABLE = 4 clocks at 100 MHz, so no edge of that storm reaches the UART datalogger. This pins that rejection through the
REAL deepskopion_core on the Zynq wiring (tb_stimulus_core_seam_zybo.vhd): it is why the DS-P2.505 board storm left
PKT_CNT_UART and EDGE_OVF_CNT_UART unchanged.

Positive control first, same run: five normal 8N1 frames at 1 Mbaud reach the datalogger's UART_IN and PKT_CNT_UART
rises, so the storm's zero cannot come from a dead path. The storm is then proven to leave the generator (the core's
stimUartTxW toggles 24000 times) before it is proven not to arrive.

Run (from the deepskopion dir):  rr sim run test_stimulus_core_seam_zybo_uart_storm_filtered_ds_p2_506 --target targets/zybo_datalogger.yml
"""
from __future__ import annotations

import cocotb
from cocotb.triggers import Timer

from _core_seam_common import (  # noqa: E402 (sets up sys.path for sdk.* too)
    SEL_BIT_UART, SLOT_EMIO_MUX_SEL, SLOT_STIM_I2C_CONTROL, SLOT_STIM_SPI_CONTROL,
    SLOT_STIM_UART_BAUD_DIV, SLOT_STIM_UART_CONTROL, SLOT_STIM_UART_DATA, start,
)
from _zybo_seam import run

SLOT_DATALOGGER_CONFIG = 0x20
SLOT_PKT_CNT_UART = 0x00D8
SLOT_EDGE_OVF_CNT_UART = 0x012C
UART_ID = 12
CFG_DISABLE = UART_ID << 11                       # 0x6000
CFG_ENABLE_8N1 = (UART_ID << 11) | (6 << 1) | 1   # 0x600D
BAUD_DIV_NORMAL = 100                             # 1 Mbaud at the bench's 100 MHz
PAYLOAD = [0xA3, 0x5C, 0x71, 0x0F, 0xE2]
BREAKS = 12000                                    # the DS-P2.505 board storm: BAUD_DIV 2, 1 low bit-time


def _w(v: int) -> bytes:
    return (v & 0xFFFFFFFF).to_bytes(4, "little")


@cocotb.test()
async def storm_at_baud_div_2_never_reaches_the_datalogger(dut):
    axi = await start(dut)
    logger = (dut.u_core.i_datalogger_gather.GEN_UART_BLOCK
              .GEN_UART_DATALOGGERS[0].i_uart_datalogger)
    n = {"gen_tx": 0, "uart_in": 0}

    async def count(sig, key):
        while True:
            await sig.value_change
            n[key] += 1
    cocotb.start_soon(count(dut.u_core.stimUartTxW, "gen_tx"))
    cocotb.start_soon(count(logger.UART_IN, "uart_in"))

    async def reg(slot):
        return int.from_bytes((await axi.read(slot, 4)).data, "little")

    for slot in (SLOT_STIM_UART_CONTROL, SLOT_STIM_I2C_CONTROL, SLOT_STIM_SPI_CONTROL):
        await axi.write(slot, _w(0))
    await axi.write(SLOT_EMIO_MUX_SEL, _w(SEL_BIT_UART))
    await axi.write(SLOT_DATALOGGER_CONFIG, _w(CFG_DISABLE))
    await Timer(5, unit="us")
    await axi.write(SLOT_DATALOGGER_CONFIG, _w(CFG_ENABLE_8N1))
    await axi.write(SLOT_STIM_UART_BAUD_DIV, _w(BAUD_DIV_NORMAL))
    await axi.write(SLOT_STIM_UART_CONTROL, _w(0x1))
    pkt0 = await reg(SLOT_PKT_CNT_UART)
    for byte in PAYLOAD:
        await axi.write(SLOT_STIM_UART_DATA, _w(byte))
        await Timer(12, unit="us")
    await Timer(200, unit="us")
    pkt1, ovf1 = await reg(SLOT_PKT_CNT_UART), await reg(SLOT_EDGE_OVF_CNT_UART)
    gen1, in1 = n["gen_tx"], n["uart_in"]
    assert in1 > 0 and pkt1 > pkt0, (
        f"POSITIVE CONTROL FAILED: normal frames gave UART_IN {in1} edges, PKT_CNT_UART {pkt0} -> {pkt1}; "
        "a storm that does not arrive would prove nothing")

    await axi.write(SLOT_STIM_UART_CONTROL, _w(0x0))
    await axi.write(SLOT_STIM_UART_BAUD_DIV, _w(2))
    await axi.write(SLOT_STIM_UART_CONTROL, _w(0x1 | 0x2 | (1 << 8)))
    await axi.write(SLOT_STIM_UART_DATA, _w(BREAKS))
    await Timer(1500, unit="us")                   # 12000 x 2 bit-times x 2 clk at 10 ns = 0.48 ms
    pkt2, ovf2 = await reg(SLOT_PKT_CNT_UART), await reg(SLOT_EDGE_OVF_CNT_UART)
    dut._log.info(f"DS-P2.506 filtered: gen_tx +{n['gen_tx'] - gen1}, UART_IN +{n['uart_in'] - in1}, "
                  f"PKT +{pkt2 - pkt1}, EDGE_OVF +{ovf2 - ovf1}")
    assert n["gen_tx"] - gen1 == 2 * BREAKS, (
        f"the generator toggled {n['gen_tx'] - gen1} times, expected {2 * BREAKS}: the storm did not leave it")
    assert n["uart_in"] - in1 == 0, (
        f"{n['uart_in'] - in1} storm edges reached UART_IN; the DS-T3.5 glitch filter must reject 2-clk pulses")
    assert (pkt2 - pkt1, ovf2 - ovf1) == (0, 0), f"PKT +{pkt2 - pkt1}, EDGE_OVF +{ovf2 - ovf1}; expected 0, 0"


if __name__ == "__main__":
    run("test_stimulus_core_seam_zybo_uart_storm_filtered_ds_p2_506")
