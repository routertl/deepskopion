# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""DS-T3.54: EDGE_OVF_CNT_UART (0x012C) is read-only in the generated inner regbank.

In deepskopion_core the slot is reloaded from the gather every clock (REGS_IN valid = '1'). The inner regbank applies
the AXI write first and the FPGA load after it in the same process, so the load masks a write on the same clock, and
BRESP is OKAY either way: a core-level "write, then read unchanged" cannot tell a read-only slot from a writable one.
Here the FPGA load is idle while the AXI write lands (tb_regbank_ro_ds_t3_54).

  * positive controls: a value loaded through REGS_IN reads back at 0x012C (the load and the read path work), and a
    write to the RW register DATALOGGER_CONFIG (0x0020) reads back (the write path works), so the RO result below is
    not a dead bus;
  * read-only: with the load idle, a full-strobe AXI write of another value to 0x012C leaves the loaded value.
    Mutant: making the slot writable (C_READ_ONLY bit for word 75 = '0' in system_regbank_pkg) must turn this red.
"""
from __future__ import annotations

from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

EDGE_OVF_CNT_UART = 0x012C
DATALOGGER_CONFIG = 0x0020


async def axil_write(dut, addr: int, data: int):
    dut.S_AXI_AWADDR.value = addr
    dut.S_AXI_AWVALID.value = 1
    dut.S_AXI_WDATA.value = data
    dut.S_AXI_WSTRB.value = 0xF
    dut.S_AXI_WVALID.value = 1
    dut.S_AXI_BREADY.value = 1
    aw = w = False
    for _ in range(100):
        await RisingEdge(dut.CLK)
        if not aw and int(dut.S_AXI_AWREADY.value):
            dut.S_AXI_AWVALID.value = 0
            aw = True
        if not w and int(dut.S_AXI_WREADY.value):
            dut.S_AXI_WVALID.value = 0
            w = True
        if aw and w:
            break
    assert aw and w, f"write to {addr:#06x} was never accepted"
    for _ in range(100):
        if int(dut.S_AXI_BVALID.value):
            break
        await RisingEdge(dut.CLK)
    assert int(dut.S_AXI_BVALID.value), f"no write response for {addr:#06x}"
    await RisingEdge(dut.CLK)


async def axil_read(dut, addr: int) -> int:
    dut.S_AXI_ARADDR.value = addr
    dut.S_AXI_ARVALID.value = 1
    dut.S_AXI_RREADY.value = 1
    for _ in range(100):
        await RisingEdge(dut.CLK)
        if int(dut.S_AXI_ARREADY.value):
            dut.S_AXI_ARVALID.value = 0
            break
    for _ in range(100):
        if int(dut.S_AXI_RVALID.value):
            break
        await RisingEdge(dut.CLK)
    assert int(dut.S_AXI_RVALID.value), f"no read data for {addr:#06x}"
    v = int(dut.S_AXI_RDATA.value)
    await RisingEdge(dut.CLK)
    return v


@cocotb.test()
async def test_edge_ovf_cnt_uart_is_read_only_in_the_inner_regbank(dut):
    cocotb.start_soon(Clock(dut.CLK, 10, units="ns").start())
    for s in ("S_AXI_AWVALID", "S_AXI_WVALID", "S_AXI_ARVALID", "S_AXI_BREADY", "S_AXI_RREADY", "LOAD_VALID"):
        getattr(dut, s).value = 0
    dut.S_AXI_AWADDR.value = 0
    dut.S_AXI_ARADDR.value = 0
    dut.S_AXI_WDATA.value = 0
    dut.S_AXI_WSTRB.value = 0
    dut.LOAD_DATA.value = 0
    dut.RST.value = 1
    await ClockCycles(dut.CLK, 10)
    dut.RST.value = 0
    await ClockCycles(dut.CLK, 20)

    loaded = 0x1234_5678
    dut.LOAD_DATA.value = loaded
    dut.LOAD_VALID.value = 1
    await RisingEdge(dut.CLK)
    dut.LOAD_VALID.value = 0
    dut.LOAD_DATA.value = 0
    await ClockCycles(dut.CLK, 2)
    got = await axil_read(dut, EDGE_OVF_CNT_UART)
    assert got == loaded, f"positive control: the REGS_IN load reads back {got:#010x}, expected {loaded:#010x}"

    await axil_write(dut, DATALOGGER_CONFIG, 0x0000_0A5A)
    got = await axil_read(dut, DATALOGGER_CONFIG)
    assert got == 0x0000_0A5A, f"positive control: RW DATALOGGER_CONFIG reads back {got:#010x} after a write"

    await axil_write(dut, EDGE_OVF_CNT_UART, 0xDEAD_BEEF)
    got = await axil_read(dut, EDGE_OVF_CNT_UART)
    assert got == loaded, (f"EDGE_OVF_CNT_UART is writable from AXI: reads {got:#010x} after a write of 0xDEADBEEF, "
                           f"loaded {loaded:#010x}")


if __name__ == "__main__":
    from engine.simulation import run_simulation

    root = Path(__file__).resolve().parents[7]
    rtl = root / "hw" / "rtl"
    run_simulation(
        top_level="tb_regbank_ro_ds_t3_54",
        module="test_regbank_ro_ds_t3_54",
        top_level_lang="vhdl",
        waves=False,
        verbose=True,
        work_lib="tich",
        custom_libraries={
            "tich": [
                str(rtl / "pkg" / "rom_info_pkg.vhd"),
                str(rtl / "pkg" / "system_regbank_pkg.vhd"),
                str(rtl / "regbank" / "system_regbank.vhd"),
                str(root / "hw" / "sim" / "tb_regbank_ro_ds_t3_54.vhd"),
            ],
        },
    )
