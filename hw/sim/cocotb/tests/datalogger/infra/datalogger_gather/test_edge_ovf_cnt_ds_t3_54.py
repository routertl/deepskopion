# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""DS-T3.54: EDGE_OVF_CNT_UART end to end at 100 MHz, from the capture pins to an AXI read of 0x012C.

Bench: tb_datalogger_mix_sweep (deepskopion_core with its generated datalogger_gather) on a two-UART mix (ids 1 and 2
on logical capture pins 0 and 1), G_SYS_CLK 100 MHz, so C_PRESCALER is 4 as on every shipped target.

Stimulus (a filter-passable dense line): after arming, the line idles IDLE_US = 400 us (longer than the ~327 us the
distance counter needs to saturate), then toggles once every EDGE_CLKS = 8 CLKs (each
level is stable for 8 samples, so the gather's 4-sample glitch filter passes every edge, and 2 prescaled ticks, so the
logger detects every edge). Nothing reads the edge FIFO until calibration is done, and after a long idle the first
replayed interval is saturated, so the 1024-entry FIFO fills and refuses entries. This is the positive witness the
counter is checked on; it is required first: each phase asserts a non-zero per-lane refusal count from the per-clock
ledger (edge_fifo_ledger_ds_t3_54, scored against the FIFO's own RAM write enable) before anything is read back.

Phases, each checked every clock (the gather's uartOvfCnt_r grows by exactly the number of lanes that pulsed on the
clock before) and by AXI reads of EDGE_OVF_CNT_UART (0x012C) against the ledgers' totals:
  1. lane of id 1 alone   -> the other lane never pulses; 0x012C == lane-1 refusals;
  2. lane of id 2 alone   -> 0x012C grows by lane-2 refusals only (a gather wired [lane0, lane0] fails here);
  3. both lanes, identical stimulus on the same clocks -> at least one clock adds 2 (two refusals summed in one cycle).
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge, Timer
from sdk.cocotb_helpers import requires

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ds_mix_sweep_helpers", HERE / "test_datalogger_mix_sweep.py")
mix = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mix)
sys.path.insert(0, str(mix.DEEPSKOPION_ROOT / "hw" / "sim" / "cocotb" / "tests" / "datalogger" / "uart"))
from edge_fifo_ledger_ds_t3_54 import EdgeFifoLedger  # noqa: E402

PROFILE_NAME = "ds_t3_54_two_uart"
PROFILE = {"dataloggers": {"i2c": 0, "uart": 2, "spi": 0, "jtag": 0, "edge": 0}}
EDGE_OVF_CNT_UART = 0x012C
DATALOGGER_CONFIG = 0x0020
EDGE_CLKS = 8
IDLE_US = int(os.environ.get("DS_T3_54_IDLE_US", "400"))
STORM_EDGES = int(os.environ.get("DS_T3_54_GATHER_EDGES", "6000"))
DRAIN_US = int(os.environ.get("DS_T3_54_DRAIN_US", "400"))


def _bit(sig) -> int:
    v = sig.value
    return int(v) if v.is_resolvable else 0


class GatherSum:
    """Every clock: uartOvfCnt_r(k) - uartOvfCnt_r(k-1) must equal the lanes' pulses at k-1."""

    def __init__(self, dut, gather, lanes):
        self.dut, self.g, self.lanes = dut, gather, lanes
        self.running = False
        self.mismatch = []
        self.adds = {0: 0, 1: 0, 2: 0}

    async def run(self):
        self.running = True
        prev_cnt = prev_sum = None
        while self.running:
            await RisingEdge(self.dut.CLK)
            await ReadOnly()
            cnt = int(self.g.uartOvfCnt_r.value)
            s = sum(_bit(h.UART_EDGE_OVF) for h in self.lanes)
            if prev_cnt is not None:
                d = (cnt - prev_cnt) & 0xFFFFFFFF
                if d != prev_sum and len(self.mismatch) < 10:
                    self.mismatch.append((d, prev_sum))
                self.adds[d] = self.adds.get(d, 0) + 1
            prev_cnt, prev_sum = cnt, s

    def stop(self):
        self.running = False


async def _storm(dut, pins: list[int], idle_pins: int):
    """Toggle the given capture pins together, one edge every EDGE_CLKS clocks, then return them high."""
    mask = sum(1 << p for p in pins)
    level = mask
    for _ in range(STORM_EDGES):
        level ^= mask
        dut.CAPTURE_PINS.value = idle_pins & ~mask | level
        await ClockCycles(dut.CLK, EDGE_CLKS)
    dut.CAPTURE_PINS.value = idle_pins


async def _phase(dut, tag, ids, pins, lanes_by_id, idle_pins):
    ledgers = {i: EdgeFifoLedger(h, dut.CLK, f"lane id {i}") for i, h in lanes_by_id.items()}
    for led in ledgers.values():
        cocotb.start_soon(led.run())
    for i in ids:
        await mix.axil_write(dut, DATALOGGER_CONFIG, (i << 11) | 0x01)
    await Timer(IDLE_US, unit="us")
    await _storm(dut, pins, idle_pins)
    await Timer(DRAIN_US, unit="us")
    for i in ids:
        await mix.axil_write(dut, DATALOGGER_CONFIG, (i << 11) | 0x00)
    await ClockCycles(dut.CLK, 50)
    for led in ledgers.values():
        led.stop()
    await ClockCycles(dut.CLK, 2)
    for i, led in ledgers.items():
        dut._log.info(f"DS-T3.54 {tag}: {led.summary()}")
        led.assert_control()
        led.assert_pulse()
    for i in ids:   # the positive witness, before any readback is believed
        assert ledgers[i].refused > 0, (f"{tag}: lane id {i} refused nothing, so this phase cannot test the counter. "
                                        f"{ledgers[i].summary()}")
    for i in set(lanes_by_id) - set(ids):
        assert ledgers[i].pulses == 0 and ledgers[i].writes == 0, f"{tag}: idle lane id {i} wrote or pulsed"
    return {i: led.refused for i, led in ledgers.items()}


@requires("UART-REQ-20")
@cocotb.test()
async def test_edge_ovf_cnt_uart_counts_each_lanes_refusals_end_to_end(dut):
    cocotb.start_soon(Clock(dut.CLK, mix.CLK_PERIOD_NS, units="ns").start())
    config = mix.profile_config(PROFILE)
    uarts = config["Dataloggers"]["Burst"]["Uart"]
    pin_of = {int(i): int(p["TX"]) for i, p in uarts.items()}
    assert pin_of == {1: 0, 2: 1}, pin_of
    idle_pins = sum(1 << p for p in pin_of.values())
    dut.CAPTURE_PINS.value = idle_pins
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0
    dut.DOUT_REQ.value = 0
    dut.RST.value = 1
    await ClockCycles(dut.CLK, 10)
    dut.RST.value = 0
    await ClockCycles(dut.CLK, 5)
    cocotb.start_soon(mix._ramp_timestamp(dut))
    coll = mix.DoutCollector(dut)
    cocotb.start_soon(coll.run())

    g = dut.u_core.i_datalogger_gather
    inst = [g.GEN_UART_BLOCK.GEN_UART_DATALOGGERS[k].i_uart_datalogger for k in range(2)]
    # instance k serves the k-th UART id of the generated package (ids ascending); a wrong guess here makes the idle
    # lane of phase 1 or 2 write, which the phase asserts against
    lanes_by_id = {1: inst[0], 2: inst[1]}

    assert await mix.axil_read(dut, EDGE_OVF_CNT_UART) == 0, "EDGE_OVF_CNT_UART is not 0 after reset"
    gs = GatherSum(dut, g, inst)
    cocotb.start_soon(gs.run())

    r1 = await _phase(dut, "phase 1 (id 1 alone)", [1], [pin_of[1]], lanes_by_id, idle_pins)
    a1 = await mix.axil_read(dut, EDGE_OVF_CNT_UART)
    assert a1 == r1[1], f"phase 1: 0x012C reads {a1}, lane id 1 refused {r1[1]}"

    r2 = await _phase(dut, "phase 2 (id 2 alone)", [2], [pin_of[2]], lanes_by_id, idle_pins)
    a2 = await mix.axil_read(dut, EDGE_OVF_CNT_UART)
    assert a2 - a1 == r2[2], f"phase 2: 0x012C grew by {a2 - a1}, lane id 2 refused {r2[2]}"

    twos_before = gs.adds.get(2, 0)
    r3 = await _phase(dut, "phase 3 (both)", [1, 2], [pin_of[1], pin_of[2]], lanes_by_id, idle_pins)
    a3 = await mix.axil_read(dut, EDGE_OVF_CNT_UART)
    gs.stop()
    await ClockCycles(dut.CLK, 2)
    dut._log.info(f"DS-T3.54 gather sum: per-clock adds {gs.adds}; 0x012C {a1} -> {a2} -> {a3}; "
                  f"refusals {r1} {r2} {r3}")
    assert not gs.mismatch, f"the gather's sum disagrees with the lanes' pulses (added, pulses): {gs.mismatch}"
    assert a3 - a2 == r3[1] + r3[2], f"phase 3: 0x012C grew by {a3 - a2}, lanes refused {r3}"
    assert gs.adds.get(2, 0) > twos_before, "phase 3: no clock added 2 (two lanes refusing in the same cycle)"
    coll.stop()


def main():
    out_dir = mix.mix_out_dir(PROFILE_NAME)
    pkg_path, gather_path = mix.mix_sources(PROFILE_NAME, PROFILE, out_dir)
    mix._clean_nvc_build()
    mix._seed_regbank_rom_symlinks(mix.DEEPSKOPION_ROOT)
    custom_libs = mix.core_sources(pkg_path, gather_path)
    custom_libs["tich"].append(str(mix.MIX_DIR / "tb_datalogger_mix_sweep.vhd"))
    mix.run_simulation(
        top_level="tb_datalogger_mix_sweep",
        module=Path(__file__).stem,
        top_level_lang="vhdl",
        waves=False,
        verbose=False,
        work_lib="tich",
        custom_libraries=custom_libs,
        include_project_packages=False,
    )


if __name__ == "__main__":
    main()
