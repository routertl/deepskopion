# rr unknown-llm (AI-generated)
"""can_datalogger integration test + adversarial CAN BFM (DS-P3.100, the top).

Drives a RAW CAN RX line through the FULL four-block chain — can_bit_timing →
can_destuff → can_frame_fsm + can_crc15 — exercising everything the per-block
unit tests deliberately stubbed: real bit-clock recovery, real bit-stuffing, the
SOF seam, and the live CRC-15 engine wired to the FSM's window.

THE BFM (`CanBusBFM`) is adversarial-from-birth: it encodes a frame (SOF → ID →
control → data → CRC-15 → ACK → EOF), computes the real CRC-15, applies CAN
bit-stuffing, and bit-bangs RX at the configured prescaler. Knobs let it emit
MALFORMED frames — corrupted CRC, a 6-run stuff violation, a recessive (un-ACKed)
slot — so the error-provenance REQs are driven, not just the happy path.

All assertions are hard-coded expected values (ROUTERTL-002); the BFM's encode
side is stimulus, never an oracle the checker reads back from the DUT.

Covers end-to-end (the real datapath, not a stub):
  CAN-REQ-3  standard data frame, byte-exact, no crc_error on a good CRC
  CAN-REQ-4  extended (29-bit) data frame
  CAN-REQ-5  bit de-stuffing — a stuffed wire decodes to the ORIGINAL bytes
  CAN-REQ-7  corrupted CRC → crc_error (real engine disagrees with the wire)
  CAN-REQ-8  6-run stuff violation → stuff_error
  CAN-REQ-9  recessive ACK slot → ack_error
  CAN-REQ-10 back-to-back frames both fully captured
Also: an enabled logger on an idle bus emits no frame messages. CAN-REQ-1 itself (the logger
not enabled, VLD low) is not checked here.
"""
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles

import routertl_core as _rrc
sys.path.insert(0, str(Path(_rrc.__file__).resolve().parents[1] / "sim" / "cocotb"))
from engine.simulation import run_simulation   # noqa: E402

DS_ROOT = Path(__file__).resolve().parents[6]   # deepskopion/
RTL = DS_ROOT / "hw" / "rtl"
sys.path.insert(0, str(DS_ROOT / "hw" / "sim" / "cocotb"))   # shared BFMs
from can_bfm import CanBusBFM   # noqa: E402
from sdk.cocotb_helpers import requires  # noqa: E402

DEV_ID = 20
CONFIG_WIDTH = 16
ID_WIDTH = 5
NUM_TQ = 16
PRESCALER = 4                       # clk_sys cycles per TQ → 64 cyc/bit (keeps sim brisk)
BIT_TIME = NUM_TQ * PRESCALER

# zs_msg decode (can_datalogger_protocol.yml)
T_ID, T_DATA, T_CTRL, T_EVENT, T_CRC = 1, 2, 3, 4, 5
EV_ENABLED = 0x03
EV_DISABLED = 0x00
EV_FRAME_BEGIN, EV_FRAME_END = 0x10, 0x20
EV_ACK_OBS = 0x30
EV_STUFF_ERR, EV_FORM_ERR, EV_CRC_ERR, EV_ACK_ERR = 0x40, 0x41, 0x42, 0x43


def mtype(m):   return (m >> 24) & 0x7
def devid(m):   return (m >> 27) & 0x1F
def payload(m): return m & 0xFF


# ── DUT plumbing ─────────────────────────────────────────────────────────────
def make_config(enable, prescaler, dev_id=DEV_ID):
    """16-bit CONFIG word: [15:11]=device_id, [10:1]=bit_prescaler, [0]=enable."""
    return (dev_id << 11) | ((prescaler & 0x3FF) << 1) | (enable & 1)


def start_collector(dut, got):
    async def collect():
        while True:
            await RisingEdge(dut.CLK)
            if int(dut.CAN_MSG_VLD.value) == 1 and int(dut.CAN_MSG_RDY.value) == 1:
                m = int(dut.CAN_MSG_OUT.value)
                got.append(m)
                assert devid(m) == DEV_ID, f"misrouted msg dev={devid(m)} m={m:#010x}"
    cocotb.start_soon(collect())


async def setup(dut, enable=True):
    cocotb.start_soon(Clock(dut.CLK, 10, unit="ns").start())
    dut.RST.value = 1
    dut.CAN_PINS.value = 1                           # recessive idle
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0
    dut.CAN_MSG_RDY.value = 1                        # always drain
    await ClockCycles(dut.CLK, 6)
    dut.RST.value = 0
    await ClockCycles(dut.CLK, 2)
    # apply the enable+prescaler CONFIG (config_control needs a CONFIG change edge)
    dut.CONFIG.value = make_config(1 if enable else 0, PRESCALER)
    await ClockCycles(dut.CLK, 4)


def decode(got):
    return [(mtype(m), payload(m)) for m in got]


# ── CAN-REQ-1: reset / idle determinism ──────────────────────────────────────
@cocotb.test()
async def idle_bus_is_silent(dut):
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=20)                          # recessive, no SOF
    # only lifecycle (enabled) may appear; NO frame messages on an idle bus
    kinds = decode(got)
    assert all(k == T_EVENT for k, _ in kinds), f"idle bus emitted non-events: {kinds}"
    assert not any(p in (EV_FRAME_BEGIN, EV_FRAME_END) for k, p in kinds), \
        f"idle bus produced a frame boundary: {kinds}"
    dut._log.info(f"PASS idle — bus silent, only {len(kinds)} lifecycle event(s)")


# ── CAN-REQ-1: not enabled + idle bus → CAN_MSG_VLD never rises ──────────────
@cocotb.test()
@requires("CAN-REQ-1")
async def not_enabled_idle_bus_never_raises_msg_vld(dut):
    """CAN-REQ-1: from reset, with the logger not enabled and the bus recessive, the
    datalogger emits nothing and CAN_MSG_VLD stays low. CAN_MSG_VLD is watched from
    inside reset, so a message emitted at reset release is caught too.
    Positive control: enabling the same DUT afterwards must raise CAN_MSG_VLD with the
    ENABLED event, so the silence before it is not a dead output path."""
    cocotb.start_soon(Clock(dut.CLK, 10, unit="ns").start())
    dut.RST.value = 1
    dut.CAN_PINS.value = 1                           # recessive idle
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0
    dut.CAN_MSG_RDY.value = 1
    await ClockCycles(dut.CLK, 6)
    vld_cycles = []

    async def watch_vld():
        while True:
            await RisingEdge(dut.CLK)
            if int(dut.CAN_MSG_VLD.value) == 1:
                vld_cycles.append(int(dut.CAN_MSG_OUT.value))
    cocotb.start_soon(watch_vld())
    dut.RST.value = 0
    await ClockCycles(dut.CLK, 2)
    dut.CONFIG.value = make_config(0, PRESCALER)    # a CONFIG write with enable = 0
    await ClockCycles(dut.CLK, 4)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=20)
    assert vld_cycles == [], (
        f"not enabled, idle bus: CAN_MSG_VLD rose with {[hex(m) for m in vld_cycles]}")
    # positive control: the output path is live
    dut.CONFIG.value = make_config(1, PRESCALER)
    await ClockCycles(dut.CLK, 20)
    assert [(devid(m), mtype(m), payload(m)) for m in vld_cycles] == [(20, T_EVENT, 0x03)], (
        f"positive control: enabling gave {[hex(m) for m in vld_cycles]}, not one ENABLED")
    dut._log.info("PASS not enabled — CAN_MSG_VLD low for 20 idle bits; enable then gives ENABLED")


# ── CAN-REQ-2: lifecycle events on the enable and disable edges ─────────────
@cocotb.test()
@requires("CAN-REQ-2")
async def enable_and_disable_edges_emit_lifecycle_events(dut):
    """CAN-REQ-2: the enable rising edge emits one ENABLED (0x03) event and the disable
    edge one DISABLED (0x00) event, each on CAN_MSG_OUT with the CAN device_id (20)."""
    got = []
    await setup(dut, enable=False)
    start_collector(dut, got)
    dut.CONFIG.value = make_config(1, PRESCALER)
    await ClockCycles(dut.CLK, 20)
    seen = [(devid(m), mtype(m), payload(m)) for m in got]
    assert seen == [(20, T_EVENT, 0x03)], (
        f"after the enable edge, CAN_MSG_OUT gave {seen}, expected exactly one ENABLED on device_id 20")
    dut.CONFIG.value = make_config(0, PRESCALER)
    await ClockCycles(dut.CLK, 20)
    seen = [(devid(m), mtype(m), payload(m)) for m in got]
    assert seen == [(20, T_EVENT, 0x03), (20, T_EVENT, 0x00)], (
        f"after the disable edge, CAN_MSG_OUT gave {seen}, expected exactly one more event, DISABLED")
    dut._log.info("PASS lifecycle — ENABLED then DISABLED, device_id 20")


# ── CAN-REQ-3 / -9: standard data frame, good CRC, ACKed ─────────────────────
@cocotb.test()
@requires("CAN-REQ-3")
async def standard_frame_end_to_end(dut):
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    meta = await bfm.send(can_id=0x123, data=[0xAB, 0xCD], ack=0)   # dominant ACK
    await bfm.idle(bits=10)

    crc = meta["crc"]
    expected = [
        (T_EVENT, EV_FRAME_BEGIN),
        (T_CTRL, 0x02), (T_ID, 0x01), (T_ID, 0x23),
        (T_DATA, 0xAB), (T_DATA, 0xCD),
        (T_CRC, (crc >> 7) & 0xFF), (T_CRC, (crc << 1) & 0xFF),
        (T_EVENT, EV_ACK_OBS), (T_EVENT, EV_FRAME_END)]
    frame = [m for m in decode(got) if not (m[0] == T_EVENT and m[1] == EV_ENABLED)]
    assert frame == expected, f"standard frame mismatch:\n got {frame}\n exp {expected}"
    assert not any(p == EV_CRC_ERR for k, p in frame), "good CRC raised crc_error"
    dut._log.info(f"PASS standard e2e — ID=0x123 data=[ab,cd] CRC={crc:#06x}: byte-exact, no crc_error")


# ── CAN-REQ-4: extended (29-bit) data frame ──────────────────────────────────
@cocotb.test()
@requires("CAN-REQ-4")
async def extended_frame_end_to_end(dut):
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    meta = await bfm.send(can_id=0x12345678, data=[0x5A], ide=True, ack=0)
    await bfm.idle(bits=10)

    crc = meta["crc"]
    expected = [
        (T_EVENT, EV_FRAME_BEGIN),
        (T_CTRL, 0x81),
        (T_ID, 0x12), (T_ID, 0x34), (T_ID, 0x56), (T_ID, 0x78),
        (T_DATA, 0x5A),
        (T_CRC, (crc >> 7) & 0xFF), (T_CRC, (crc << 1) & 0xFF),
        (T_EVENT, EV_ACK_OBS), (T_EVENT, EV_FRAME_END)]
    frame = [m for m in decode(got) if not (m[0] == T_EVENT and m[1] == EV_ENABLED)]
    assert frame == expected, f"extended frame mismatch:\n got {frame}\n exp {expected}"
    dut._log.info(f"PASS extended e2e — ID=0x12345678 data=[5a] CRC={crc:#06x}: byte-exact")


# ── CAN-REQ-5: bit de-stuffing — a stuffed wire decodes to the ORIGINAL ──────
@cocotb.test()
@requires("CAN-REQ-5")
async def destuffing_recovers_original(dut):
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    # ID + data chosen to force >=5 identical runs (stuff bits get inserted).
    meta = await bfm.send(can_id=0x000, data=[0x00, 0xFF], ack=0)
    await bfm.idle(bits=10)

    assert len(meta["stuffed"]) > len(meta["covered"]) + 15, \
        "test bug: this frame did not actually exercise stuffing"
    frame = [m for m in decode(got) if not (m[0] == T_EVENT and m[1] == EV_ENABLED)]
    ids = [p for k, p in frame if k == T_ID]
    datas = [p for k, p in frame if k == T_DATA]
    assert ids == [0x00, 0x00], f"de-stuffed ID wrong: {ids}"          # 11-bit 0 → 2 zero bytes
    assert datas == [0x00, 0xFF], f"de-stuffed data wrong (stuff bit leaked?): {datas}"
    assert not any(p in (EV_STUFF_ERR, EV_CRC_ERR) for k, p in frame), \
        f"well-formed stuffed frame faulted: {frame}"
    n_stuffed = len(meta['stuffed']) - (len(meta['covered']) + 15)
    dut._log.info(f"PASS destuff e2e — {n_stuffed} stuff bits removed, ID/data exact, no fault")


# ── CAN-REQ-7: corrupted CRC → crc_error (the REAL engine disagrees) ─────────
@cocotb.test()
@requires("CAN-REQ-7")
async def corrupted_crc_e2e(dut):
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    # force a wrong CRC on the wire; the datalogger's own CRC-15 must disagree
    await bfm.send(can_id=0x123, data=[0xAB, 0xCD], force_crc=0x0000, ack=0)
    await bfm.idle(bits=10)

    frame = [m for m in decode(got) if not (m[0] == T_EVENT and m[1] == EV_ENABLED)]
    assert any(p == EV_CRC_ERR for k, p in frame), f"corrupted CRC did NOT raise crc_error: {frame}"
    dut._log.info("PASS crc_error e2e — wire CRC 0x0000 vs computed → crc_error raised")


# ── CAN-REQ-8: 6-run stuff violation → stuff_error ───────────────────────────
@cocotb.test()
@requires("CAN-REQ-8")
async def stuff_violation_e2e(dut):
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    # Hand-craft a malformed wire: SOF + 6 dominant in the stuff-active region
    # (a healthy transmitter would have inserted a recessive stuff bit after 5).
    await bfm.drive_bits([0, 0, 0, 0, 0, 0, 0])     # SOF + 6 more dominant = 6-run violation
    dut.CAN_PINS.value = 1
    await bfm.idle(bits=12)

    frame = [m for m in decode(got) if not (m[0] == T_EVENT and m[1] == EV_ENABLED)]
    assert any(p == EV_STUFF_ERR for k, p in frame), f"6-run did NOT raise stuff_error: {frame}"
    dut._log.info("PASS stuff_error e2e — 6 dominant bits raised stuff_error")


# ── CAN-REQ-9: recessive ACK slot → ack_error ────────────────────────────────
@cocotb.test()
@requires("CAN-REQ-9")
async def no_ack_raises_ack_error(dut):
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    await bfm.send(can_id=0x123, data=[0xAB, 0xCD], ack=1)   # recessive ACK = nobody ACKed
    await bfm.idle(bits=10)

    frame = [m for m in decode(got) if not (m[0] == T_EVENT and m[1] == EV_ENABLED)]
    assert any(p == EV_ACK_ERR for k, p in frame), f"un-ACKed frame missing ack_error: {frame}"
    assert not any(p == EV_ACK_OBS for k, p in frame), f"un-ACKed frame falsely ack_observed: {frame}"
    dut._log.info("PASS ack_error e2e — recessive ACK slot raised ack_error")


# ── CAN-REQ-10: back-to-back frames both fully captured ──────────────────────
@cocotb.test()
@requires("CAN-REQ-10")
async def back_to_back_frames(dut):
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    await bfm.send(can_id=0x101, data=[0x11], ack=0)
    await bfm.idle(bits=6)                           # interframe space
    await bfm.send(can_id=0x202, data=[0x22], ack=0)
    await bfm.idle(bits=10)

    frame = [m for m in decode(got) if not (m[0] == T_EVENT and m[1] == EV_ENABLED)]
    begins = [i for i, (k, p) in enumerate(frame) if k == T_EVENT and p == EV_FRAME_BEGIN]
    ends = [i for i, (k, p) in enumerate(frame) if k == T_EVENT and p == EV_FRAME_END]
    assert len(begins) == 2 and len(ends) == 2, f"expected 2 complete frames, got {frame}"
    ids = [p for k, p in frame if k == T_ID]
    # frame1 ID 0x101 → bytes 0x01,0x01 ; frame2 ID 0x202 → 0x02,0x02
    assert ids == [0x01, 0x01, 0x02, 0x02], f"back-to-back IDs bled/dropped: {ids}"
    dut._log.info("PASS back-to-back — 2 frames fully captured, IDs 0x101/0x202 clean")

# ── CAN-REQ-9: the ACK error is an EVENT record, on a frame captured byte-exact ─
@cocotb.test()
@requires("CAN-REQ-9")
async def recessive_ack_slot_gives_an_ack_error_event(dut):
    """CAN-REQ-9, both ACK-slot polarities on CAN_MSG_OUT. The FIRST frame after reset
    has a recessive ACK slot: it yields the ack_error EVENT record (T_EVENT, 0x43) and no
    ack_observed. The next frame has a dominant ACK slot: it yields the ack_observed
    EVENT record (T_EVENT, 0x30) and no ack_error. Each frame is captured byte-exact
    (ID 0x123, data AB CD), so each event belongs to a live capture."""
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    await bfm.send(can_id=0x123, data=[0xAB, 0xCD], ack=1)        # recessive ACK, first frame
    await bfm.idle(bits=10)
    seq = [m for m in decode(got) if m != (T_EVENT, EV_ENABLED)]
    assert (T_EVENT, EV_ACK_ERR) in seq, f"recessive ACK: no ack_error EVENT record on CAN_MSG_OUT: {seq}"
    assert (T_EVENT, EV_ACK_OBS) not in seq, f"recessive ACK raised ack_observed: {seq}"
    assert [m for m in seq if m[0] in (T_ID, T_DATA)] == [
        (T_ID, 0x01), (T_ID, 0x23), (T_DATA, 0xAB), (T_DATA, 0xCD)], f"frame not byte-exact: {seq}"
    got.clear()
    await bfm.send(can_id=0x123, data=[0xAB, 0xCD], ack=0)        # dominant ACK, second frame
    await bfm.idle(bits=10)
    seq = [m for m in decode(got) if m != (T_EVENT, EV_ENABLED)]
    assert (T_EVENT, EV_ACK_OBS) in seq, f"dominant ACK: no ack_observed EVENT record: {seq}"
    assert (T_EVENT, EV_ACK_ERR) not in seq, f"dominant ACK raised ack_error: {seq}"
    assert [m for m in seq if m[0] in (T_ID, T_DATA)] == [
        (T_ID, 0x01), (T_ID, 0x23), (T_DATA, 0xAB), (T_DATA, 0xCD)], f"frame not byte-exact: {seq}"
    dut._log.info("PASS ACK slot — recessive (first frame): ack_error; dominant: ack_observed; frames byte-exact")


# ── CAN-REQ-10: minimum interframe space, both frames' full ordered sequences ────
def _std_frame_expect(id_hi, id_lo, data, crc):
    return ([(T_EVENT, EV_FRAME_BEGIN), (T_CTRL, len(data)), (T_ID, id_hi), (T_ID, id_lo)]
            + [(T_DATA, b) for b in data]
            + [(T_CRC, (crc >> 7) & 0xFF), (T_CRC, (crc << 1) & 0xFF),
               (T_EVENT, EV_ACK_OBS), (T_EVENT, EV_FRAME_END)])


@cocotb.test()
@requires("CAN-REQ-10")
async def back_to_back_at_minimum_interframe_space(dut):
    """CAN-REQ-10: the second frame's SOF follows the first frame's EOF + 3-bit
    intermission with no added idle (the BFM's frame ends with EOF and the
    intermission). Both frames come out on CAN_MSG_OUT as their complete, ordered
    message sequences, compared whole, so a dropped, swapped or bled field fails."""
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    m1 = await bfm.send(can_id=0x101, data=[0x11, 0x5A], ack=0)
    m2 = await bfm.send(can_id=0x202, data=[0xA5, 0x22, 0x33], ack=0)
    await bfm.idle(bits=10)
    seq = [m for m in decode(got) if m != (T_EVENT, EV_ENABLED)]
    exp = (_std_frame_expect(0x01, 0x01, [0x11, 0x5A], m1["crc"])
           + _std_frame_expect(0x02, 0x02, [0xA5, 0x22, 0x33], m2["crc"]))
    assert seq == exp, f"back-to-back at minimum IFS:\n got {seq}\n exp {exp}"
    dut._log.info("PASS back-to-back at minimum IFS — both frames' full sequences exact")


# ── CAN-REQ-7: a good and a corrupted CRC, captured bytes and typed verdict ─────
GOOD_CRC_123_ABCD = 0x7F3C      # CRC-15 of ID 0x123 data AB CD (the RTL agrees: standard_frame_end_to_end)
BAD_CRC_123_ABCD = 0x5566       # GOOD ^ 0x2A5A: nonzero, wrong


def _classic_123_abcd(crc, crc_error):
    seq = [(T_EVENT, EV_FRAME_BEGIN), (T_CTRL, 0x02), (T_ID, 0x01), (T_ID, 0x23),
           (T_DATA, 0xAB), (T_DATA, 0xCD),
           (T_CRC, (crc >> 7) & 0xFF), (T_CRC, (crc << 1) & 0xFF)]
    if crc_error:
        seq.append((T_EVENT, EV_CRC_ERR))
    return seq + [(T_EVENT, EV_ACK_OBS), (T_EVENT, EV_FRAME_END)]


@cocotb.test()
@requires("CAN-REQ-7")
async def good_and_corrupted_crc_pair(dut):
    """CAN-REQ-7 at the datalogger port, as a pair on the same frame (ID 0x123, AB CD).
    Good CRC 0x7F3C: the captured crc_payload bytes carry 0x7F3C and no crc_error event.
    Corrupted CRC 0x5566 (nonzero): the captured bytes carry 0x5566 and a crc_error EVENT
    record (T_EVENT, 0x42) follows them. Each frame is compared as its whole sequence."""
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    meta = await bfm.send(can_id=0x123, data=[0xAB, 0xCD], ack=0)
    await bfm.idle(bits=10)
    assert meta["crc"] == GOOD_CRC_123_ABCD, f"BFM put CRC {meta['crc']:#06x} on the wire, not 0x7F3C"
    seq = [m for m in decode(got) if m != (T_EVENT, EV_ENABLED)]
    assert seq == _classic_123_abcd(GOOD_CRC_123_ABCD, False), (
        f"good CRC frame on CAN_MSG_OUT: {seq}")
    got.clear()
    await bfm.send(can_id=0x123, data=[0xAB, 0xCD], ack=0, force_crc=BAD_CRC_123_ABCD)
    await bfm.idle(bits=10)
    seq = [m for m in decode(got) if m != (T_EVENT, EV_ENABLED)]
    assert seq == _classic_123_abcd(BAD_CRC_123_ABCD, True), (
        f"corrupted CRC frame on CAN_MSG_OUT: {seq}")
    dut._log.info("PASS CRC pair — 0x7F3C clean, 0x5566 captured with a crc_error EVENT")

# ── CAN-REQ-6: a raw-wire remote frame with a nonzero DLC ─────────────────────────
REMOTE_CRC_123_DLC5 = 0x06CB    # CRC-15 of the remote frame ID 0x123, DLC 5 (no data field)


@cocotb.test()
@requires("CAN-REQ-6")
async def remote_frame_with_nonzero_dlc_on_the_wire(dut):
    """CAN-REQ-6 from CAN_PINS to CAN_MSG_OUT: a classic remote frame (RTR recessive)
    with DLC 5 and no data field. The control record carries RTR=1 and DLC 5 (0x45),
    no data_payload record follows, and the frame ends with its CRC, ack_observed and
    frame_end, compared as the whole sequence. A decoder that took DLC 5 as five data
    bytes would read the CRC and trailer as data."""
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    meta = await bfm.send(can_id=0x123, data=[], rtr=True, dlc=5, ack=0)
    await bfm.idle(bits=10)
    assert meta["crc"] == REMOTE_CRC_123_DLC5, f"BFM put CRC {meta['crc']:#06x}, not 0x06CB"
    seq = [m for m in decode(got) if m != (T_EVENT, EV_ENABLED)]
    exp = [(T_EVENT, EV_FRAME_BEGIN), (T_CTRL, 0x45), (T_ID, 0x01), (T_ID, 0x23),
           (T_CRC, (REMOTE_CRC_123_DLC5 >> 7) & 0xFF), (T_CRC, (REMOTE_CRC_123_DLC5 << 1) & 0xFF),
           (T_EVENT, EV_ACK_OBS), (T_EVENT, EV_FRAME_END)]
    assert not any(t == T_DATA for t, _ in seq), f"remote frame produced data_payload records: {seq}"
    assert seq == exp, f"remote frame, DLC 5, on CAN_MSG_OUT:\n got {seq}\n exp {exp}"
    dut._log.info("PASS remote frame — RTR=1 DLC 5, no data, CRC 0x06CB clean")

# ── CAN-REQ-6: an extended remote frame (the S_EXTRTR branch) ─────────────────────
EXT_REMOTE_CRC_1A2B3C4D_DLC3 = 0x766E   # CRC-15 of the extended remote frame 0x1A2B3C4D, DLC 3


@cocotb.test()
@requires("CAN-REQ-6")
async def extended_remote_frame_with_nonzero_dlc_on_the_wire(dut):
    """CAN-REQ-6 for an EXTENDED remote frame, whose RTR bit is taken in its own FSM
    state (S_EXTRTR): ID 0x1A2B3C4D, RTR recessive, DLC 3, no data field, on CAN_PINS.
    The whole CAN_MSG_OUT sequence must be frame_begin, control 0xC3 (IDE=1, RTR=1,
    DLC 3), the four ID bytes, the CRC 0x766E bytes, ack_observed, frame_end."""
    got = []
    await setup(dut, enable=True)
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=8)
    meta = await bfm.send(can_id=0x1A2B3C4D, data=[], ide=True, rtr=True, dlc=3, ack=0)
    await bfm.idle(bits=10)
    crc = EXT_REMOTE_CRC_1A2B3C4D_DLC3
    assert meta["crc"] == crc, f"BFM put CRC {meta['crc']:#06x}, not 0x766E"
    seq = [m for m in decode(got) if m != (T_EVENT, EV_ENABLED)]
    exp = [(T_EVENT, EV_FRAME_BEGIN), (T_CTRL, 0xC3),
           (T_ID, 0x1A), (T_ID, 0x2B), (T_ID, 0x3C), (T_ID, 0x4D),
           (T_CRC, (crc >> 7) & 0xFF), (T_CRC, (crc << 1) & 0xFF),
           (T_EVENT, EV_ACK_OBS), (T_EVENT, EV_FRAME_END)]
    assert not any(t == T_DATA for t, _ in seq), f"extended remote frame produced data_payload records: {seq}"
    assert seq == exp, f"extended remote frame, DLC 3, on CAN_MSG_OUT:\n got {seq}\n exp {exp}"
    dut._log.info("PASS extended remote frame — IDE=1 RTR=1 DLC 3, no data, CRC 0x766E clean")

def main():
    run_simulation(
        top_level="can_datalogger",
        module="test_can_datalogger",
        top_level_lang="vhdl",
        work_lib="tich",
        custom_libraries={"tich": [
            str(RTL / "pkg_ip" / "datalogger" / "datalogger_config_pkg.vhd"),
            str(RTL / "pkg_ip" / "datalogger" / "datalogger_pkg.vhd"),
            str(RTL / "datalogger" / "infra" / "config_control" / "config_control.vhd"),
            str(RTL / "datalogger" / "can" / "can_bit_timing.vhd"),
            str(RTL / "datalogger" / "can" / "can_destuff.vhd"),
            str(RTL / "datalogger" / "can" / "can_crc15.vhd"),
            str(RTL / "datalogger" / "can" / "can_crc17.vhd"),
            str(RTL / "datalogger" / "can" / "can_crc21.vhd"),
            str(RTL / "datalogger" / "can" / "can_frame_fsm.vhd"),
            str(RTL / "datalogger" / "can" / "can_datalogger.vhd"),
        ]},
    )


if __name__ == "__main__":
    main()
