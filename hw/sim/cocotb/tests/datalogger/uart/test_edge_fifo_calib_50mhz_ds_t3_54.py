# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
DS-T3.54 case D: a long idle after arming, then a dense burst while calibration runs, at 50 MHz (prescaler 2, the
DE25 clock).

Before calibration nothing reads the edge FIFO (pr_fsm_read_fifo_uart waits for calibrationDone_r), but every edge is
still written into it. Calibration replays the buffered edges (BRAM, 1/8 of the depth) including the first
interval, which after a long idle carries the saturated distance; at 50 MHz and prescaler 2 that replay alone takes
about 1.31 ms (T5 rv-b27ac6ca77), longer than a 1 Mbaud 0x55 burst (an edge every bit, about one per us) needs to
fill the 1024-entry FIFO, so the FIFO refuses entries. Every refused entry gives one UART_EDGE_OVF pulse on the clock
after the refusal; the per-clock ledger (edge_fifo_ledger_ds_t3_54) scores every clock against the FIFO's own RAM
write enable first. This is a 50 MHz regression only: the DE25 core runs the gather at 100 MHz, so it is not
product evidence for the DE25 (the 100 MHz witness at the gather input is test_edge_ovf_cnt_ds_t3_54).
"""

import os
import sys
from pathlib import Path

if not (os.environ.get("COCOTB_RANDOM_SEED") or os.environ.get("RANDOM_SEED")):
    os.environ["COCOTB_RANDOM_SEED"] = "0"

import cocotb
from cocotb.triggers import ClockCycles, RisingEdge, Timer
from cocotb.utils import get_sim_time

current_dir = Path(__file__).resolve().parent
import sim.cocotb
_sdk_file = getattr(sim.cocotb, "__file__", None)
sdk_cocotb_path = Path(_sdk_file).parent if _sdk_file else Path(list(sim.cocotb.__path__)[0])
if sdk_cocotb_path.exists():
    sys.path.insert(0, str(sdk_cocotb_path))
sys.path.insert(0, str(current_dir))

from engine.simulation import run_simulation
from uart_datalogger_test_utils import CUSTOM_LIBRARIES, apply_config
from rr_cocotb_tb.drivers.uart_master import UartSource
from rr_cocotb_tb.env import TbEnv as Tb
from edge_fifo_ledger_ds_t3_54 import EdgeFifoLedger
from sdk.cocotb_helpers import requires

GENERICS_50 = {"G_SYSTEM_CLK_FREQ": 50_000_000, "G_UART_DEV_ID": 23}
PERIOD_NS_50 = 20
IDLE_MS = int(os.environ.get("DS_T3_54_IDLE_MS", "5"))
BURST_BYTES = int(os.environ.get("DS_T3_54_BURST_BYTES", "600"))
TIMEOUT_BURST_BYTES = int(os.environ.get("DS_T3_54_TIMEOUT_BURST_BYTES", "150"))


@cocotb.test()
@requires("UART-REQ-20")
async def test_a_dense_burst_during_calibration_loses_no_edge_silently(dut):
    tb = Tb(dut, clk="CLK", rst="RST", period_ns=PERIOD_NS_50)
    await tb.start_clock()
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0
    dut.UART_MSG_RDY.value = 1
    dut.UART_IN.value = 1
    await tb.reset()
    await apply_config(dut, GENERICS_50["G_UART_DEV_ID"])
    await Timer(IDLE_MS, unit="ms")          # long idle after arming: the first interval saturates
    ledger = EdgeFifoLedger(dut, dut.CLK)
    cocotb.start_soon(ledger.run())
    await ClockCycles(dut.CLK, 10)
    uart = UartSource(dut.UART_IN, baud=1_000_000, bits=8, stop_bits=1, parity="none")
    t0 = get_sim_time("ns")
    at_cal = {}

    async def watch_cal():
        await RisingEdge(dut.calibrationDone_r)
        at_cal["t"] = get_sim_time("ns")
        at_cal["refused"] = ledger.refused          # refusals counted before calibration completed
    cocotb.start_soon(watch_cal())
    await uart.write_bytes([0x55] * BURST_BYTES)   # 0x55 8N1: a level change on every bit
    for _ in range(2000):
        if "t" in at_cal:
            break
        await ClockCycles(dut.CLK, 50)
    t_cal = at_cal.get("t")
    await Timer(200, unit="us")
    ledger.stop()
    await ClockCycles(dut.CLK, 2)
    cal = f"{(t_cal - t0) / 1e6:.3f} ms after the burst start" if t_cal is not None else "never"
    dut._log.info(f"DS-T3.54 D: 50 MHz, idle {IDLE_MS} ms, {BURST_BYTES} bytes 0x55; calibration done {cal} "
                  f"(refused before it: {at_cal.get('refused')}); "
                  f"{ledger.summary()}")
    ledger.assert_control()
    assert ledger.writes > 0, "positive control failed: the burst wrote no edge into the FIFO"
    assert t_cal is not None and int(dut.calibrationFail_r.value) == 0, (
        f"calibration did not complete (or failed), so this is not the before-calibration path. {ledger.summary()}")
    assert at_cal["refused"] > 0, (f"no entry was refused before calibration completed ({at_cal['refused']}), so this "
                                   f"is not the nothing-reads-before-calibration path. {ledger.summary()}")
    assert ledger.refused > 0, f"the burst never filled the edge FIFO, so nothing here tests the pulse. {ledger.summary()}"
    assert ledger.w_full_no_wr > 0, f"no cycle was FULL without a write. {ledger.summary()}"
    ledger.assert_pulse()
    assert ledger.pulses == ledger.refused - ledger._last_refused > 0, (
        f"UART_EDGE_OVF pulsed {ledger.pulses} times for {ledger.refused} refused entries")


@cocotb.test()
@requires("UART-REQ-20")
async def test_an_idle_timeout_entry_while_full_is_refused_and_counted(dut):
    """A burst (TIMEOUT_BURST_BYTES, about 1.5 ms) fills the FIFO; calibration completes once the line idles, and the
    reader moves the buffered edges into i_uart_streamer's playback FIFO while the playback replays the saturated first
    entry for about 1.31 ms. Inside that window a dense toggle (one edge every 10 CLKs, 3000 edges, about 600 us) fills
    the playback FIFO and then the edge FIFO, and when the line idles the idle timeout entry (pr_timeout_idle) is written
    into a FULL edge FIFO: a refused entry that is not an edge, counted like one. (Measured: a second burst of 5 UART
    bytes was absorbed by the playback FIFO and every entry was accepted.)"""
    tb = Tb(dut, clk="CLK", rst="RST", period_ns=PERIOD_NS_50)
    await tb.start_clock()
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0
    dut.UART_MSG_RDY.value = 1
    dut.UART_IN.value = 1
    await tb.reset()
    await apply_config(dut, GENERICS_50["G_UART_DEV_ID"])
    await Timer(IDLE_MS, unit="ms")
    ledger = EdgeFifoLedger(dut, dut.CLK)
    cocotb.start_soon(ledger.run())
    await ClockCycles(dut.CLK, 10)
    uart = UartSource(dut.UART_IN, baud=1_000_000, bits=8, stop_bits=1, parity="none")
    await uart.write_bytes([0x55] * TIMEOUT_BURST_BYTES)
    for _ in range(4000):
        if int(dut.calibrationDone_r.value) == 1:
            break
        await ClockCycles(dut.CLK, 50)
    assert int(dut.calibrationDone_r.value) == 1, "calibration did not complete after the first burst"
    uart.close()                                   # the toggle below is not UART: retire the strict line monitor
    await ClockCycles(dut.CLK, 500)                # 10 us: inside the 1.31 ms replay of the saturated first entry
    level = 1
    for _ in range(3000):
        level ^= 1
        dut.UART_IN.value = level
        await ClockCycles(dut.CLK, 10)
    dut.UART_IN.value = 1
    await Timer(2, unit="ms")
    ledger.stop()
    await ClockCycles(dut.CLK, 2)
    dut._log.info(f"DS-T3.54 D2: 50 MHz, idle {IDLE_MS} ms, {TIMEOUT_BURST_BYTES} bytes 0x55: {ledger.summary()}")
    ledger.assert_control()
    assert ledger.w_timeout_full > 0, (f"the idle timeout entry never met a FULL FIFO, so this case shows nothing "
                                       f"about non-edge refusals. {ledger.summary()}")
    ledger.assert_pulse()
    assert ledger.pulses == ledger.refused - ledger._last_refused > 0, (
        f"UART_EDGE_OVF pulsed {ledger.pulses} times for {ledger.refused} refused entries")


def main():
    run_simulation(
        top_level="uart_datalogger",
        module="test_edge_fifo_calib_50mhz_ds_t3_54",
        top_level_lang="vhdl",
        generics=GENERICS_50,
        waves=False,
        verbose=True,
        work_lib="tich",
        custom_libraries=CUSTOM_LIBRARIES,
    )


if __name__ == "__main__":
    main()
