# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
test_level_enable_startup: the frames that follow an enable are exactly the ENABLED marker and, when LEVEL_PINS is
non-zero, one level frame stamped with the first enabled edge's TIMESTAMP, then silence (LEVEL-REQ-11,
LEVEL-REQ-51, LEVEL-REQ-52; added on review of the queue fix).

Everything delivered is collected from the CONFIG write on, with LEVEL_MSG_RDY held at 1. TIMESTAMP counts clock
edges and changes right after each rising edge. A monitor records, in ReadOnly after every edge, the internal
configEnable and TIMESTAMP that the next edge uses, so the expected stamp is the TIMESTAMP of the first record with
configEnable = 1 (the first enabled edge), read from the DUT, not assumed from a latency.

With k the first record whose configEnable is 1 (the edge it rose on), the lifecycle loads ENABLED on edge k+1
and the change seen on edge k+1 is presented on edge k+2 (FDD, Change queue and delivery), so the frames must be
at exactly those records, followed by at least 60 silent edges.

- enable_with_a_nonzero_level_reports_it_once: pins at 0x3C: ENABLED at k+1, (0x3C, the stamp of record k) at
  k+2, then silence; the same after a disable ([DISABLED]) and a re-enable.
- enable_with_a_zero_level_reports_only_the_marker: pins at 0x00: ENABLED at k+1 and nothing else, on enable and
  on re-enable (zero is the cleared level, so no change is seen).
"""
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

import routertl_core as _rrc
sys.path.insert(0, str(Path(_rrc.__file__).resolve().parents[1] / "sim" / "cocotb"))

try:
    from engine.simulation import run_simulation
except ImportError:
    print("Error: Could not import engine. Run via `rr sim run`.")
    sys.exit(1)

from sdk.cocotb_helpers import requires  # noqa: E402

DEEPSKOPION_ROOT = Path(__file__).resolve().parents[7]
DEEPSKOPION_RTL = DEEPSKOPION_ROOT / "hw" / "rtl"

GENERICS = {
    "G_LEVEL_ID_WIDTH": 5,
    "G_LEVEL_DEV_ID": 24,
    "G_TIMESTAMP_WIDTH": 16,
    "G_CONFIG_WIDTH": 16,
    "G_ERROR_WIDTH": 2,
    "G_SIM_EN": 0,
}
DEV_ID = GENERICS["G_LEVEL_DEV_ID"]
D = 0x3C
TYPE_EVENT = 0b100


def _cfg_word(dev_id: int, payload: int) -> int:
    return ((dev_id & 0x1F) << 11) | (payload & 0x7FF)


def _decode(raw):
    return ((raw >> 24) & 0x7, raw & 0xFF, (raw >> 8) & 0xFFFF)


async def _start(dut, pins):
    cocotb.start_soon(Clock(dut.CLK, 10, units="ns").start())
    dut.RST.value = 1
    dut.LEVEL_PINS.value = pins
    dut.LEVEL_MSG_RDY.value = 1
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0
    rec, out = [], []

    async def stamp():
        n = 0
        while True:
            await RisingEdge(dut.CLK)
            n = (n + 1) & 0xFFFF
            dut.TIMESTAMP.value = n

    async def watch():
        while True:
            await RisingEdge(dut.CLK)
            await ReadOnly()
            if int(dut.RST.value) == 1:
                continue
            rec.append((int(dut.configEnable.value), int(dut.TIMESTAMP.value)))
            if int(dut.LEVEL_MSG_VLD.value) == 1 and int(dut.LEVEL_MSG_RDY.value) == 1:
                out.append((len(rec) - 1, _decode(int(dut.LEVEL_MSG_OUT.value))))

    cocotb.start_soon(stamp())
    cocotb.start_soon(watch())
    await ClockCycles(dut.CLK, 5)
    dut.RST.value = 0
    await ClockCycles(dut.CLK, 5)
    return rec, out


def _first_enabled(rec, since):
    for i in range(since, len(rec)):
        if rec[i][0] == 1:
            return i
    return None


QUIET = 60


async def _write_and_collect(dut, rec, out, payload):
    """Write CONFIG, run 80 edges; return (first record index of the window, [(record index, frame)])."""
    i0, o0 = len(rec), len(out)
    dut.CONFIG.value = _cfg_word(DEV_ID, payload)
    await ClockCycles(dut.CLK, 80)
    return i0, out[o0:]


def _check_window(label, rec, i0, got, want):
    """want: [(offset from the first enabled record, (type, payload, stamp or None))]. Frames at exactly those
    records, nothing else, and QUIET silent records after the last one inside the window."""
    k = _first_enabled(rec, i0)
    assert k is not None, f"{label}: configEnable never rose (positive control)"
    exp = [(k + off, (t, p, ts if ts is not None else rec[k][1])) for off, (t, p, ts) in want]
    got_c = [(i, (t, p, ts)) for i, (t, p, ts) in got]
    # the lifecycle stamp is not the subject here: compare it to itself
    got_c = [(i, f if f[0] != TYPE_EVENT else (f[0], f[1], None)) for i, f in got_c]
    exp = [(i, f if f[0] != TYPE_EVENT else (f[0], f[1], None)) for i, f in exp]
    assert got_c == exp, f"{label}: frames (record, (type, pins, stamp)) {got_c}, expected {exp}"
    last = exp[-1][0]
    assert len(rec) - 1 - last >= QUIET, f"{label}: only {len(rec) - 1 - last} edges observed after the last frame"


@cocotb.test()
@requires("LEVEL-REQ-11", "LEVEL-REQ-51", "LEVEL-REQ-52")
async def enable_with_a_nonzero_level_reports_it_once(dut):
    """ENABLED on the edge after configEnable rises, the level frame (stamped with the first enabled edge's
    TIMESTAMP) on the next edge, then silence; the same after a disable and a re-enable."""
    rec, out = await _start(dut, D)
    for label in ("enable", "re-enable"):
        i0, got = await _write_and_collect(dut, rec, out, 0x001)
        _check_window(label, rec, i0, got, [(1, (TYPE_EVENT, 0x03, None)), (2, (0, D, None))])
        _i1, dis = await _write_and_collect(dut, rec, out, 0x000)
        assert [(t, p) for _i, (t, p, _ts) in dis] == [(TYPE_EVENT, 0x00)], f"{label}: after disable {dis}, expected [DISABLED]"


@cocotb.test()
@requires("LEVEL-REQ-11", "LEVEL-REQ-51", "LEVEL-REQ-52")
async def enable_with_a_zero_level_reports_only_the_marker(dut):
    """Zero pins: ENABLED on the edge after configEnable rises and nothing else, on enable and on re-enable."""
    rec, out = await _start(dut, 0x00)
    for label in ("enable", "re-enable"):
        i0, got = await _write_and_collect(dut, rec, out, 0x001)
        _check_window(label, rec, i0, got, [(1, (TYPE_EVENT, 0x03, None))])
        _i1, dis = await _write_and_collect(dut, rec, out, 0x000)
        assert [(t, p) for _i, (t, p, _ts) in dis] == [(TYPE_EVENT, 0x00)], f"{label}: after disable {dis}, expected [DISABLED]"


def main():
    run_simulation(
        top_level="level_datalogger",
        module="test_level_enable_startup",
        custom_libraries={
            "tich": [
                f"{DEEPSKOPION_RTL}/pkg_ip/datalogger/datalogger_config_pkg.vhd",
                f"{DEEPSKOPION_RTL}/pkg_ip/datalogger/datalogger_pkg.vhd",
                f"{DEEPSKOPION_RTL}/datalogger/infra/config_control/config_control.vhd",
                f"{DEEPSKOPION_RTL}/datalogger/infra/datalogger_lifecycle/datalogger_lifecycle.vhd",
                f"{DEEPSKOPION_RTL}/datalogger/nonstd/level_datalogger/level_datalogger.vhd",
            ]
        },
        generics=GENERICS,
        waves=False,
    )


if __name__ == "__main__":
    main()
