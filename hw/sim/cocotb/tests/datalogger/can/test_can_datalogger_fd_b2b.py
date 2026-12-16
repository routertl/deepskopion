# rr unknown-llm (AI-generated)
"""can_datalogger CAN-FD BACK-TO-BACK adversarial test (CAN-REQ-25 / DS-T2.49).

The FD analog of CAN-REQ-10 ("no field bleeds across the frame_end/frame_begin
boundary"), applied to the FD CRC verdict. A CAN-FD frame's FD CRC coverage (the
FdCrcCovered window over SOF..stuff-count) MUST be independent of any preceding
frame at the minimum interframe space. This drives the SAME FD frame standalone and
immediately after a (different) predecessor and asserts the datalogger's INTERNAL
Crc17Computed for the frame is bit-identical in both cases.

Why the internal signal and not crc_error: the BFM puts an ARBITRARY CRC on the
wire (the FD CRC coverage boundary is unanchored, CAN-REQ-19), so crc_error is
always present — the boolean is blind to a coverage *bleed*. The COMPUTED CRC is
the discriminator: identical frame ⇒ identical computed CRC, UNLESS a covered bit
bled across the boundary (SOF first-covered bit dropped, a boundary bit counted on
the wrong side of the R.State register flip, or stale engine state carried in).

bug-finding-is-success: this is EXPECTED to FAIL until DS-T2.49 is fixed — on
silicon the datalogger emits a spurious crc_error storm (~1 per frame) on back-to-back
FD frames while the bus is verifiably clean (CTU controllers TEC/REC=0). RTL-
localized to FD_CRC_EN = BIT_VALID and FdCrcCovered(R.State) (can_frame_fsm:298),
asymmetric vs the de-stuffed-gated classic CRC_EN (:294). A GREEN run is the yellow
flag (either fixed, or the BFM's clean bit-timing doesn't reproduce a silicon-only
timing margin — in which case escalate to a rated/edge-driven or on-silicon check).
ROUTERTL-002: the invariant is frame-independence, not a re-derived value.
"""
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles

import routertl_core as _rrc
sys.path.insert(0, str(Path(_rrc.__file__).resolve().parents[1] / "sim" / "cocotb"))
from engine.simulation import run_simulation   # noqa: E402

DS_ROOT = Path(__file__).resolve().parents[6]
RTL = DS_ROOT / "hw" / "rtl"
sys.path.insert(0, str(DS_ROOT / "hw" / "sim" / "cocotb"))
from can_bfm import CanBusBFM   # noqa: E402
from sdk.cocotb_helpers import requires  # noqa: E402

DEV_ID = 20
NUM_TQ = 16
PRESCALER = 4
BIT_TIME = NUM_TQ * PRESCALER

T_ID, T_DATA, T_CTRL, T_EVENT, T_CRC, T_FDCTRL, T_FDAUX = 1, 2, 3, 4, 5, 6, 7
EV_FRAME_BEGIN, EV_FRAME_END = 0x10, 0x20
EV_CRC_ERR = 0x42


def mtype(m):   return (m >> 24) & 0x7
def payload(m): return m & 0xFF
def devid(m):   return (m >> 27) & 0x1F


def make_config(enable, prescaler, dev_id=DEV_ID):
    return (dev_id << 11) | ((prescaler & 0x3FF) << 1) | (enable & 1)


async def setup(dut):
    cocotb.start_soon(Clock(dut.CLK, 10, unit="ns").start())
    dut.RST.value = 1
    dut.CAN_PINS.value = 1
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0
    dut.CAN_MSG_RDY.value = 1
    await ClockCycles(dut.CLK, 6)
    dut.RST.value = 0
    await ClockCycles(dut.CLK, 2)
    dut.CONFIG.value = make_config(1, PRESCALER)
    await ClockCycles(dut.CLK, 4)


@cocotb.test()
@requires("CAN-REQ-25")
async def fd_b2b_crc_coverage_invariant(dut):
    """CAN-REQ-25 / DS-T2.49 — the same FD frame's computed FD CRC must be identical
    standalone and back-to-back. Bleed ⇒ they differ (the spurious-crc_error root)."""
    await setup(dut)

    # Collector: record every (type, payload); at each FDAUX (emitted right after the
    # FD CRC coverage window closes at end-of-stuff-count) latch the computed FD CRC.
    got = []           # all (type, payload) in order
    fd_computed = []   # Crc17Computed per frame, in emission order
    async def collect():
        while True:
            await RisingEdge(dut.CLK)
            if int(dut.CAN_MSG_VLD.value) == 1 and int(dut.CAN_MSG_RDY.value) == 1:
                m = int(dut.CAN_MSG_OUT.value)
                assert devid(m) == DEV_ID, f"misrouted dev={devid(m)} m={m:#010x}"
                got.append((mtype(m), payload(m)))
                if mtype(m) == T_FDAUX:
                    fd_computed.append(int(dut.Crc17Computed.value))
    cocotb.start_soon(collect())

    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)

    # F = frame under test (CRC-17, ≤16 B). P = a DIFFERENT predecessor whose CRC-
    # engine state is maximally unlike F's, so a bleed clearly corrupts F's CRC.
    F = dict(can_id=0x2AA, data=[0x55, 0xAA, 0x55, 0xAA], ide=False, brs=0, esi=0, stuff_count=0)
    P = dict(can_id=0x7FF, data=[0xFF] * 8,              ide=False, brs=0, esi=0, stuff_count=0)

    # (1) F standalone — preceded by a long idle.
    await bfm.idle(bits=12)
    await bfm.send_fd(**F)
    await ClockCycles(dut.CLK, 24 * BIT_TIME)
    # (2) P immediately followed by F — minimum-IFS back-to-back (P's wire trailer
    #     already carries EOF(7)+IFS(3); the next send_fd begins F's SOF).
    await bfm.send_fd(**P)
    await bfm.send_fd(**F)
    await ClockCycles(dut.CLK, 24 * BIT_TIME)

    # fd_computed == [F_solo, P, F_b2b]
    assert len(fd_computed) >= 3, (
        f"expected 3 FDAUX captures (F-solo, P, F-b2b); got {len(fd_computed)}: "
        f"{[hex(c) for c in fd_computed]} — frames did not all complete")
    c_solo, c_b2b = fd_computed[0], fd_computed[2]
    dut._log.info(f"F computed FD CRC-17: standalone=0x{c_solo:05x}  back-to-back=0x{c_b2b:05x}")
    assert c_solo == c_b2b, (
        f"CAN-REQ-25 / DS-T2.49 — FD CRC coverage BLED across the back-to-back "
        f"boundary: identical frame F computed a DIFFERENT FD CRC depending on its "
        f"predecessor (standalone=0x{c_solo:05x}, back-to-back=0x{c_b2b:05x}). The "
        f"FdCrcCovered window covered a different bit set for F → spurious crc_error "
        f"on silicon. Fix the FD_CRC_EN boundary (can_frame_fsm:298); do NOT loosen "
        f"this assertion.")
    # Captured-side + field check: F's full decoded window must also be identical
    # standalone vs back-to-back (catches a CAPTURED-CRC or field bleed, complementary
    # to the computed-CRC invariant above). Split got into frame_begin..frame_end
    # windows; the F windows are the 1st and 3rd (F-solo, P, F-b2b).
    frames, cur = [], None
    for t, p in got:
        if t == T_EVENT and p == EV_FRAME_BEGIN:
            cur = [(t, p)]
        elif cur is not None:
            cur.append((t, p))
            if t == T_EVENT and p == EV_FRAME_END:
                frames.append(cur); cur = None
    assert len(frames) >= 3, f"expected 3 frame windows, got {len(frames)}"
    f_solo, f_b2b = frames[0], frames[2]
    assert f_solo == f_b2b, (
        "CAN-REQ-25 / DS-T2.49 — frame F decoded DIFFERENTLY back-to-back vs "
        f"standalone (captured CRC / field bleed across the boundary):\n"
        f"  standalone : {[(t, hex(p)) for t, p in f_solo]}\n"
        f"  back-to-back: {[(t, hex(p)) for t, p in f_b2b]}")
    dut._log.info("PASS fd_b2b_crc_coverage_invariant — FD CRC coverage AND full "
                  "decode are frame-independent in functional sim (computed + "
                  "captured + fields). DS-T2.49 does NOT reproduce here ⇒ silicon-only.")


@cocotb.test()
@requires("CAN-REQ-25")
async def fd_b2b_crc21_coverage_invariant(dut):
    """CAN-REQ-25, CRC-21 half: the same FD frame with more than 16 data bytes (CRC-21)
    must compute the same Crc21Computed standalone and right after another frame, and
    decode to the same message sequence. The CRC-17 tests above never read
    Crc21Computed, so a CRC-21-only bleed was invisible to them."""
    await setup(dut)
    got = []
    fd21 = []   # Crc21Computed latched at each FDAUX
    async def collect():
        while True:
            await RisingEdge(dut.CLK)
            if int(dut.CAN_MSG_VLD.value) == 1 and int(dut.CAN_MSG_RDY.value) == 1:
                m = int(dut.CAN_MSG_OUT.value)
                assert devid(m) == DEV_ID, f"misrouted dev={devid(m)} m={m:#010x}"
                got.append((mtype(m), payload(m)))
                if mtype(m) == T_FDAUX:
                    fd21.append(int(dut.Crc21Computed.value))
    cocotb.start_soon(collect())
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    # F: 20 data bytes (DLC 11), CRC-21. P: a different 24-byte frame (DLC 12), CRC-21.
    F = dict(can_id=0x2AA, data=[0x55, 0xAA] * 10, ide=False, brs=0, esi=0, stuff_count=0)
    P = dict(can_id=0x7FF, data=[0xFF] * 24,        ide=False, brs=0, esi=0, stuff_count=0)
    await bfm.idle(bits=12)
    await bfm.send_fd(**F)
    await ClockCycles(dut.CLK, 40 * BIT_TIME)
    await bfm.send_fd(**P)
    await bfm.send_fd(**F)
    await ClockCycles(dut.CLK, 40 * BIT_TIME)
    assert len(fd21) >= 3, f"expected 3 FDAUX captures (F, P, F); got {[hex(c) for c in fd21]}"
    assert fd21[0] != fd21[1], (
        f"positive control: F and P computed the same CRC-21 (0x{fd21[0]:06x}); the "
        f"engine output is not following the frames")
    assert fd21[0] == fd21[2], (
        f"CAN-REQ-25 (CRC-21): frame F computed Crc21Computed 0x{fd21[0]:06x} standalone and "
        f"0x{fd21[2]:06x} after P: the CRC-21 coverage bled across the frame boundary")
    frames, cur = [], None
    for t, p in got:
        if t == T_EVENT and p == EV_FRAME_BEGIN:
            cur = [(t, p)]
        elif cur is not None:
            cur.append((t, p))
            if t == T_EVENT and p == EV_FRAME_END:
                frames.append(cur); cur = None
    assert len(frames) >= 3, f"expected 3 frame windows, got {len(frames)}"
    assert frames[0] == frames[2], (
        "CAN-REQ-25 (CRC-21): frame F decoded differently after P:\n"
        f"  standalone  : {[(t, hex(p)) for t, p in frames[0]]}\n"
        f"  back-to-back: {[(t, hex(p)) for t, p in frames[2]]}")
    dut._log.info(f"PASS fd_b2b_crc21_coverage_invariant — Crc21Computed 0x{fd21[0]:06x} both ways")


#: Silicon goldens (test_can_fd_crc_golden.GOLDENS rows 3 and 4): each FD frame's CRC as
#: read off a real CTU CAN FD bus by the edge datalogger, three ground-truth methods agreeing.
GOLDEN_FD_CRC = [
    # (frame, crc_width, wire CRC)
    (dict(can_id=0x7AB, data=list(range(1, 17)), ide=False, brs=0, esi=0, stuff_count=4), 17, 0x07288),
    (dict(can_id=0x123, data=list(range(20)), ide=False, brs=0, esi=0, stuff_count=7), 21, 0x0BBD35),
    # a distinct clean CRC-21 frame: 0x456, 20 x 0xAA, BRS=1, ESI=1. Its dynamic region has no
    # stuff bit, so its stuff count is 0, and the repository oracle (_fd_crc_oracle over
    # _fd_crc_region, test_can_fd_crc_golden.py) gives CRC-21 0x171CDA for it. Driven
    # dual-rate, as test_can_fd_crc_golden drives its BRS=1 rows.
    (dict(can_id=0x456, data=[0xAA] * 20, ide=False, brs=1, esi=1, stuff_count=0), 21, 0x171CDA),
]


@cocotb.test()
@requires("CAN-REQ-25")
async def fd_crc_golden_standalone_and_back_to_back(dut):
    """CAN-REQ-25 against known-good CRCs. Goldens: F17 (0x7AB, 16 bytes, CRC-17 0x07288)
    and F21 (0x123, 20 bytes, CRC-21 0x0BBD35) read off a real CTU bus, and F21B (0x456,
    20 x 0xAA, BRS=1, stuff count 0, CRC-21 0x171CDA, repository oracle). Each group starts
    from a reset: F21; F17; F21B+F21; F17+F21; F21+F17; F21+F21; PBAD+F17 and PBAD+F21, where PBAD is
    a 24-byte frame with a wrong CRC-21 whose window must hold a crc_error. Frames in a
    group follow each other at the minimum interframe space. Every golden window reaches
    frame_end with its own ID bytes and its golden as the captured CRC bytes, computes
    exactly its golden and holds no crc_error; the whole stream, final drain included,
    holds exactly the two crc_errors of the PBAD frames."""
    await setup(dut)
    windows, cur, stream = [], None, []

    async def collect():
        nonlocal cur
        while True:
            await RisingEdge(dut.CLK)
            if int(dut.CAN_MSG_VLD.value) == 1 and int(dut.CAN_MSG_RDY.value) == 1:
                m = int(dut.CAN_MSG_OUT.value)
                assert devid(m) == DEV_ID, f"misrouted dev={devid(m)} m={m:#010x}"
                t, p = mtype(m), payload(m)
                stream.append((t, p))
                if t == T_EVENT and p == EV_FRAME_BEGIN:
                    cur = dict(msgs=[], c17=None, c21=None, ended=False)
                    windows.append(cur)
                if cur is not None and not cur["ended"]:
                    cur["msgs"].append((t, p))
                    if t == T_FDAUX:
                        cur["c17"] = int(dut.Crc17Computed.value)
                        cur["c21"] = int(dut.Crc21Computed.value)
                    if t == T_EVENT and p == EV_FRAME_END:
                        cur["ended"] = True
    cocotb.start_soon(collect())
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)

    async def send(g):
        frame, width, crc = GOLDEN_FD_CRC[g]
        if frame["brs"]:
            await bfm.send_fd_dualrate(data_bit_time=50, iso_brs=True, tx_sample_point=(0.75, 0.75),
                                       iso_delim=True, can_id=frame["can_id"], data=frame["data"],
                                       ide=frame["ide"], esi=frame["esi"],
                                       stuff_count=frame["stuff_count"], force_crc=crc)
        else:
            await bfm.send_fd(force_crc=crc, **frame)

    F17, F21, F21B, PBAD = 0, 1, 2, 3
    # PBAD: a different 24-byte frame carrying the BFM's placeholder CRC-21, so its window
    # must hold a crc_error; the golden after it at minimum IFS must still be exact and clean.
    PBAD_FRAME = dict(can_id=0x7FF, data=[0xFF] * 24, ide=False, brs=0, esi=0, stuff_count=0)

    async def rearm():
        """Reset and re-enable between groups: each group starts from the engines' reset
        state, so the first frame of a group is a standalone control and only a later
        frame of the group follows a predecessor at the minimum interframe space."""
        dut.RST.value = 1
        await ClockCycles(dut.CLK, 4)
        dut.RST.value = 0
        dut.CONFIG.value = 0
        await ClockCycles(dut.CLK, 2)
        dut.CONFIG.value = make_config(1, PRESCALER)
        await ClockCycles(dut.CLK, 4)

    groups = [[F21], [F17], [F21B, F21], [F17, F21], [F21, F17], [F21, F21], [PBAD, F17], [PBAD, F21]]
    order = []
    for grp in groups:
        await rearm()
        await bfm.idle(bits=12)
        for g in grp:                                   # back-to-back: no idle in between
            if g == PBAD:
                await bfm.send_fd(**PBAD_FRAME)
            else:
                await send(g)
            order.append(g)
        await ClockCycles(dut.CLK, 40 * BIT_TIME)
    await ClockCycles(dut.CLK, 20 * BIT_TIME)                         # final drain
    assert len(windows) == len(order), (
        f"expected exactly {len(order)} frame windows, got {len(windows)}")
    for k, (g, win) in enumerate(zip(order, windows)):
        assert win["ended"], f"window {k}: no frame_end: {win['msgs']}"
        if g == PBAD:
            assert (T_EVENT, EV_CRC_ERR) in win["msgs"], (
                f"window {k}: the bad-CRC predecessor 0x7ff raised no crc_error: {win['msgs']}")
            continue
        frame, width, crc = GOLDEN_FD_CRC[g]
        cid = frame["can_id"]
        tag = f"window {k}: golden CRC-{width} frame {cid:#x}"
        ids = [p for t, p in win["msgs"] if t == T_ID]
        assert ids == [(cid >> 8) & 0x7, cid & 0xFF], f"{tag}: ID bytes {ids}"
        crc_bytes = [p for t, p in win["msgs"] if t == T_CRC]
        top = 0x1 if width == 17 else 0x1F
        assert crc_bytes == [(crc >> 16) & top, (crc >> 8) & 0xFF, crc & 0xFF], (
            f"{tag}: captured CRC bytes {[hex(b) for b in crc_bytes]}")
        got = win["c17"] if width == 17 else win["c21"]
        assert got == crc, (
            f"CAN-REQ-25: {tag} computed {'None' if got is None else hex(got)}, golden {crc:#x}")
        assert (T_EVENT, EV_CRC_ERR) not in win["msgs"], f"CAN-REQ-25: {tag} raised crc_error"
    n_err = stream.count((T_EVENT, EV_CRC_ERR))
    assert n_err == 2, (
        f"CAN-REQ-25: {n_err} crc_error event records in the whole stream, final drain included; "
        f"exactly 2 expected (the two bad-CRC predecessors)")
    dut._log.info("PASS fd_crc_golden_standalone_and_back_to_back — golden frames alone and at "
                  "minimum IFS after clean and bad predecessors, each exact; two crc_errors (PBAD)")


CLASSIC_321 = dict(can_id=0x321, data=[0x11, 0x22, 0x33])
CLASSIC_321_CRC15 = 0x1C29      # CRC-15 of the classic frame 0x321, 11 22 33


@cocotb.test()
@requires("CAN-REQ-25")
async def fd_crc_golden_on_a_continuously_enabled_receiver(dut):
    """CAN-REQ-25 on one receiver that is never reset after setup. In order, groups
    separated by idle, frames inside a group at the minimum interframe space:
    classic C (0x321) then F21; F17 alone; a 200-bit idle then F21 alone (the exact
    CRC-21 after earlier traffic and a long idle); F21 then F21B (a BRS=1 golden as the
    minimum-IFS successor); F17 then F21B. Every FD window reaches frame_end with its own
    ID bytes and its golden as the captured CRC bytes and computes exactly its golden;
    the classic window carries its own CRC-15; the whole stream, final drain included,
    holds no crc_error."""
    await setup(dut)
    windows, cur, stream = [], None, []

    async def collect():
        nonlocal cur
        while True:
            await RisingEdge(dut.CLK)
            if int(dut.CAN_MSG_VLD.value) == 1 and int(dut.CAN_MSG_RDY.value) == 1:
                m = int(dut.CAN_MSG_OUT.value)
                assert devid(m) == DEV_ID, f"misrouted dev={devid(m)} m={m:#010x}"
                t, p = mtype(m), payload(m)
                stream.append((t, p))
                if t == T_EVENT and p == EV_FRAME_BEGIN:
                    cur = dict(msgs=[], c17=None, c21=None, ended=False)
                    windows.append(cur)
                if cur is not None and not cur["ended"]:
                    cur["msgs"].append((t, p))
                    if t == T_FDAUX:
                        cur["c17"] = int(dut.Crc17Computed.value)
                        cur["c21"] = int(dut.Crc21Computed.value)
                    if t == T_EVENT and p == EV_FRAME_END:
                        cur["ended"] = True
    cocotb.start_soon(collect())
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)

    async def send(g):
        if g == "C":
            meta = await bfm.send(ack=0, **CLASSIC_321)
            assert meta["crc"] == CLASSIC_321_CRC15, f"BFM classic CRC {meta['crc']:#06x}"
            return
        frame, width, crc = GOLDEN_FD_CRC[g]
        if frame["brs"]:
            await bfm.send_fd_dualrate(data_bit_time=50, iso_brs=True, tx_sample_point=(0.75, 0.75),
                                       iso_delim=True, can_id=frame["can_id"], data=frame["data"],
                                       ide=frame["ide"], esi=frame["esi"],
                                       stuff_count=frame["stuff_count"], force_crc=crc)
        else:
            await bfm.send_fd(force_crc=crc, **frame)

    F17, F21, F21B = 0, 1, 2
    groups = [(12, ["C", F21]), (12, [F17]), (200, [F21]), (12, [F21, F21B]), (12, [F17, F21B])]
    order = []
    for idle_bits, grp in groups:
        await bfm.idle(bits=idle_bits)
        for g in grp:                                   # back-to-back: no idle in between
            await send(g)
            order.append(g)
        await ClockCycles(dut.CLK, 40 * BIT_TIME)
    await ClockCycles(dut.CLK, 20 * BIT_TIME)                         # final drain
    assert len(windows) == len(order), f"expected exactly {len(order)} frame windows, got {len(windows)}"
    for k, (g, win) in enumerate(zip(order, windows)):
        assert win["ended"], f"window {k}: no frame_end: {win['msgs']}"
        if g == "C":
            crc_bytes = [p for t, p in win["msgs"] if t == T_CRC]
            assert crc_bytes == [(CLASSIC_321_CRC15 >> 7) & 0xFF, (CLASSIC_321_CRC15 << 1) & 0xFF], (
                f"window {k}: classic 0x321 captured CRC bytes {[hex(b) for b in crc_bytes]}")
            continue
        frame, width, crc = GOLDEN_FD_CRC[g]
        cid = frame["can_id"]
        tag = f"window {k}: golden CRC-{width} frame {cid:#x}"
        ids = [p for t, p in win["msgs"] if t == T_ID]
        assert ids == [(cid >> 8) & 0x7, cid & 0xFF], f"{tag}: ID bytes {ids}"
        crc_bytes = [p for t, p in win["msgs"] if t == T_CRC]
        top = 0x1 if width == 17 else 0x1F
        assert crc_bytes == [(crc >> 16) & top, (crc >> 8) & 0xFF, crc & 0xFF], (
            f"{tag}: captured CRC bytes {[hex(b) for b in crc_bytes]}")
        got = win["c17"] if width == 17 else win["c21"]
        assert got == crc, f"CAN-REQ-25: {tag} computed {'None' if got is None else hex(got)}, golden {crc:#x}"
    n_err = stream.count((T_EVENT, EV_CRC_ERR))
    assert n_err == 0, f"CAN-REQ-25: {n_err} crc_error event records in the stream of clean frames"
    dut._log.info("PASS fd_crc_golden_on_a_continuously_enabled_receiver — 8 clean frames, no reset, "
                  "each golden exact, no crc_error")

def main():
    run_simulation(
        top_level="can_datalogger",
        module="test_can_datalogger_fd_b2b",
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
