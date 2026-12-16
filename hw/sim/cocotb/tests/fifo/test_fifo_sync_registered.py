# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""fifo_sync contract, registered-read build (G_FIFO_FWFT=0): FIFO-REQ-2.

Contract: hw/rtl/fifo/requirements.yml. Generics: G_FIFO_DEPTH=4, G_FIFO_FWFT=0. Inputs are driven on the falling
edge of CLK and outputs are sampled in the ReadOnly phase after a rising edge.

Run (ROUTERTL-001):  rr sim run --ip hw/rtl/fifo test_fifo_sync_registered
Under --ip main() is not run; the generics come from hw/rtl/fifo/ip.yml build.simulation.tests. The test checks
the elaborated generics first.
"""

import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

import routertl_core as _rrc

sys.path.insert(0, str(Path(_rrc.__file__).resolve().parents[1] / "sim" / "cocotb"))
from engine.simulation import run_simulation  # noqa: E402
from sdk.cocotb_helpers import requires  # noqa: E402

WORDS = [0x11111111, 0x22222222, 0x33333333, 0x44444444]


async def edge(dut):
    await RisingEdge(dut.CLK)
    await ReadOnly()


@cocotb.test()
@requires("FIFO-REQ-2")
async def registered_dout_changes_only_on_a_read(dut):
    build = (int(dut.G_FIFO_DEPTH.value), int(dut.G_FIFO_FWFT.value))
    assert build == (4, 0), (
        f"harness: DUT elaborated with (G_FIFO_DEPTH, G_FIFO_FWFT)={build}, this test needs (4, 0); "
        "see build.simulation.tests in hw/rtl/fifo/ip.yml")
    cocotb.start_soon(Clock(dut.CLK, 10, units="ns").start())
    dut.RST.value = 1
    dut.WR_EN.value = 0
    dut.RD_EN.value = 0
    dut.DIN.value = 0
    for _ in range(3):
        await FallingEdge(dut.CLK)
    dut.RST.value = 0
    for _ in range(10):
        await edge(dut)
        if int(dut.RST_BUSY.value) == 0:
            break
    assert int(dut.RST_BUSY.value) == 0, "harness: RST_BUSY never fell"
    await FallingEdge(dut.CLK)
    for w in WORDS:
        dut.DIN.value = w
        dut.WR_EN.value = 1
        await FallingEdge(dut.CLK)
    dut.WR_EN.value = 0
    for _ in range(4):
        await edge(dut)
    assert int(dut.EMPTY.value) == 0, "positive control: 4 words written, EMPTY still 1"
    held = int(dut.DOUT.value)
    assert held == 0, f"DOUT {held:#x} before any read, expected its reset value 0 (no fall-through)"
    await FallingEdge(dut.CLK)
    got = []
    for w in WORDS:
        dut.RD_EN.value = 1
        await edge(dut)                          # the edge that samples RD_EN=1
        got.append(int(dut.DOUT.value))
        await FallingEdge(dut.CLK)
        dut.RD_EN.value = 0
        for _ in range(3):                       # DOUT holds while RD_EN=0
            await edge(dut)
            assert int(dut.DOUT.value) == got[-1], (
                f"DOUT changed to {int(dut.DOUT.value):#x} without a read (held {got[-1]:#x})")
        await FallingEdge(dut.CLK)
    assert got == WORDS, f"registered read order: {[hex(g) for g in got]}, expected {[hex(w) for w in WORDS]}"
    # a read while empty is rejected and leaves DOUT as it is, on the rejecting edge and after it
    assert int(dut.EMPTY.value) == 1, "positive control: FIFO not empty after 4 reads"
    dut.RD_EN.value = 1
    await edge(dut)
    assert int(dut.DOUT.value) == WORDS[-1], f"the edge rejecting a read while empty changed DOUT to {int(dut.DOUT.value):#x}"
    await FallingEdge(dut.CLK)
    dut.RD_EN.value = 0
    await edge(dut)
    assert int(dut.DOUT.value) == WORDS[-1], f"a read while empty changed DOUT to {int(dut.DOUT.value):#x}"
    # a write without a read leaves the non-zero DOUT as it is, on the write edge and after it
    late = 0x55AA55AA
    await FallingEdge(dut.CLK)
    dut.DIN.value = late
    dut.WR_EN.value = 1
    await edge(dut)
    assert int(dut.DOUT.value) == WORDS[-1], f"the edge of a write without a read changed DOUT to {int(dut.DOUT.value):#x}"
    await FallingEdge(dut.CLK)
    dut.WR_EN.value = 0
    for _ in range(2):
        await edge(dut)
        assert int(dut.DOUT.value) == WORDS[-1], f"DOUT changed to {int(dut.DOUT.value):#x} after a write without a read"
    await FallingEdge(dut.CLK)
    dut.RD_EN.value = 1                          # positive control: the late word is read normally
    await edge(dut)
    assert int(dut.DOUT.value) == late, f"read after the late write gave {int(dut.DOUT.value):#x}, expected {late:#x}"
    await FallingEdge(dut.CLK)
    dut.RD_EN.value = 0
    # two reads on consecutive edges with RD_EN held at 1: DOUT updates on both edges
    pair = [0x0A0B0C01, 0x0A0B0C02]
    for w in pair:
        dut.DIN.value = w
        dut.WR_EN.value = 1
        await FallingEdge(dut.CLK)
    dut.WR_EN.value = 0
    for _ in range(3):
        await edge(dut)
    assert int(dut.EMPTY.value) == 0, "positive control: 2 words written, EMPTY still 1"
    await FallingEdge(dut.CLK)
    dut.RD_EN.value = 1
    for n, w in enumerate(pair):
        await edge(dut)
        assert int(dut.DOUT.value) == w, f"back-to-back read {n}: DOUT {int(dut.DOUT.value):#x}, expected {w:#x}"
        await FallingEdge(dut.CLK)
    dut.RD_EN.value = 0
    # a rising edge with RST=1 clears DOUT without a read (DOUT is non-zero here, checked just above)
    await FallingEdge(dut.CLK)
    dut.RST.value = 1
    await edge(dut)
    assert int(dut.DOUT.value) == 0, f"DOUT {int(dut.DOUT.value):#x} after a rising edge with RST=1, expected 0"
    await FallingEdge(dut.CLK)
    dut.RST.value = 0


def main():
    run_simulation(
        top_level="fifo_sync",
        module="test_fifo_sync_registered",
        generics={"G_FIFO_DEPTH": 4, "G_FIFO_WIDTH": 32, "G_FIFO_FWFT": 0},
        waves=False,
    )


if __name__ == "__main__":
    main()
