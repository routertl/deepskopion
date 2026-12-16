# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
DS-T2.103: uart_datalogger holds every frame until UART_MSG_RDY takes it.

Before DS-T2.103 a payload or status frame was a one-cycle UART_MSG_VLD pulse: a consumer that was not ready on that
cycle lost the byte (measured in the gather: 166 of 1700 bytes once its 1536-message buffer was full). The lifecycle
ENABLED/DISABLED frame was a one-cycle pulse too.

  1. a consumer that stalls every frame (37, 1537, 1, 0 and 3137 cycles in turn): each frame stays on UART_MSG_OUT,
     unchanged, until it is taken; every byte is delivered once and byte-exact; no edge is refused (UART_EDGE_OVF).
     The output register absorbs one frame, so only a stall longer than a byte makes the frame generator hold its
     next frame; at least ten such holds last longer than half a bit at 1 Mbaud (50 cycles), so a replay that kept
     running while the frame generator waited would sample the next byte in the wrong bit;
  2. the logger is disabled while the consumer is not ready: the DISABLED frame is held and delivered once when the
     consumer is ready again;
  3. the consumer takes nothing from enabling until after calibration: the ENABLED frame stays offered, unchanged,
     the frame generator holds the CONFIG frame in IDLE behind it, and the consumer then takes ENABLED and exactly
     one CONFIG frame, and payload follows;
  4. while the consumer is not ready, a payload word is offered and the logger is disabled and enabled again: the
     offered word stays unchanged, and the consumer then takes exactly that word, DISABLED, ENABLED;
  5. the same with the ENABLED frame itself offered: it stays unchanged, then ENABLED, DISABLED, ENABLED;
  6. disable, enable, disable while ENABLED is offered: the queue is full at the third marker, the no-op pair is
     dropped, and the consumer takes ENABLED, DISABLED (alternating, ending in the logger's state).

Tests 1 and 3 also check, at every hold start, that the frame generator is where its start detector and baud
generator are not in use (HoldStartChecker): the premise that lets the RTL hold without gating them.

All stimulus is hard-coded (ROUTERTL-002).
"""

import sys
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

current_dir = Path(__file__).resolve().parent
import sim.cocotb  # noqa: E402
_sdk_file = getattr(sim.cocotb, "__file__", None)
sdk_cocotb_path = Path(_sdk_file).parent if _sdk_file else Path(list(sim.cocotb.__path__)[0])
if sdk_cocotb_path.exists():
    sys.path.insert(0, str(sdk_cocotb_path))
sys.path.insert(0, str(current_dir))

from engine.simulation import run_simulation  # noqa: E402
from uart_datalogger_test_utils import (  # noqa: E402
    GENERICS, CUSTOM_LIBRARIES, setup_dut, UartDataloggerMsgReassembler,
)
from rr_cocotb_tb.drivers.uart_master import UartSource  # noqa: E402
from sdk.cocotb_helpers import requires  # noqa: E402

BAUD_RATE = 1_000_000
DATA_BITS = 8
MSG_TYPE_CONFIG = 0b001
EVENT_TYPE = 0b100
ENABLED = 0x05
DISABLED = 0x06
DEV_ID = GENERICS["G_UART_DEV_ID"]
# Calibration bytes: 0x55/0xAA give clean adjacent-bit edges, then a fixed spread of values.
CAL_BYTES = [0x55, 0xAA] * 10 + [(0x3B * k + 0x11) & 0xFF for k in range(130)]
PAYLOAD = [(0x11 * k + 0x07) & 0xFF for k in range(60)]
# The output register takes one frame; a stall longer than a byte (1000 clocks at 1 Mbaud) makes the frame
# generator hold its next frame, and the edge replay pause with it, for longer than half a bit (50 clocks).
STALLS = [37, 1537, 1, 0, 3137]
# CONFIG payload: bit 0 Enable, bit 1 autoSync (0 = explicit format), bits 4:2 data bits - 5 (3 = 8), no parity,
# one stop bit. The baud is still measured from the calibration edges. Explicit 8N1 keeps the test about the hold:
# autoSync's format guess on these bytes is not what is tested here.
CONFIG_8N1 = 0x0D


async def _calibrated(dut):
    """Enable, calibrate on CAL_BYTES with an always-ready consumer, and wait until the CONFIG frame is taken."""
    await setup_dut(dut)
    dut.CONFIG.value = (DEV_ID & 0x1F) << 11                     # prime the device-id match
    await ClockCycles(dut.CLK, 3)
    dut.CONFIG.value = ((DEV_ID & 0x1F) << 11) | CONFIG_8N1      # Enable, explicit 8N1 (autoSync off)
    await ClockCycles(dut.CLK, 100)
    taken = []

    async def watch_config():
        # Every clock: the CONFIG frame is taken in one cycle when the consumer is ready, and it can be taken
        # while the calibration bytes are still being sent.
        while not taken:
            await RisingEdge(dut.CLK)
            await ReadOnly()
            if (int(dut.UART_MSG_VLD.value) == 1 and int(dut.UART_MSG_RDY.value) == 1
                    and ((int(dut.UART_MSG_OUT.value) >> 24) & 0x7) == MSG_TYPE_CONFIG):
                taken.append(int(dut.UART_MSG_OUT.value))

    cocotb.start_soon(watch_config())
    uart = UartSource(dut.UART_IN, baud=BAUD_RATE, bits=DATA_BITS, stop_bits=1, parity="none")
    await uart.write_bytes(CAL_BYTES)
    for _ in range(60_000):
        if taken:
            break
        await RisingEdge(dut.CLK)
    else:
        assert False, "positive control failed: no CONFIG frame was taken after calibration"
    assert int(dut.calibrationFail_r.value) == 0, "positive control failed: calibration ended FAILED"
    dut._log.info(f"DS-T2.103 CONFIG frame taken: {taken[0]:#010x}")
    await ClockCycles(dut.CLK, 2000)    # let the calibration bytes' replay finish
    return uart


# uart_frame_gen t_fsm_uart_frame_gen, in declaration order.
FSM_STATES = ("IDLE", "WAIT_START", "SAMPLE_START_BIT", "CHECK_START", "SAMPLE_BITS", "WAIT_STOP", "CHECK_STOP",
              "SAMPLE_PARITY", "RESOLVE_PARITY", "CHECK_PARITY", "GENERATE_MSG", "SEND_MSG_A", "SEND_MSG_B", "PAUSE")


class HoldStartChecker:
    """White-box check of the premise that lets the frame generator hold without gating its sampler.

    The start detector and the baud generator are not frozen by a hold (uart_frame_gen.vhd, comment at holdMsg).
    That is safe only because a hold starts where neither is in use: in IDLE (the CONFIG frame), in SEND_MSG_A, or
    in the first WAIT_START cycle while waitStart_r is still '0'. Every hold start is checked here, so an FSM change
    that raises a frame anywhere else fails this test instead of silently needing the gating back.
    """

    def __init__(self, dut):
        self.fg = dut.i_uart_frame_gen
        self.clk = dut.CLK
        self.starts = []
        self.lengths = []                # clocks each hold lasted
        self.bad = []

    def _state(self):
        v = self.fg.fsmUartFrameGen_r.value
        try:
            return FSM_STATES[int(v)]
        except (TypeError, ValueError, IndexError):
            return str(v).upper()

    async def run(self):
        prev = 0
        run = 0
        while True:
            await RisingEdge(self.clk)
            await ReadOnly()
            hold = int(self.fg.holdMsg.value)
            if hold:
                run += 1
            elif prev:
                self.lengths.append(run)
                run = 0
            if hold and not prev:
                state, wait_start = self._state(), int(self.fg.waitStart_r.value)
                self.starts.append(state)
                if not (state in ("IDLE", "SEND_MSG_A") or (state == "WAIT_START" and wait_start == 0)):
                    self.bad.append((get_sim_time("ns"), state, wait_start))
            prev = hold

    def assert_premise(self):
        assert not self.bad, (f"a hold started where the sampler is in use (time ns, FSM state, waitStart_r): "
                              f"{self.bad[:4]}; the start detector and baud generator would need hold gating")


class OverflowCounter:
    def __init__(self, sig):
        self.sig = sig
        self.pulses = 0

    async def run(self):
        while True:
            await RisingEdge(self.sig)
            self.pulses += 1


@cocotb.test()
@requires("UART-REQ-21")
async def test_a_stalling_consumer_gets_every_frame_once_and_unchanged(dut):
    uart = await _calibrated(dut)
    premise = HoldStartChecker(dut)
    cocotb.start_soon(premise.run())
    ovf = OverflowCounter(dut.UART_EDGE_OVF)
    cocotb.start_soon(ovf.run())
    reasm = UartDataloggerMsgReassembler(DATA_BITS, dut._log)
    state = {"frames": 0, "changed": [], "stop": False}

    # RDY is low whenever a frame is first seen and high for exactly one edge, the transfer: a frame is waited on
    # for STALLS[k] more cycles, checked unchanged every cycle, then taken on the next edge.
    async def consumer():
        k = 0
        while not state["stop"]:
            await RisingEdge(dut.CLK)
            await ReadOnly()
            if int(dut.UART_MSG_VLD.value) != 1:
                continue
            value = int(dut.UART_MSG_OUT.value)
            stall = STALLS[k % len(STALLS)]
            k += 1
            for _ in range(stall):
                await RisingEdge(dut.CLK)
                await ReadOnly()
                if int(dut.UART_MSG_VLD.value) != 1 or int(dut.UART_MSG_OUT.value) != value:
                    state["changed"].append((value, int(dut.UART_MSG_VLD.value), int(dut.UART_MSG_OUT.value)))
            await FallingEdge(dut.CLK)
            dut.UART_MSG_RDY.value = 1
            await ReadOnly()               # what the port holds now is what the next rising edge transfers
            assert int(dut.UART_MSG_VLD.value) == 1, "the frame was withdrawn before the consumer took it"
            taken = int(dut.UART_MSG_OUT.value)
            assert taken == value, f"the frame changed while held: presented {value:#010x}, taken {taken:#010x}"
            await RisingEdge(dut.CLK)      # the transfer: VLD and RDY on this edge
            state["frames"] += 1
            reasm.push(taken)
            await FallingEdge(dut.CLK)
            dut.UART_MSG_RDY.value = 0

    await FallingEdge(dut.CLK)
    dut.UART_MSG_RDY.value = 0
    before = len(reasm.get_results())
    task = cocotb.start_soon(consumer())
    await uart.write_bytes(PAYLOAD)
    await Timer(3, unit="ms")
    state["stop"] = True
    await ClockCycles(dut.CLK, 200)
    task.kill()
    dut.UART_MSG_RDY.value = 1
    got = reasm.get_results()[before:]
    dut._log.info(f"DS-T2.103 1: hold starts by FSM state {sorted(set(premise.starts))}, {len(premise.starts)} in all")
    long_holds = sum(1 for n in premise.lengths if n > 50)
    dut._log.info(f"DS-T2.103 1: {state['frames']} frames taken, {long_holds} frame-generator holds past half a bit "
                  f"(longest {max(premise.lengths, default=0)}), {len(got)}/{len(PAYLOAD)} bytes, "
                  f"{len(state['changed'])} changed cycles, {ovf.pulses} UART_EDGE_OVF pulses")
    premise.assert_premise()
    assert not state["changed"], f"a held frame changed or was withdrawn: {state['changed'][:4]}"
    assert got == PAYLOAD, (f"payload not delivered byte-exact and once: got {len(got)} bytes "
                            f"{[hex(x) for x in got[:8]]}…, expected {[hex(x) for x in PAYLOAD[:8]]}…")
    assert ovf.pulses == 0, f"{ovf.pulses} edges were refused under stalls this short"
    # Positive control, checked last: only a pass needs it, to show the long stalls really happened.
    assert long_holds >= 10, (f"positive control failed: only {long_holds} frame-generator holds lasted past half a "
                              "bit, so a replay that kept running would not have been caught")


@cocotb.test()
@requires("UART-REQ-21")
async def test_the_disabled_frame_waits_for_a_consumer_that_is_not_ready(dut):
    await _calibrated(dut)
    await FallingEdge(dut.CLK)
    dut.UART_MSG_RDY.value = 0
    await ClockCycles(dut.CLK, 20)
    dut.CONFIG.value = (DEV_ID & 0x1F) << 11          # Enable=0: the falling edge gives the DISABLED frame
    await ClockCycles(dut.CLK, 300)
    taken = []
    await FallingEdge(dut.CLK)
    dut.UART_MSG_RDY.value = 1
    for _ in range(300):
        await ReadOnly()                 # between edges: VLD here with RDY high is a transfer on the next edge
        if int(dut.UART_MSG_VLD.value) == 1:
            taken.append(int(dut.UART_MSG_OUT.value))
        await RisingEdge(dut.CLK)
        await FallingEdge(dut.CLK)
    disabled = [v for v in taken if ((v >> 27) & 0x1F, (v >> 24) & 0x7, v & 0xFF) == (DEV_ID, EVENT_TYPE, DISABLED)]
    dut._log.info(f"DS-T2.103 2: {len(taken)} frames taken after RDY returned: {[hex(v) for v in taken]}")
    assert len(disabled) == 1, (f"{len(disabled)} DISABLED frames reached a consumer that was not ready when the "
                                "logger was disabled; expected exactly one")



@cocotb.test()
@requires("UART-REQ-21")
async def test_the_config_frame_waits_for_a_consumer_that_is_not_ready(dut):
    """3. The consumer takes nothing from enabling until after calibration: the output register keeps offering the
    ENABLED frame, unchanged, the frame generator holds the CONFIG frame in IDLE behind it, and when the consumer is
    ready it takes ENABLED, then exactly one CONFIG frame; the line keeps being captured meanwhile, so payload
    follows."""
    await setup_dut(dut)
    premise = HoldStartChecker(dut)
    cocotb.start_soon(premise.run())
    await FallingEdge(dut.CLK)
    dut.UART_MSG_RDY.value = 0
    dut.CONFIG.value = (DEV_ID & 0x1F) << 11
    await ClockCycles(dut.CLK, 3)
    dut.CONFIG.value = ((DEV_ID & 0x1F) << 11) | CONFIG_8N1
    # Enabling raises the ENABLED lifecycle frame first. It is left untaken, so the output register is still full
    # when calibration raises the CONFIG frame, and the frame generator must hold CONFIG in IDLE.
    for _ in range(1000):
        await RisingEdge(dut.CLK)
        await ReadOnly()
        if int(dut.UART_MSG_VLD.value) == 1:
            break
    enabled = int(dut.UART_MSG_OUT.value)
    assert int(dut.UART_MSG_VLD.value) == 1 and ((enabled >> 27) & 0x1F, (enabled >> 24) & 0x7, enabled & 0xFF) == (
        DEV_ID, EVENT_TYPE, ENABLED), f"positive control failed: no ENABLED frame after enabling ({enabled:#010x})"
    await ClockCycles(dut.CLK, 100)
    uart = UartSource(dut.UART_IN, baud=BAUD_RATE, bits=DATA_BITS, stop_bits=1, parity="none")
    sender = cocotb.start_soon(uart.write_bytes(CAL_BYTES))
    fg = dut.i_uart_frame_gen
    raised = False
    for _ in range(200_000):             # until calibration raises the CONFIG frame inside the frame generator
        await RisingEdge(dut.CLK)
        await ReadOnly()
        if int(fg.msgVld_r.value) == 1:
            raised = True
            break
    assert raised, "positive control failed: calibration never raised the CONFIG frame"
    config_word = int(fg.MSG_OUT.value)  # the CONFIG word as first presented by the frame generator
    assert ((config_word >> 24) & 0x7) == MSG_TYPE_CONFIG, f"the first raised frame is not CONFIG: {config_word:#010x}"
    changed = 0
    config_changed = 0
    for _ in range(500):                 # the port keeps offering ENABLED, unchanged, while CONFIG waits behind it
        await RisingEdge(dut.CLK)
        await ReadOnly()
        if int(dut.UART_MSG_VLD.value) != 1 or int(dut.UART_MSG_OUT.value) != enabled:
            changed += 1
        if int(fg.msgVld_r.value) != 1 or int(fg.MSG_OUT.value) != config_word:
            config_changed += 1
    await sender
    await FallingEdge(dut.CLK)
    dut.UART_MSG_RDY.value = 1
    taken = []
    for _ in range(40_000):
        await ReadOnly()                 # between edges: VLD here with RDY high is a transfer on the next edge
        if int(dut.UART_MSG_VLD.value) == 1:
            taken.append(int(dut.UART_MSG_OUT.value))
        await RisingEdge(dut.CLK)
        await FallingEdge(dut.CLK)
    configs = [v for v in taken if ((v >> 24) & 0x7) == MSG_TYPE_CONFIG]
    payloads = [v for v in taken if ((v >> 24) & 0x7) in (0b010, 0b011)]
    dut._log.info(f"DS-T2.103 3: ENABLED {enabled:#010x} offered while CONFIG waited 500 cycles ({changed} changed); "
                  f"after RDY returned {len(configs)} CONFIG and {len(payloads)} payload frames taken, first "
                  f"{[hex(v) for v in taken[:2]]}; hold starts {premise.starts[:6]}")
    premise.assert_premise()
    assert changed == 0, f"the offered ENABLED frame changed or was withdrawn on {changed} of 500 cycles"
    assert taken[:1] == [enabled], f"the offered ENABLED frame was not taken first: {[hex(v) for v in taken[:2]]}"
    assert config_changed == 0, f"the held CONFIG word changed or fell on {config_changed} of 500 cycles"
    assert len(configs) == 1 and taken[1] == config_word, (
        f"expected exactly the held CONFIG word {config_word:#010x} right after ENABLED: {[hex(v) for v in taken[:3]]}")
    assert "IDLE" in premise.starts, "positive control failed: the CONFIG hold in IDLE was not seen"
    assert len(payloads) > 0, "positive control failed: no payload frame followed the CONFIG frame"



@cocotb.test()
@requires("UART-REQ-21")
async def test_an_enable_toggle_during_a_stall_delivers_every_offered_word_in_order(dut):
    """4. While the consumer is not ready, a payload word is offered, then the logger is disabled and enabled again.
    The offered word never changes or falls while RDY is low (a disable must not withdraw it, a lifecycle frame must
    not replace it), and when RDY returns the consumer takes exactly: that payload word, DISABLED, ENABLED."""
    uart = await _calibrated(dut)
    await FallingEdge(dut.CLK)
    dut.UART_MSG_RDY.value = 0
    cocotb.start_soon(uart.write_bytes(PAYLOAD[:3]))
    offered = None
    for _ in range(20_000):
        await RisingEdge(dut.CLK)
        await ReadOnly()
        if int(dut.UART_MSG_VLD.value) == 1:
            offered = int(dut.UART_MSG_OUT.value)
            break
    assert offered is not None and ((offered >> 24) & 0x7) in (0b010, 0b011), (
        f"positive control failed: no payload word was offered while the consumer was not ready ({offered})")
    unstable = []
    watching = {"on": True}

    async def watch():
        while watching["on"]:
            await RisingEdge(dut.CLK)
            await ReadOnly()
            if int(dut.UART_MSG_VLD.value) != 1 or int(dut.UART_MSG_OUT.value) != offered:
                unstable.append((get_sim_time("ns"), int(dut.UART_MSG_VLD.value), int(dut.UART_MSG_OUT.value)))

    cocotb.start_soon(watch())
    await ClockCycles(dut.CLK, 200)
    dut.CONFIG.value = (DEV_ID & 0x1F) << 11                     # disable: DISABLED, and the logger resets
    await ClockCycles(dut.CLK, 300)
    dut.CONFIG.value = ((DEV_ID & 0x1F) << 11) | CONFIG_8N1      # enable again: ENABLED
    await ClockCycles(dut.CLK, 300)
    watching["on"] = False
    await FallingEdge(dut.CLK)
    dut.UART_MSG_RDY.value = 1
    taken = []
    for _ in range(300):
        await ReadOnly()                 # between edges: VLD here with RDY high is a transfer on the next edge
        if int(dut.UART_MSG_VLD.value) == 1:
            taken.append(int(dut.UART_MSG_OUT.value))
        await RisingEdge(dut.CLK)
        await FallingEdge(dut.CLK)

    def kind(v):
        return ((v >> 27) & 0x1F, (v >> 24) & 0x7, v & 0xFF)

    dut._log.info(f"DS-T2.103 4: offered {offered:#010x}; {len(unstable)} unstable cycles while not ready; taken "
                  f"{[hex(v) for v in taken]}")
    assert not unstable, f"the offered word changed or fell while the consumer was not ready: {unstable[:4]}"
    assert len(taken) == 3, f"expected exactly 3 transfers (payload, DISABLED, ENABLED), got {[hex(v) for v in taken]}"
    assert taken[0] == offered, f"the offered payload word {offered:#010x} was not the first taken ({taken[0]:#010x})"
    assert kind(taken[1]) == (DEV_ID, EVENT_TYPE, DISABLED), f"second transfer is not DISABLED: {taken[1]:#010x}"
    assert kind(taken[2]) == (DEV_ID, EVENT_TYPE, ENABLED), f"third transfer is not ENABLED: {taken[2]:#010x}"



async def _toggle_while_enabled_is_offered(dut, toggles):
    """Enable with the consumer not ready, so ENABLED stays offered; then apply *toggles* (each True = enable,
    False = disable) 300 cycles apart; return (ENABLED word, unstable cycles while not ready, words taken after)."""
    await setup_dut(dut)
    await FallingEdge(dut.CLK)
    dut.UART_MSG_RDY.value = 0
    dut.CONFIG.value = (DEV_ID & 0x1F) << 11
    await ClockCycles(dut.CLK, 3)
    dut.CONFIG.value = ((DEV_ID & 0x1F) << 11) | CONFIG_8N1
    for _ in range(1000):
        await RisingEdge(dut.CLK)
        await ReadOnly()
        if int(dut.UART_MSG_VLD.value) == 1:
            break
    offered = int(dut.UART_MSG_OUT.value)
    assert int(dut.UART_MSG_VLD.value) == 1 and ((offered >> 27) & 0x1F, (offered >> 24) & 0x7, offered & 0xFF) == (
        DEV_ID, EVENT_TYPE, ENABLED), f"positive control failed: no ENABLED frame after enabling ({offered:#010x})"
    unstable = []
    watching = {"on": True}

    async def watch():
        while watching["on"]:
            await RisingEdge(dut.CLK)
            await ReadOnly()
            if int(dut.UART_MSG_VLD.value) != 1 or int(dut.UART_MSG_OUT.value) != offered:
                unstable.append((get_sim_time("ns"), int(dut.UART_MSG_VLD.value), int(dut.UART_MSG_OUT.value)))

    cocotb.start_soon(watch())
    for enable in toggles:
        await ClockCycles(dut.CLK, 300)
        dut.CONFIG.value = ((DEV_ID & 0x1F) << 11) | (CONFIG_8N1 if enable else 0)
    await ClockCycles(dut.CLK, 300)
    watching["on"] = False
    await FallingEdge(dut.CLK)
    dut.UART_MSG_RDY.value = 1
    taken = []
    for _ in range(300):
        await ReadOnly()                 # between edges: VLD here with RDY high is a transfer on the next edge
        if int(dut.UART_MSG_VLD.value) == 1:
            taken.append(int(dut.UART_MSG_OUT.value))
        await RisingEdge(dut.CLK)
        await FallingEdge(dut.CLK)
    return offered, unstable, taken


def _lifecycle_codes(words):
    return [(w & 0xFF) if ((w >> 27) & 0x1F, (w >> 24) & 0x7) == (DEV_ID, EVENT_TYPE) else None for w in words]


@cocotb.test()
@requires("UART-REQ-21")
async def test_a_disable_and_enable_while_enabled_is_offered_keep_it_and_queue_both(dut):
    """5. ENABLED is offered and not taken; the logger is disabled and enabled again: the offered ENABLED word never
    changes or falls, and the consumer then takes exactly ENABLED, DISABLED, ENABLED."""
    offered, unstable, taken = await _toggle_while_enabled_is_offered(dut, [False, True])
    dut._log.info(f"DS-T2.103 5: offered {offered:#010x}; {len(unstable)} unstable cycles; "
                  f"taken {[hex(v) for v in taken]}")
    assert not unstable, f"the offered ENABLED word changed or fell while the consumer was not ready: {unstable[:4]}"
    assert taken[:1] == [offered], f"the offered ENABLED word was not taken first: {[hex(v) for v in taken]}"
    assert _lifecycle_codes(taken) == [ENABLED, DISABLED, ENABLED], (
        f"expected ENABLED, DISABLED, ENABLED, got {[hex(v) for v in taken]}")


@cocotb.test()
@requires("UART-REQ-21")
async def test_a_toggle_that_overflows_the_lifecycle_queue_keeps_the_markers_alternating(dut):
    """6. ENABLED is offered and not taken; disable, enable, disable: the third marker finds the two-entry queue full,
    so the queued ENABLED and this DISABLED (a pair with no net effect) are dropped. The offered word never changes,
    and the consumer takes exactly ENABLED, DISABLED: the markers still alternate and end in the logger's state."""
    offered, unstable, taken = await _toggle_while_enabled_is_offered(dut, [False, True, False])
    dut._log.info(f"DS-T2.103 6: offered {offered:#010x}; {len(unstable)} unstable cycles; "
                  f"taken {[hex(v) for v in taken]}")
    assert not unstable, f"the offered ENABLED word changed or fell while the consumer was not ready: {unstable[:4]}"
    assert taken[:1] == [offered], f"the offered ENABLED word was not taken first: {[hex(v) for v in taken]}"
    assert _lifecycle_codes(taken) == [ENABLED, DISABLED], f"expected ENABLED, DISABLED, got {[hex(v) for v in taken]}"


def main():
    run_simulation(
        top_level="uart_datalogger",
        module=Path(__file__).stem,
        top_level_lang="vhdl",
        generics=GENERICS,
        custom_libraries=CUSTOM_LIBRARIES,
        work_lib="tich",
    )


if __name__ == "__main__":
    main()
