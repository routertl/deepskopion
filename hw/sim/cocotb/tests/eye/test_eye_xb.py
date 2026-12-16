# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Cross-board eye pair (DS-P3.440): eye_tx on the master, idelay_scan + eye_rx on the slave, the cable in between.

Top: hw/sim/tb_eye_xb.vhd. The master's TX_O and the slave's RX_PIN are separate ports; the cable that joins them is
modelled HERE, so the slave sees only what the cable delivers:
  * the clock lane: CLK_RX is CLK_TX (same 10 ns period, as one forwarded clock) started D_CLK later;
  * the data lane: every TX_O edge reaches RX_PIN D_DATA later;
  * the invalid window: within +-W_PS/2 around each data edge as it reaches the slave the lane carries a random value
    (one fixed-seed draw per edge), the digital stand-in for an edge that is not settled;
  * a stuck lane: RX_PIN held at 0 or 1.
A 2-state simulator otherwise samples a clean value at every phase and locks at every tap (see test_eye_engine.py);
the invalid window is what gives the sweep an eye to find. idelay_scan binds its `xilinx` architecture under nvc
(the real IDELAYE2: 600 ps intrinsic + 78 ps per tap, pinned in test_idelay_scan.py), so the slave samples the bit
that entered RX_PIN 600 + 78*tap ps before the CLK_RX edge. Expected taps are computed from the PLANTED delays
(ROUTERTL-002), never from the DUT.

Against the port-shape stubs every test must fail for its own reason (a green there means the test is broken).

Run (ROUTERTL-001):  rr sim run test_eye_xb
"""

import os
import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import Edge, ReadOnly, RisingEdge, Timer

test_dir = Path(__file__).resolve().parent
os.environ["ROUTERTL_WAVES_DIR"] = str(test_dir.parents[3] / "waves")

import sim.cocotb  # noqa: E402
_sdk_file = getattr(sim.cocotb, "__file__", None)
sdk_cocotb_path = Path(_sdk_file).parent if _sdk_file else Path(list(sim.cocotb.__path__)[0])
if sdk_cocotb_path.exists():
    sys.path.insert(0, str(sdk_cocotb_path))

from engine.simulation import run_simulation  # noqa: E402
from sdk.cocotb_helpers import requires  # noqa: E402

ORDER, LOCK_OK, CNT_W, TAP_W = 7, 32, 48, 5
PERIOD_PS = 10_000          # 100 MHz bit clock (one UI)
BASE_PS, TAP_PS = 600, 78   # IDELAYE2 sim model (test_idelay_scan.py EXPECT_PS)
D_DATA_PS = 1_000           # data-lane delay (>= W/2, so the invalid window starts after the TX edge)
W_PS = 400                  # invalid window around each data edge at the slave (+-200 ps)
SKEW_A_PS = 1_380           # clock minus data: errored taps 8..12 (|BASE + 78*tap - skew| < W/2)
SKEW_B_PS = 2_160           # errored taps 18..22
ERRORED_A = set(range(8, 13))
ERRORED_B = set(range(18, 23))
PRBS7_FIRST24 = "000000100000110000101000"   # x^7 + x^6 + 1, all-ones seed (EYE-XB-REQ-1)
BITS = 400
ARM_CYCLES = 8              # eye_rx C_ARM_CYCLES: checker reset cycles before the run (EYE-XB-REQ-5)


class Cable:
    """The modelled inter-board cable: TX_O -> RX_PIN with a delay, an invalid window, or a stuck level."""

    def __init__(self, dut, d_data_ps=D_DATA_PS, w_ps=0, stuck=None, seed=7):
        self.dut, self.d, self.w, self.stuck = dut, d_data_ps, w_ps, stuck
        self.force = None          # a level the lane carries instead of TX_O (set_force)
        self.invert = 0            # 1: the lane delivers the inverse of TX_O (set_invert)
        self.rng = random.Random(seed)

    def set_force(self, level):
        """From now on the lane carries `level` (None: TX_O again from its next edge)."""
        self.force = level
        if level is not None:
            self.dut.RX_PIN.value = level

    def set_invert(self, on):
        """Invert the lane from now on (on=1) or stop inverting (on=0); takes effect at once, not at the next edge."""
        on = 1 if on else 0
        if on != self.invert:
            self.invert = on
            self.dut.RX_PIN.value = 1 - int(self.dut.RX_PIN.value)

    async def _deliver(self, v):
        if self.w:
            await Timer(self.d - self.w // 2, units="ps")
            self.dut.RX_PIN.value = self.rng.randint(0, 1)
            await Timer(self.w, units="ps")
        else:
            await Timer(self.d, units="ps")
        self.dut.RX_PIN.value = (v ^ self.invert) if self.force is None else self.force

    async def run(self):
        if self.stuck is not None:
            self.dut.RX_PIN.value = self.stuck
            return
        self.dut.RX_PIN.value = 0
        while True:
            await Edge(self.dut.TX_O)
            await ReadOnly()
            v = int(self.dut.TX_O.value)
            cocotb.start_soon(self._deliver(v))


async def setup(dut, skew_ps=SKEW_A_PS, **cable):
    """Clocks, resets, IDELAYCTRL calibration, then the cable. Returns the Cable."""
    dut.RST_TX.value = 1
    dut.RST_RX.value = 1
    dut.TX_EN.value = 0
    dut.START.value = 0
    dut.BIT_TARGET.value = BITS
    dut.TAP.value = 0
    dut.LD.value = 0
    dut.RX_PIN.value = 0
    cocotb.start_soon(Clock(dut.CLK_TX, PERIOD_PS, units="ps").start())
    cocotb.start_soon(Clock(dut.REFCLK, 5_000, units="ps").start())

    async def rx_clock():
        await Timer(skew_ps + D_DATA_PS if cable.get("d_data_ps") is None else skew_ps + cable["d_data_ps"], units="ps")
        await Clock(dut.CLK_RX, PERIOD_PS, units="ps").start()
    cocotb.start_soon(rx_clock())
    for _ in range(8):
        await RisingEdge(dut.CLK_TX)
    await RisingEdge(dut.CLK_RX)
    dut.RST_RX.value = 0
    dut.RST_TX.value = 0
    for _ in range(400):
        await RisingEdge(dut.REFCLK)
        if int(dut.RDY.value) == 1:
            break
    assert int(dut.RDY.value) == 1, "harness: IDELAYCTRL never asserted RDY"
    c = Cable(dut, **cable)
    cocotb.start_soon(c.run())
    await RisingEdge(dut.CLK_TX)
    dut.TX_EN.value = 1
    return c


async def load_tap(dut, tap):
    await RisingEdge(dut.CLK_RX)
    dut.TAP.value = tap
    dut.LD.value = 1
    await RisingEdge(dut.CLK_RX)
    dut.LD.value = 0
    for _ in range(4):
        await RisingEdge(dut.CLK_RX)


async def measure(dut, bits=BITS, timeout_cycles=None):
    """One START on the slave; returns (done, locked, err, bit_count)."""
    dut.BIT_TARGET.value = bits
    await RisingEdge(dut.CLK_RX)
    dut.START.value = 1
    await RisingEdge(dut.CLK_RX)
    dut.START.value = 0
    limit = timeout_cycles or bits + 200
    for _ in range(limit):
        await RisingEdge(dut.CLK_RX)
        await ReadOnly()
        if int(dut.DONE.value) == 1:
            # EYE-XB-REQ-5: BUSY falls on the edge DONE rises
            assert int(dut.BUSY.value) == 0, "DONE=1 while BUSY=1: the measurement reports done and busy at once"
            break
    else:
        raise AssertionError(f"measurement did not finish within {limit} cycles: DONE={dut.DONE.value}, "
                             f"BUSY={dut.BUSY.value}")
    # still in the ReadOnly phase of the edge DONE was seen on
    res = (int(dut.DONE.value), int(dut.LOCKED.value), int(dut.ERR_COUNT.value), int(dut.BIT_COUNT.value))
    await RisingEdge(dut.CLK_RX)
    return res


async def sweep(dut):
    out = {}
    for tap in range(32):
        await load_tap(dut, tap)
        out[tap] = await measure(dut)
    return out


@cocotb.test()
@requires("EYE-XB-REQ-1")
async def tx_emits_prbs7_and_holds_when_disabled(dut):
    await setup(dut, skew_ps=SKEW_A_PS)
    # The master was released from reset and enabled at the edge setup() returned on; sample TX_O after each edge.
    got = ""
    for _ in range(24):
        await RisingEdge(dut.CLK_TX)
        await ReadOnly()
        got += str(int(dut.TX_O.value))
    assert got == PRBS7_FIRST24, f"TX_O after RST: {got}, expected {PRBS7_FIRST24}"
    await RisingEdge(dut.CLK_TX)
    dut.TX_EN.value = 0
    await RisingEdge(dut.CLK_TX)
    await ReadOnly()
    held = int(dut.TX_O.value)
    for _ in range(20):
        await RisingEdge(dut.CLK_TX)
        await ReadOnly()
        assert int(dut.TX_O.value) == held, "TX_O changed while EN='0'"


@cocotb.test()
@requires("EYE-XB-REQ-2")
async def clean_cable_locks_with_zero_errors(dut):
    await setup(dut, skew_ps=SKEW_A_PS, w_ps=0)
    await load_tap(dut, 0)
    # EYE-XB-REQ-2 at every launch phase: the master's PRBS-7 runs free, so the phase a measurement starts on is its
    # START edge's CLK_RX count modulo the 127-bit period. Back-to-back measurements step that phase by a fixed amount;
    # the counted START edges prove all 127 phases were covered (the old checker locked late at phases 89..120).
    period = (1 << ORDER) - 1
    edges = [0]

    async def count_edges():
        while True:
            await RisingEdge(dut.CLK_RX)
            edges[0] += 1
    cocotb.start_soon(count_edges())
    # the checker fills its history in at most G_ORDER run cycles, locks after G_LOCK_OK consecutive matches and counts
    # only after lock, so BIT_COUNT lies in [N - G_ORDER - G_LOCK_OK, N - G_LOCK_OK]
    lo, hi = BITS - ORDER - LOCK_OK, BITS - LOCK_OK
    seen, bad = {}, []
    for _ in range(period):
        start_edge = edges[0]               # a fixed offset from the edge that samples START; only differences matter
        done, locked, err, bits = await measure(dut)
        ph = start_edge % period
        seen[ph] = bits
        assert done == 1, "measurement did not finish (DONE never rose)"
        assert locked == 1, f"clean cable did not lock (relative phase {ph})"
        assert err == 0, f"clean cable counted {err} errors (relative phase {ph})"
        if not lo <= bits <= hi:
            bad.append((ph, bits))
    assert len(seen) == period, f"the sweep covered {len(seen)} of {period} phases: the step shares a factor with 127"
    assert not bad, (f"BIT_COUNT outside [{lo}, {hi}] (the post-lock part of a {BITS}-bit run) at "
                     f"{len(bad)} of {period} relative phases: {sorted(bad)[:12]}")


async def _stuck(dut, level):
    await setup(dut, skew_ps=SKEW_A_PS, stuck=level)
    await load_tap(dut, 0)
    # EYE-XB-REQ-3: LOCKED stays 0 at every CLK_RX edge of the run, not only at DONE (the forwarded clock keeps running)
    seen_locked = []

    async def watch_locked():
        while True:
            await RisingEdge(dut.CLK_RX)
            await ReadOnly()
            if int(dut.LOCKED.value) == 1:
                seen_locked.append(1)
    w = cocotb.start_soon(watch_locked())
    done, locked, _err, bits = await measure(dut)
    w.kill()
    assert not seen_locked, f"stuck-at-{level}: LOCKED read 1 on {len(seen_locked)} edge(s) during the run"
    # positive control first: the measurement ran to DONE, so LOCKED=0 is the slave's answer, not silence
    assert done == 1, f"stuck-at-{level}: measurement never finished, so the no-lock below would be vacuous"
    assert locked == 0, f"stuck-at-{level}: slave reported a lock on a dead lane"
    assert bits == 0, f"stuck-at-{level}: BIT_COUNT {bits} on a dead lane"


@cocotb.test()
@requires("EYE-XB-REQ-3")
async def stuck_at_0_lane_never_locks(dut):
    await _stuck(dut, 0)


@cocotb.test()
@requires("EYE-XB-REQ-3")
async def stuck_at_1_lane_never_locks(dut):
    await _stuck(dut, 1)


@cocotb.test()
@requires("EYE-XB-REQ-4")
async def counters_frozen_after_done(dut):
    c = await setup(dut, skew_ps=SKEW_A_PS, w_ps=0)
    await load_tap(dut, 0)

    async def plant_errors():
        # well after lock (<= ARM + ORDER + LOCK_OK cycles) and well before DONE: the lane inverts 3 consecutive bits.
        # Each inverted bit is predicted from older, intact bits, so each mismatches on arrival: ERR_COUNT >= 3.
        for _ in range(ARM_CYCLES + ORDER + LOCK_OK + 100):
            await RisingEdge(dut.CLK_RX)
        c.set_invert(1)
        for _ in range(3):
            await RisingEdge(dut.CLK_RX)
        c.set_invert(0)
    cocotb.start_soon(plant_errors())
    done, locked, err, bits = await measure(dut)
    # positive control: the error counter is live, so a frozen ERR_COUNT after DONE is not a dead counter
    assert done == 1 and locked == 1 and bits > 0, "positive control: a measurement must finish locked first"
    assert err >= 3, f"positive control: 3 inverted bits before DONE gave ERR_COUNT {err}, expected >= 3"
    # after DONE the lane dies (stuck at 1: every predicted bit mismatches); neither counter may move
    c.set_force(1)
    for _ in range(300):
        await RisingEdge(dut.CLK_RX)
        await ReadOnly()
        assert int(dut.BIT_COUNT.value) == bits and int(dut.ERR_COUNT.value) == err, \
            "counters changed after DONE while the lane delivered errors"


@cocotb.test()
@requires("EYE-XB-REQ-5")
async def start_ignored_while_busy(dut):
    await setup(dut, skew_ps=SKEW_A_PS, w_ps=0)
    await load_tap(dut, 0)
    n = 300
    dut.BIT_TARGET.value = n
    await RisingEdge(dut.CLK_RX)
    dut.START.value = 1
    await RisingEdge(dut.CLK_RX)
    dut.START.value = 0
    cycles = 0
    restarted = False
    while True:
        await RisingEdge(dut.CLK_RX)
        cycles += 1
        if cycles == 3:
            # a START during S_ARM (cycles 1..8 are the arm cycles) must be ignored as well
            assert int(dut.BUSY.value) == 1, "positive control: the slave must be arming at cycle 3"
            dut.START.value = 1
        elif cycles == 4:
            dut.START.value = 0
        elif cycles == n // 2:
            assert int(dut.BUSY.value) == 1, "positive control: the measurement must be running at half time"
            dut.START.value = 1
            restarted = True
        elif restarted and int(dut.START.value) == 1:
            dut.START.value = 0
        await ReadOnly()
        if int(dut.DONE.value) == 1:
            break
        assert cycles < 2 * n, "DONE never rose"
    # EYE-XB-REQ-5: DONE at exactly C_ARM_CYCLES (8) + BIT_TARGET edges after the edge that samples START high
    # (cycle 1 = the first edge after it). A restart would move it later, a shortened run earlier.
    assert cycles == n + ARM_CYCLES, (
        f"DONE after {cycles} cycles, expected exactly {n + ARM_CYCLES} (C_ARM_CYCLES {ARM_CYCLES} + BIT_TARGET {n}): "
        f"the START while BUSY {'extended' if cycles > n + ARM_CYCLES else 'shortened'} the run")


async def _sweep_case(dut, name, skew, want):
    await setup(dut, skew_ps=skew, w_ps=W_PS)
    res = await sweep(dut)
    unfinished = sorted(t for t, (d, *_r) in res.items() if d != 1)
    assert not unfinished, f"skew {name}: taps {unfinished} never finished"
    errored = {t for t, (_d, lk, e, _b) in res.items() if lk == 0 or e > 0}
    clean = set(range(32)) - errored
    # positive control: outside the window the slave locks with zero errors, so an errored tap is the window's doing
    assert clean, f"skew {name}: no clean tap at all"
    dut._log.info(f"skew {name} ({skew} ps): errored taps {sorted(errored)}")
    assert errored == want, f"skew {name} ({skew} ps): errored taps {sorted(errored)}, the planted window gives {sorted(want)}"


@cocotb.test()
@requires("EYE-XB-REQ-6")
async def sweep_finds_the_window_at_skew_a(dut):
    await _sweep_case(dut, "A", SKEW_A_PS, ERRORED_A)


@cocotb.test()
@requires("EYE-XB-REQ-6")
async def sweep_finds_the_window_at_skew_b(dut):
    # 780 ps more skew than case A: the same window, 10 taps later
    await _sweep_case(dut, "B", SKEW_B_PS, ERRORED_B)


def main():
    eye = test_dir.parents[3] / "rtl" / "eye"
    run_simulation(
        top_level="tb_eye_xb",
        module="test_eye_xb",
        top_level_lang="vhdl",
        generics={"G_ORDER": ORDER, "G_LOCK_OK": LOCK_OK, "G_CNT_W": CNT_W, "G_TAP_W": TAP_W},
        waves=False,
        work_lib="tich",
        custom_libraries={"tich": [
            str(eye / "prbs_gen.vhd"),
            str(eye / "prbs_check.vhd"),
            str(eye / "idelay_scan.vhd"),
            str(eye / "eye_tx.vhd"),
            str(eye / "eye_rx.vhd"),
            str(test_dir.parents[3] / "sim" / "tb_eye_xb.vhd"),
        ]},
    )


if __name__ == "__main__":
    main()
