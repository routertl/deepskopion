# rr unknown-llm (AI-generated)
"""clk_drp after reset (DS-P2.465): LOCKED means the FREQ_SEL profile was written and the MMCM relocked.

XB run2 found the eye MMCM wrapper's LOCKED stuck at 0: clk_drp set its lock only after a RECONFIG-started DRP
sequence, and a top that writes FREQ_SEL 0 after reset never pulses RECONFIG. The requirement tested here: every
RST release runs the full XAPP888 sequence for the FREQ_SEL value present then, and LOCKED rises only after that
sequence and the relock floor. A fabric RST does not restore the MMCM's DRP-written counters, so a sequencer that
relocks after reset without writing would report a profile the MMCM does not run (test 2).

1. reset_writes_the_freq_sel_profile_then_locks: after reset with FREQ_SEL 0 and no RECONFIG, the five profile-0
   writes reach the DRP slave and LOCKED=1, BUSY=0 within BOUND clocks; the same again after the bring-up reset
   order (RST held 20 clocks, then released).
2. reset_after_a_profile_change_rewrites_profile_0_before_locked: RECONFIG to profile 1 (positive control: it
   completes and the slave holds profile 1), then RST with FREQ_SEL back at 0: LOCKED stays 0 until the five
   profile-0 writes have reached the slave after the release, and rises within BOUND clocks.

Expected DRP words are hard-coded from XAPP888 (ROUTERTL-002): D=10 gives ClkReg1 HIGH=5 LOW=5 (0x145) and ClkReg2
EDGE=0; D=8 gives ClkReg1 0x104. The slave's reserved bits are seeded 1 (ClkReg1 bit 12, ClkReg2 [15:10]).

Run: rr sim run test_clk_drp_reset
"""

import os
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ReadOnly, RisingEdge

test_dir = Path(__file__).resolve().parent
os.environ["ROUTERTL_WAVES_DIR"] = str(test_dir.parents[3] / "waves")

import sim.cocotb  # noqa: E402
_sdk_file = getattr(sim.cocotb, "__file__", None)
sdk_cocotb_path = Path(_sdk_file).parent if _sdk_file else Path(list(sim.cocotb.__path__)[0])
if sdk_cocotb_path.exists():
    sys.path.insert(0, str(sdk_cocotb_path))
sys.path.insert(0, str(test_dir))

from engine.simulation import run_simulation  # noqa: E402
from sdk.cocotb_helpers import requires  # noqa: E402
from test_clk_drp import LOCK_CYCLES, _drp_slave, _reconfig  # noqa: E402

#: Five read-modify-write accesses of at most 6 clocks each with a 1-clock DRDY slave, the G_LOCK_CYCLES = 8 relock
#: floor, and 26 clocks of margin.
BOUND = 64
#: (DADDR, DI) of the five writes for FREQ_SEL 0 (D = 10) and FREQ_SEL 1 (D = 8), in order, reserved bits as seeded.
P0_WRITES = [(0x28, 0xFFFF), (0x08, 0x1145), (0x09, 0xFC00), (0x0A, 0x1145), (0x0B, 0xFC00)]
P1_WRITES = [(0x28, 0xFFFF), (0x08, 0x1104), (0x09, 0xFC00), (0x0A, 0x1104), (0x0B, 0xFC00)]


def _write_log(dut, log):
    """Record every DRP write strobe (DEN = DWE = 1) as (DADDR, DI), independently of the slave model."""
    async def run():
        while True:
            await RisingEdge(dut.CLK)
            await ReadOnly()
            if int(dut.DEN.value) == 1 and int(dut.DWE.value) == 1:
                log.append((int(dut.DADDR.value), int(dut.DI.value)))
    cocotb.start_soon(run())


async def _hold_reset(dut, clocks):
    await RisingEdge(dut.CLK)                        # leave any ReadOnly phase before driving
    dut.RECONFIG.value = 0
    dut.FREQ_SEL.value = 0
    dut.RST.value = 1
    for _ in range(clocks):
        await RisingEdge(dut.CLK)
    dut.RST.value = 0


async def _clocks_to_lock(dut, log, mark):
    """Clocks after the release until LOCKED=1 and BUSY=0 (None within BOUND). Returns (n, writes seen when LOCKED
    first read 1)."""
    for n in range(1, BOUND + 1):
        await RisingEdge(dut.CLK)
        await ReadOnly()
        if int(dut.LOCKED.value) == 1:
            seen = log[mark:]
            if int(dut.BUSY.value) == 0:
                return n, seen
            return None, seen
    return None, log[mark:]


@cocotb.test()
@requires("EYE-XB-REQ-8")
async def reset_writes_the_freq_sel_profile_then_locks(dut):
    """After RST with FREQ_SEL 0 and no RECONFIG: the profile-0 writes, then LOCKED=1 within BOUND; twice."""
    cocotb.start_soon(Clock(dut.CLK, 10, unit="ns").start())
    _drp_slave(dut, ack_latency=1)
    log = []
    _write_log(dut, log)
    for label, hold in (("first reset", 2), ("bring-up reset (RST held 20 clocks)", 20)):
        await _hold_reset(dut, hold)
        mark = len(log)
        n, seen = await _clocks_to_lock(dut, log, mark)
        dut._log.info(f"{label}: LOCKED after {n} clocks; DRP writes after the release: "
                      f"{[(hex(a), hex(d)) for a, d in seen]}")
        assert n is not None, (f"{label}: LOCKED=1 with BUSY=0 not reached within {BOUND} clocks after RST fell "
                               f"(FREQ_SEL 0, no RECONFIG)")
        assert seen == P0_WRITES, (f"{label}: LOCKED rose after DRP writes {seen}, not the profile-0 sequence "
                                   f"{P0_WRITES}")


@cocotb.test()
@requires("EYE-XB-REQ-9")
async def reset_after_a_profile_change_rewrites_profile_0_before_locked(dut):
    """Profile 1, then RST with FREQ_SEL 0: LOCKED only after the profile-0 writes that follow the release."""
    cocotb.start_soon(Clock(dut.CLK, 10, unit="ns").start())
    regs = _drp_slave(dut, ack_latency=1)
    log = []
    _write_log(dut, log)
    await _hold_reset(dut, 2)
    for _ in range(BOUND):                           # let any reset-exit activity finish before the RECONFIG
        await RisingEdge(dut.CLK)
    mark = len(log)
    assert await _reconfig(dut, 1, budget=BOUND), "positive control: a RECONFIG to profile 1 did not complete"
    assert log[mark:] == P1_WRITES, f"positive control: RECONFIG to profile 1 wrote {log[mark:]}, not {P1_WRITES}"
    assert regs[0x08] == 0x1104 and regs[0x0A] == 0x1104, "positive control: the slave does not hold profile 1"
    await RisingEdge(dut.CLK)
    await _hold_reset(dut, 20)
    mark = len(log)
    n, seen = await _clocks_to_lock(dut, log, mark)
    dut._log.info(f"after profile 1 and RST with FREQ_SEL 0: LOCKED after {n} clocks; writes {seen}; "
                  f"slave ClkReg1 {regs[0x08]:#06x}")
    assert n is not None, f"LOCKED=1 with BUSY=0 not reached within {BOUND} clocks after RST fell (FREQ_SEL 0)"
    assert seen == P0_WRITES, (f"LOCKED rose while the MMCM still held profile 1: writes after the release {seen}, "
                               f"not the profile-0 sequence {P0_WRITES}")
    assert regs[0x08] == 0x1145 and regs[0x0A] == 0x1145, f"the slave holds ClkReg1 {regs[0x08]:#06x}, not profile 0"


def main():
    run_simulation(
        top_level="clk_drp",
        module="test_clk_drp_reset",
        top_level_lang="vhdl",
        generics={"G_LOCK_CYCLES": LOCK_CYCLES},
        waves=False,
        work_lib="tich",
        custom_libraries={"tich": [str(test_dir.parents[4] / "hw/rtl/eye/clk_drp.vhd")]},
    )


if __name__ == "__main__":
    main()
