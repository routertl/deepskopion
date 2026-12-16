# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
DS-T3.54: does the uart_datalogger edge FIFO drop edges silently after calibration?

The edge FIFO (i_fifo_buffer, 2^10 entries) is written on every detected edge with no FULL gate (pr_store_edges).
After calibration pr_fsm_read_fifo_uart moves edges into i_uart_streamer's playback FIFO until its PROG_FULL
(streamFull). The playback spends max(distance, 3) CLKs per edge, distance in prescaled ticks (one tick per
C_PRESCALER CLKs), so it drains a clean UART stream faster than it arrives at C_PRESCALER >= 2.

  A. clean 1 Mbaud stream, consumer ready: FULL never asserts (a rejected write needs FULL), every byte comes out,
     the per-byte latency does not drift (a replay slower than arrival would);
  B. consumer not ready (UART_MSG_RDY low) after the CONFIG handshake (DS-T2.103): the presented frame is held, the
     back-pressure reaches the playback (streamFull) and then the edge FIFO (FULL), every refused write pulses
     UART_EDGE_OVF, and the bytes delivered after RDY returns are a byte-exact prefix of the payload;
  C. an edge storm after calibration (the line toggles every 2 CLKs, faster than the 3 CLKs the playback needs per
     edge; T5 rv-b27ac6ca77): the FIFO fills and refuses entries; every refused entry gives one UART_EDGE_OVF pulse on
     the clock after the refusal. The per-clock ledger (edge_fifo_ledger_ds_t3_54) scores every clock against the
     FIFO's own RAM write enable first;
  E. arming the logger while the line already toggles: writes reach the FIFO during its RST_BUSY window; they are
     dropped by fifo_sync, not refused, and give no pulse (stated in the EDGE_OVF_CNT_UART description).

Case D (a long idle, then a dense burst while calibration replays the saturated first interval, at 50 MHz) is
test_edge_fifo_calib_50mhz_ds_t3_54.py (its own clock and generics).
"""

import os
import sys
import random
from pathlib import Path

if not (os.environ.get("COCOTB_RANDOM_SEED") or os.environ.get("RANDOM_SEED")):
    os.environ["COCOTB_RANDOM_SEED"] = "0"

import cocotb
from cocotb.triggers import ClockCycles, Edge, RisingEdge, ReadOnly, Timer
from cocotb.utils import get_sim_time

current_dir = Path(__file__).resolve().parent
import sim.cocotb
_sdk_file = getattr(sim.cocotb, "__file__", None)
sdk_cocotb_path = Path(_sdk_file).parent if _sdk_file else Path(list(sim.cocotb.__path__)[0])
if sdk_cocotb_path.exists():
    sys.path.insert(0, str(sdk_cocotb_path))
sys.path.insert(0, str(current_dir))

from engine.simulation import run_simulation
from uart_datalogger_test_utils import (
    GENERICS, CUSTOM_LIBRARIES, PERIOD_NS, setup_dut, apply_config, UartDataloggerMsgReassembler,
)
from rr_cocotb_tb.drivers.uart_master import UartSource
from edge_fifo_ledger_ds_t3_54 import EdgeFifoLedger
from sdk.cocotb_helpers import requires

BAUD_RATE = 1_000_000
DATA_BITS = 8
CAL_BYTES = 150
STREAM_BYTES = int(os.environ.get("DS_T3_54_STREAM_BYTES", "3000"))
FIFO_ENTRIES = 1 << 10   # uart_pkg.C_FIFO_DEPTH = 10
MSG_TYPE_CONFIG = 0b001


class RiseCounter:
    """Counts rises of a 1-bit signal and remembers whether it was already high when watching started."""

    def __init__(self, sig):
        self.sig = sig
        self.rises = 0
        self.high_at_start = None

    async def run(self):
        v = self.sig.value
        self.high_at_start = int(v) if v.is_resolvable else 0
        while True:
            await RisingEdge(self.sig)
            self.rises += 1

    def ever_high(self) -> bool:
        return bool(self.high_at_start) or self.rises > 0


async def _calibrate(dut, uart):
    await uart.write_bytes([random.randint(0, 255) for _ in range(CAL_BYTES)])
    for _ in range(400):
        if int(dut.calibrationDone_r.value) == 1:
            # calibrationDone_r also rises on a failed calibration (T5 rv-2a38951a7b): require the lock itself
            assert int(dut.calibrationFail_r.value) == 0, "positive control failed: calibration ended FAILED"
            return
        await ClockCycles(dut.CLK, 100)
    assert False, "positive control failed: calibration never locked, nothing after this would be evidence"


async def _peak_tracker(dut, box):
    while True:
        await Edge(dut.fifoUartDataCnt)
        await ReadOnly()
        v = dut.fifoUartDataCnt.value
        if v.is_resolvable:
            box["peak"] = max(box["peak"], int(v))


@cocotb.test()
async def test_a_long_stream_keeps_every_edge(dut):
    """Case A: consumer always ready, STREAM_BYTES back-to-back bytes after calibration."""
    await setup_dut(dut)
    await apply_config(dut, GENERICS["G_UART_DEV_ID"])
    await ClockCycles(dut.CLK, 100)
    reasm = UartDataloggerMsgReassembler(DATA_BITS, dut._log)
    out_times = []

    async def collect():
        while True:   # data frames are single-cycle MSG_VLD pulses; RDY is held high in this case
            await RisingEdge(dut.UART_MSG_VLD)
            await ReadOnly()
            if int(dut.UART_MSG_RDY.value) == 1:
                before = len(reasm.get_results())
                reasm.push(int(dut.UART_MSG_OUT.value))
                out_times.extend([get_sim_time("ns")] * (len(reasm.get_results()) - before))

    cocotb.start_soon(collect())
    box = {"peak": 0}
    cocotb.start_soon(_peak_tracker(dut, box))
    uart = UartSource(dut.UART_IN, baud=BAUD_RATE, bits=DATA_BITS, stop_bits=1, parity="none")
    await _calibrate(dut, uart)
    cal_peak, box["peak"] = box["peak"], 0
    full = RiseCounter(dut.fifoUartFull)
    sfull = RiseCounter(dut.streamFull)
    cocotb.start_soon(full.run()); cocotb.start_soon(sfull.run())
    payload = [random.randint(0, 255) for _ in range(STREAM_BYTES)]
    t_start = get_sim_time("ns")
    await uart.write_bytes(payload)
    t_end = get_sim_time("ns")
    await Timer(15, unit="ms")
    got = reasm.get_results()
    byte_ns = (t_end - t_start) / STREAM_BYTES
    n_out = len(got)
    lat = [out_times[n_out - STREAM_BYTES + k] - (t_start + (k + 1) * byte_ns) for k in range(STREAM_BYTES)] \
        if n_out >= STREAM_BYTES else []
    # the last byte's frame is closed by the end-of-stream idle timeout (about 15 us), not by a following edge
    drift = (max(lat[:-1]) - lat[0]) if len(lat) > 1 else float("nan")
    lat_s = (f"first {lat[0]:.0f} ns, middle {lat[len(lat) // 2]:.0f} ns, drift {drift:.0f} ns" if lat
             else "no latency (too few bytes out)")
    dut._log.info(f"DS-T3.54 A: sent {CAL_BYTES}+{STREAM_BYTES} bytes, reassembled {n_out}; edge FIFO peak of this "
                  f"run: {cal_peak} during calibration, {box['peak']}/{FIFO_ENTRIES} after; FULL high at start "
                  f"{full.high_at_start}, rises {full.rises}; streamFull rises {sfull.rises}; byte {byte_ns:.0f} ns; "
                  f"{lat_s}")
    assert cal_peak > 0, "presence control failed: the data count never rose while calibration buffered edges"
    assert n_out >= STREAM_BYTES, f"positive control failed: only {n_out} bytes came out"
    assert not full.ever_high(), "the edge FIFO was FULL after calibration: writes may have been rejected"
    assert got[-STREAM_BYTES:] == payload, "payload bytes lost or changed after calibration"
    assert abs(drift) < 2 * byte_ns, f"latency drifted {drift} ns over {STREAM_BYTES} bytes: the replay is not " \
        "keeping pace with arrival, so a longer stream would back up into the edge FIFO"


async def _first_rise(sig, box, key):
    """Records the simulation time (ns) of the first rise of a 1-bit signal in box[key]."""
    await RisingEdge(sig)
    box[key] = get_sim_time("ns")


@cocotb.test()
@requires("UART-REQ-21")
async def test_consumer_backpressure_holds_the_frame_and_fills_the_edge_fifo(dut):
    """Case B (DS-T2.103): UART_MSG_RDY held low after the CONFIG handshake while 500 bytes arrive.

    A frame the consumer has not taken is held, not re-emitted or dropped; the replay pauses, so the back-pressure
    reaches the playback FIFO (streamFull) and then the edge FIFO (FULL); every write the full edge FIFO refuses
    gives one UART_EDGE_OVF pulse. When RDY returns, the bytes that come out are a byte-exact prefix of the payload.
    500 bytes are about 2750 edges, more than the about 2040 entries of edge FIFO (1024) plus playback FIFO (FULL at
    1018 of 1024), so some bytes must be refused (the positive control). Before DS-T2.103 this case asserted the opposite: the whole payload was
    presented while RDY was low, and so lost by any consumer that was not ready.
    """
    await setup_dut(dut)
    await apply_config(dut, GENERICS["G_UART_DEV_ID"])
    await ClockCycles(dut.CLK, 100)
    handshake = {"config": False}
    held_values = set()
    rdy_low = {"on": False}
    held = {"first": None, "broken": []}     # the first word presented while RDY is low; any later fall or change
    delivered = UartDataloggerMsgReassembler(DATA_BITS, dut._log)

    async def watch():
        while True:
            await RisingEdge(dut.CLK)
            await ReadOnly()
            if rdy_low["on"]:
                vld_now, out_now = int(dut.UART_MSG_VLD.value), int(dut.UART_MSG_OUT.value)
                if held["first"] is None:
                    if vld_now == 1:
                        held["first"] = out_now
                elif vld_now != 1 or out_now != held["first"]:
                    held["broken"].append((get_sim_time("ns"), vld_now, out_now))
            if int(dut.UART_MSG_VLD.value) != 1:
                continue
            v = int(dut.UART_MSG_OUT.value)
            rdy = int(dut.UART_MSG_RDY.value)
            if rdy == 1 and ((v >> 24) & 0x7) == MSG_TYPE_CONFIG:
                handshake["config"] = True
            if rdy_low["on"]:
                held_values.add(v)
            elif rdy == 1 and handshake["config"] and ((v >> 24) & 0x7) != MSG_TYPE_CONFIG:
                delivered.push(v)       # a transfer: VLD and RDY on the same clock

    uart = UartSource(dut.UART_IN, baud=BAUD_RATE, bits=DATA_BITS, stop_bits=1, parity="none")
    cocotb.start_soon(watch())
    await _calibrate(dut, uart)
    for _ in range(200):
        if handshake["config"]:
            break
        await ClockCycles(dut.CLK, 100)
    assert handshake["config"], "positive control failed: no CONFIG frame was taken after calibration"
    await ClockCycles(dut.CLK, 2000)
    before = len(delivered.get_results())
    rises = {}
    cocotb.start_soon(_first_rise(dut.streamFull, rises, "streamFull"))
    cocotb.start_soon(_first_rise(dut.fifoUartFull, rises, "FULL"))
    ledger = EdgeFifoLedger(dut, dut.CLK)
    cocotb.start_soon(ledger.run())
    await RisingEdge(dut.CLK)
    t_ledger0 = get_sim_time("ns")           # ledger cycle 0 (it samples on every rising edge from here)
    dut.UART_MSG_RDY.value = 0
    rdy_low["on"] = True
    payload = [random.randint(0, 255) for _ in range(500)]
    t_pay0 = get_sim_time("ns")
    await uart.write_bytes(payload)
    byte_ns = (get_sim_time("ns") - t_pay0) / len(payload)
    await Timer(1, unit="ms")
    rdy_low["on"] = False
    dut.UART_MSG_RDY.value = 1
    await Timer(8, unit="ms")          # the held edges replay in real time: about 370 bytes at 10 us each
    ledger.stop()
    await ClockCycles(dut.CLK, 2)
    got = delivered.get_results()[before:]
    dut._log.info(f"DS-T2.103 B: RDY low for {len(payload)} bytes; {len(held_values)} distinct value(s) presented while low; "
                  f"streamFull first rise {rises.get('streamFull')} ns, FULL {rises.get('FULL')} ns; "
                  f"{len(got)} bytes delivered after RDY returned; {ledger.summary()}")
    assert len(held_values) <= 1, (f"{len(held_values)} different frames were presented while the consumer was not "
                                   "ready: a frame was not held stable until taken")
    assert held["first"] is not None, "positive control failed: no frame was presented while the consumer was not ready"
    assert not held["broken"], (f"the presented frame fell or changed before the consumer took it: "
                                f"{held['broken'][:4]}")
    assert "streamFull" in rises, "consumer back-pressure never reached the playback (streamFull never rose)"
    assert "FULL" in rises, "the edge FIFO never filled: the replay did not pause, so frames were not held"
    assert rises["streamFull"] <= rises["FULL"], "the edge FIFO filled before the playback FIFO"
    ledger.assert_control()
    assert ledger.refused > 0, f"positive control failed: no write was refused. {ledger.summary()}"
    ledger.assert_pulse()
    assert ledger.pulses == ledger.refused - ledger._last_refused > 0, (
        f"UART_EDGE_OVF pulsed {ledger.pulses} times for {ledger.refused} refused entries")
    # k: the byte that holds the first refused edge, from the ledger's first refusal on the driven byte grid (an
    # edge reaches the FIFO a few clocks after the line, well inside one 10 us byte). Bytes 0..k-1 were captured
    # whole and must arrive byte-exact; byte k is the only one allowed to be missing or altered; nothing after it.
    t_refusal = t_ledger0 + ledger.first_refusal_cycle * PERIOD_NS
    k = int((t_refusal - t_pay0) // byte_ns)
    dut._log.info(f"DS-T2.103 B: first refusal at {t_refusal:.0f} ns, byte {k} of the burst; {len(got)} delivered")
    assert 0 < k < len(payload), f"the first refused edge maps to byte {k}, outside the burst"
    assert got[:k] == payload[:k], (f"bytes before the first refused edge are not delivered byte-exact: first "
                                    f"difference at {next(i for i, (a, b) in enumerate(zip(got, payload)) if a != b)}"
                                    if any(a != b for a, b in zip(got[:k], payload[:k])) else
                                    f"only {len(got)} bytes delivered, {k} expected intact")
    assert len(got) in (k, k + 1), f"{len(got)} bytes delivered; expected {k} intact plus at most the boundary byte"


@cocotb.test()
@requires("UART-REQ-20")
async def test_an_edge_storm_after_calibration_loses_no_edge_silently(dut):
    """Case C: the line toggles every 2 CLKs for STORM_EDGES edges after calibration."""
    await setup_dut(dut)
    await apply_config(dut, GENERICS["G_UART_DEV_ID"])
    await ClockCycles(dut.CLK, 100)
    uart = UartSource(dut.UART_IN, baud=BAUD_RATE, bits=DATA_BITS, stop_bits=1, parity="none")
    await _calibrate(dut, uart)
    await ClockCycles(dut.CLK, 2000)
    # the storm is deliberately not UART: retire the source's strict line monitor first (its bit-time sampling
    # aliases a 2-CLK toggle to a constant level and reports a line break)
    uart.close()
    ledger = EdgeFifoLedger(dut, dut.CLK)
    cocotb.start_soon(ledger.run())
    await ClockCycles(dut.CLK, 10)
    storm_edges = int(os.environ.get("DS_T3_54_STORM_EDGES", "12000"))
    level = 1
    for _ in range(storm_edges):
        level ^= 1
        dut.UART_IN.value = level
        await ClockCycles(dut.CLK, 2)
    dut.UART_IN.value = 1
    await Timer(200, unit="us")
    ledger.stop()
    await ClockCycles(dut.CLK, 2)
    dut._log.info(f"DS-T3.54 C: storm of {storm_edges} edges, one per 2 CLKs: {ledger.summary()}")
    ledger.assert_control()
    assert ledger.writes > 0, "positive control failed: the storm wrote no edge into the FIFO"
    assert ledger.refused > 0, f"the storm never filled the edge FIFO, so nothing here tests the pulse. {ledger.summary()}"
    assert ledger.w_full_wr_rd > 0, f"no cycle refused a write while a read was accepted. {ledger.summary()}"
    assert ledger.w_stall_wr > 0, (f"no write arrived while the playback (streamFull) stalled the reader on a non-empty "
                                   f"FIFO, so the storm did not exercise the backpressure it is for. {ledger.summary()}")
    assert int(dut.calibrationFail_r.value) == 0, "calibration reads FAILED after the storm"
    ledger.assert_pulse()
    assert ledger.pulses == ledger.refused - ledger._last_refused > 0, (
        f"UART_EDGE_OVF pulsed {ledger.pulses} times for {ledger.refused} refused entries")


@cocotb.test()
@requires("UART-REQ-20")
async def test_writes_in_the_reset_window_are_dropped_not_counted(dut):
    """Case E: the line toggles every 2 CLKs before and while the logger is armed."""
    await setup_dut(dut)
    ledger = EdgeFifoLedger(dut, dut.CLK)
    cocotb.start_soon(ledger.run())

    async def toggle():
        level = 1
        while True:
            level ^= 1
            dut.UART_IN.value = level
            await ClockCycles(dut.CLK, 2)

    t = cocotb.start_soon(toggle())
    await ClockCycles(dut.CLK, 50)
    await apply_config(dut, GENERICS["G_UART_DEV_ID"])
    await ClockCycles(dut.CLK, 200)
    t.cancel()
    dut.UART_IN.value = 1
    await ClockCycles(dut.CLK, 20)
    ledger.stop()
    await ClockCycles(dut.CLK, 2)
    dut._log.info(f"DS-T3.54 E: armed during a 2-CLK toggle: {ledger.summary()}")
    ledger.assert_control()
    assert ledger.w_wr_busy > 0, (f"no write reached the FIFO during RST_BUSY, so this case shows nothing about the "
                                  f"reset window. {ledger.summary()}")
    assert ledger.busy_drops == ledger.w_wr_busy
    ledger.assert_pulse()
    assert ledger.pulses == ledger.refused - ledger._last_refused, (
        f"UART_EDGE_OVF pulsed {ledger.pulses} times for {ledger.refused} refused entries (RST_BUSY drops "
        f"{ledger.busy_drops} must not pulse)")


def main():
    run_simulation(
        top_level="uart_datalogger",
        module="test_edge_fifo_backlog_ds_t3_54",
        top_level_lang="vhdl",
        generics=GENERICS,
        waves=False,
        verbose=True,
        work_lib="tich",
        custom_libraries=CUSTOM_LIBRARIES,
    )


if __name__ == "__main__":
    main()
