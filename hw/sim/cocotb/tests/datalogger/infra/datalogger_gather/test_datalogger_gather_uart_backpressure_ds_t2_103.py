# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""DS-T2.103 / DS-P2.476: under gather back-pressure every UART message waits and is delivered.

The gather drop counter counts the stall cycles, not lost messages.

datalogger_gather increments its UART drop counter once per clock cycle in which a UART datalogger holds a message
(req) that the arbiter does not take (ack low); it never discards the message, which waits until it is taken. The
stream software used to report the counter's rise as that many lost frames. This test pins the unit on the real
gather with a real UART line:

* DOUT_REQ is held low for the whole burst: GATHER_UART_BUFFER_MESSAGES plus a margin (1700 bytes) at 1 Mbaud, the
  datalogger's fastest supported rate. UART0's messages fill the UART arbiter's FIFOs and then the top arbiter's; from
  the first message that has to wait, the UART datalogger holds its frame and keeps capturing the rest of the line.
  DOUT_REQ is released 2000 clocks after the last byte, and the drain is bounded (30 ms);
* every clock, the UART req/ack pairs inside the gather are sampled: stall cycles (req and not ack) and stall
  episodes (a run of stall cycles on one instance) are counted independently of the RTL counter;
* the output is collected until the replay is done (3 ms without output).

Asserted: all 1700 bytes arrive, byte-exact (nothing was lost); the UART datalogger refused no line edge (its
capture FIFO, 1024 entries, plus the replay FIFO, FULL at 1018 of 1024, about 2040 edges, absorbs the 916 edges the
burst sends past the gather's buffering, so the UART edge-overflow counter stays 0); the drop counter rose by
exactly the sampled stall cycles; at least one message waited more than one cycle; and the stall cycles outnumber
the episodes, so a counter that counted one per waiting frame instead of one per cycle fails. If no message ever
waits more than one cycle the test fails as unable to judge, never passes.
"""
import sys
from pathlib import Path

import cocotb
import cocotb.utils
from cocotb.triggers import RisingEdge, ClockCycles

import routertl_core as _rrc
sys.path.insert(0, str(Path(_rrc.__file__).resolve().parents[1] / "sim" / "cocotb"))
from engine.simulation import run_simulation   # noqa: E402

from rr_cocotb_tb.env import TbEnv
from rr_cocotb_tb.drivers.uart_master import UartSource

DEEPSKOPION_ROOT = Path(__file__).resolve().parents[7]
sys.path.insert(0, str(DEEPSKOPION_ROOT / "hw" / "sim" / "cocotb"))   # ds_sim_sources
from ds_sim_sources import scoped_libraries   # noqa: E402

UART0_ID = 12
PERIOD_NS = 10
BAUD = 1_000_000
MSG_TYPE_PAYLOAD = 0b010
# Messages the gather holds for ONE UART instance before it refuses the next (uartAck low). The default mix builds two
# UART dataloggers (C_UART_DATALOGGERS = 2), so UART0 passes the UART arbiter (input FIFO + output FIFO, 2^8 each,
# datalogger_gather.vhd i_uart_arbiter G_FIFO_DEPTH => 8) and then the top arbiter (input FIFO + output FIFO, 2^9
# each, C_ARB_FIFO_DEPTH = 9; arbiter.vhd G_OUTPUT_FIFO default 1): 2 x 256 + 2 x 512 = 1536 words.
# Measured: with DOUT_REQ low, a 1200-byte burst (1201 messages) fitted with no wait and left the top input FIFO full
# (512 words), i.e. 1024 words in the top arbiter and 177 in the UART arbiter.
GATHER_UART_BUFFER_MESSAGES = 2 * 2**8 + 2 * 2**9
STALL_MARGIN_MESSAGES = 164
# Hard-coded burst (ROUTERTL-002): 0x55/0xAA first for the baud lock, then a fixed pattern; one message per byte, so
# the burst is the buffer plus the margin and a UART message has to wait.
BURST = [0x55, 0xAA] + [(0x11 * k + 0x07) & 0xFF
                        for k in range(GATHER_UART_BUFFER_MESSAGES + STALL_MARGIN_MESSAGES - 2)]
DRAIN_LIMIT_CYCLES = 3_000_000        # 30 ms


def _scope(handle, *names):
    for name in names:
        try:
            return getattr(handle, name)
        except AttributeError:
            continue
    raise AttributeError(f"none of {names} under {handle._path}")


def _bits(handle) -> list[int]:
    text = handle.value.binstr
    return [1 if c == "1" else 0 for c in text]


class StallMonitor:
    """Counts, every clock, UART req-and-not-ack cycles and the episodes they form, per datalogger instance."""

    def __init__(self, dut):
        self.dut = dut
        uart = _scope(dut.u_gather, "GEN_UART_BLOCK", "gen_uart_block")
        self.req = uart.uartReq
        self.ack = uart.uartAck
        self.cycles = 0
        self.episodes = 0
        self.longest = 0
        self._run: list[int] = []
        self._on = True

    async def run(self):
        while self._on:
            await RisingEdge(self.dut.CLK)
            req, ack = _bits(self.req), _bits(self.ack)
            if not self._run:
                self._run = [0] * len(req)
            for i, (r, a) in enumerate(zip(req, ack)):
                if r and not a:
                    self.cycles += 1
                    if self._run[i] == 0:
                        self.episodes += 1
                    self._run[i] += 1
                    self.longest = max(self.longest, self._run[i])
                else:
                    self._run[i] = 0

    def stop(self):
        self._on = False


async def _ramp_timestamp(dut):
    t = 0
    while True:
        await RisingEdge(dut.CLK)
        t = (t + 1) & 0xFFFFFFFF
        dut.TIMESTAMP.value = t


@cocotb.test()
async def test_drop_counter_counts_stall_cycles_and_the_stalled_frames_arrive(dut):
    env = TbEnv(dut, clk="CLK", rst="RST", period_ns=PERIOD_NS)
    await env.start_clock()
    dut.RST.value = 1
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0
    dut.DOUT_REQ.value = 0
    dut.UART_IN.value = 1
    await ClockCycles(dut.CLK, 10)
    dut.RST.value = 0
    await RisingEdge(dut.CLK)
    cocotb.start_soon(_ramp_timestamp(dut))

    dut.CONFIG.value = (UART0_ID & 0x1F) << 11
    await ClockCycles(dut.CLK, 3)
    dut.CONFIG.value = ((UART0_ID & 0x1F) << 11) | 0x03      # Enable=1, AutoSync=1
    await ClockCycles(dut.CLK, 100)

    drop_sig = _scope(dut.u_gather, "uartDropCnt_r", "uart_drop_cnt_r")   # the two gather generators' names
    pkt_sig = _scope(dut.u_gather, "uartPktCnt_r", "uart_pkt_cnt_r")
    ovf_sig = _scope(dut.u_gather, "uartOvfCnt_r", "uart_ovf_cnt_r")
    drop0, pkt0, ovf0 = int(drop_sig.value), int(pkt_sig.value), int(ovf_sig.value)
    mon = StallMonitor(dut)
    cocotb.start_soon(mon.run())

    # Back-pressure for the whole burst; note how many UART messages the gather took before the first one waited.
    uart = UartSource(dut.UART_IN, baud=BAUD, bits=8, stop_bits=1, parity="none")
    sender = cocotb.start_soon(uart.write_bytes(BURST))
    first_wait = {}

    async def note_first_wait():
        while mon.longest <= 1:
            await RisingEdge(dut.CLK)
        first_wait["pkts"] = int(pkt_sig.value) - pkt0
        first_wait["t_us"] = round(cocotb.utils.get_sim_time("us"))

    cocotb.start_soon(note_first_wait())
    await sender
    await ClockCycles(dut.CLK, 2000)
    held_pkts = int(pkt_sig.value) - pkt0
    level = _scope(dut.u_gather, "burstLevelSum")
    try:
        arb = dut.u_gather.GEN_ARB.i_2nd_layer_burst_arbiter
        out_cnt = int(_scope(arb, "GEN_FIFO_OUT").fifoOutDataCnt.value)
    except (AttributeError, ValueError):
        out_cnt = -1                           # not reachable in this simulator's hierarchy
    dut._log.info(f"DS-P2.476 at release: arbiter output FIFO holds {out_cnt} words")
    dut._log.info(f"DS-T2.103 first wait: {first_wait.get('pkts')} UART messages accepted before the first waited "
                  f"(t={first_wait.get('t_us')} us)")
    dut._log.info(f"DS-P2.476 at release: {held_pkts} UART messages accepted while DOUT_REQ was low, arbiter input "
                  f"FIFOs hold {int(level.value)} words, DOUT_VALID={dut.DOUT_VALID.value}, "
                  f"t={cocotb.utils.get_sim_time('us'):.0f} us, line done={sender.done()}")
    frames = []
    dut.DOUT_REQ.value = 1
    quiet = 0
    for _ in range(DRAIN_LIMIT_CYCLES):
        await RisingEdge(dut.CLK)
        if int(dut.DOUT_VALID.value) == 1:
            frames.append((int(dut.DOUT_DATALOGGER_ID.value), int(dut.DOUT_PAYLOAD.value)))
            quiet = 0
        else:
            quiet += 1
        if quiet > 300_000:                        # 3 ms without output: the held backlog has drained
            break
    assert quiet > 300_000, f"the held UART backlog did not drain within {DRAIN_LIMIT_CYCLES} clocks"
    await ClockCycles(dut.CLK, 4)
    mon.stop()
    await RisingEdge(dut.CLK)

    drop = int(drop_sig.value) - drop0
    pkt = int(pkt_sig.value) - pkt0
    ovf = int(ovf_sig.value) - ovf0
    captured = [pw & 0xFF for sid, pw in frames if sid == UART0_ID and ((pw >> 24) & 0x7) == MSG_TYPE_PAYLOAD]
    dut._log.info(f"DS-P2.476: drop +{drop}, pkt +{pkt}, sampled stall cycles {mon.cycles} in {mon.episodes} "
                  f"episodes, longest {mon.longest}; {len(captured)}/{len(BURST)} bytes delivered; "
                  f"edge overflow +{ovf}")

    assert mon.longest > 1, ("no UART message waited more than one cycle: the back-pressure never reached the "
                             "UART arbiter input, so this run cannot judge the counter's unit")
    assert len(BURST) == 1700
    assert ovf == 0, f"the UART datalogger refused {ovf} line edges: its capture FIFO overflowed"
    assert len(captured) == 1700, f"{len(captured)} of 1700 bytes delivered"
    assert captured == BURST, (f"stalled UART bytes were lost or changed: got {len(captured)} "
                               f"{[hex(x) for x in captured[:8]]}…, expected {len(BURST)}")
    assert drop == mon.cycles, f"the drop counter rose by {drop}, but {mon.cycles} stall cycles were sampled"
    assert mon.cycles > mon.episodes, (f"{mon.cycles} stall cycles in {mon.episodes} episodes: cannot tell a "
                                       "per-cycle counter from a per-frame one")


def main():
    run_simulation(
        top_level="tb_datalogger_gather_uart",
        module=Path(__file__).stem,
        custom_libraries=scoped_libraries("tb_datalogger_gather_uart"),
        work_lib="tich",
    )


if __name__ == "__main__":
    main()
