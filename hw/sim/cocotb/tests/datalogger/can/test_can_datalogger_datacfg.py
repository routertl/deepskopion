# rr unknown-llm (AI-generated)
"""can_datalogger CAN-FD runtime data-prescaler test (DS-P3.108b, CAN-REQ-24) + BRS=1
dual-rate.

Contract-first: CAN-REQ-24 (requirements.yml) defines the BANKED data config — one
device_id, payload bit [10] a type bit (0=primary {bit_prescaler,enable}, 1=data
{data_cyc}). This test validates the data-phase bit rate is SW-settable that way
(no pseudo-id) — and, as a bonus, exercises the full BRS=1 DUAL-RATE chain in sim
(arbitration nominal, data phase fast, the FSM-driven RATE_SEL switch + forced
resync), which the BRS=0 full-chain test could not.

Two frames through the REAL can_datalogger:
  1. NO data-cfg write → the power-on default (DataCyc=50) → drive the data phase
     at 50 clk/bit → must decode byte-exact.
  2. banked data write (id 20, type 1, DataCyc=30) → drive the data phase at 30
     clk/bit → must decode byte-exact. If the bank did nothing (DataCyc stuck at 50), the
     30-clk data bits sample at the wrong rate and the payload garbles — so a
     byte-exact decode PROVES the SW value reached the sampler.

Hard-coded expected (ROUTERTL-002). The arbitrary wire CRC ⇒ an EXPECTED crc_error
(FD CRC coverage stays deferred to the DS-P3.109 golden frame).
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
CAN_CFG_TYPE_DATA = 1 << 10       # config-word type bit: 1 = data-phase prescaler bank (DS-P3.108b)
NUM_TQ = 16
PRESCALER = 4
BIT_TIME = NUM_TQ * PRESCALER     # nominal = 64 clk/bit
DEFAULT_DATA_CYC = 50             # can_datalogger G_DATA_CYC_PER_BIT default

T_ID, T_DATA, T_CTRL, T_EVENT, T_CRC, T_FDCTRL, T_FDAUX = 1, 2, 3, 4, 5, 6, 7
EV_FRAME_BEGIN, EV_FRAME_END, EV_ACK_OBS, EV_CRC_ERR = 0x10, 0x20, 0x30, 0x42


def mtype(m):   return (m >> 24) & 0x7
def payload(m): return m & 0xFF


def cfg(datalogger_id, payload_bits):
    return ((datalogger_id & 0x1F) << 11) | (payload_bits & 0x7FF)


def start_collector(dut, got):
    async def collect():
        while True:
            await RisingEdge(dut.CLK)
            if int(dut.CAN_MSG_VLD.value) == 1 and int(dut.CAN_MSG_RDY.value) == 1:
                got.append(int(dut.CAN_MSG_OUT.value))
    cocotb.start_soon(collect())


async def reset(dut):
    cocotb.start_soon(Clock(dut.CLK, 10, unit="ns").start())
    dut.RST.value = 1
    dut.CAN_PINS.value = 1
    dut.CONFIG.value = 0
    dut.TIMESTAMP.value = 0
    dut.CAN_MSG_RDY.value = 1
    await ClockCycles(dut.CLK, 6)
    dut.RST.value = 0
    await ClockCycles(dut.CLK, 2)


async def write_cfg(dut, value):
    """One CONFIG write (config_control latches on the change edge)."""
    dut.CONFIG.value = value
    await ClockCycles(dut.CLK, 4)


def frame_window(got):
    seq = [(mtype(m), payload(m)) for m in got]
    b = next((i for i, (t, p) in enumerate(seq) if t == T_EVENT and p == EV_FRAME_BEGIN), None)
    e = next((i for i, (t, p) in enumerate(seq) if t == T_EVENT and p == EV_FRAME_END), None)
    assert b is not None and e is not None and e > b, f"no frame window in {seq}"
    return seq[b:e + 1]


def expect_fd_std(base_id, esi, dlc, data, gray, crc, crc_w):
    exp = [(T_EVENT, EV_FRAME_BEGIN),
           (T_FDCTRL, (0 << 7) | (1 << 6) | (esi << 5) | (dlc & 0xF)),   # BRS=1
           (T_ID, (base_id >> 8) & 0x7), (T_ID, base_id & 0xFF)]
    exp += [(T_DATA, b) for b in data]
    exp.append((T_FDAUX, (1 << 7) | (gray & 0x7)))
    if crc_w == 21:
        exp += [(T_CRC, (crc >> 16) & 0x1F), (T_CRC, (crc >> 8) & 0xFF), (T_CRC, crc & 0xFF)]
    else:
        exp += [(T_CRC, (crc >> 16) & 0x1), (T_CRC, (crc >> 8) & 0xFF), (T_CRC, crc & 0xFF)]
    exp += [(T_EVENT, EV_CRC_ERR), (T_EVENT, EV_ACK_OBS), (T_EVENT, EV_FRAME_END)]
    return exp


OTHER_DEV_ID = DEV_ID + 1           # another device on the shared CONFIG bus


def expect_fd_clean(base_id, brs, dlc, data, sc, crc):
    """CAN_MSG_OUT sequence of a clean CRC-17 FD base frame (ESI 0) carrying stuff count sc:
    fd_control with BRS, the ID, data, fd_aux (parity OK, gray(sc)), the CRC, ack, frame end;
    no crc_error."""
    g = (sc & 7) ^ ((sc & 7) >> 1)
    exp = [(T_EVENT, EV_FRAME_BEGIN),
           (T_FDCTRL, (brs << 6) | (dlc & 0xF)),
           (T_ID, (base_id >> 8) & 0x7), (T_ID, base_id & 0xFF)]
    exp += [(T_DATA, b) for b in data]
    exp.append((T_FDAUX, (1 << 7) | g))
    exp += [(T_CRC, (crc >> 16) & 0x1), (T_CRC, (crc >> 8) & 0xFF), (T_CRC, crc & 0xFF)]
    return exp + [(T_EVENT, EV_ACK_OBS), (T_EVENT, EV_FRAME_END)]


def _diff(got, exp):
    return (f"\n  got     : {[(t, hex(p)) for t, p in got]}"
            f"\n  expected: {[(t, hex(p)) for t, p in exp]}")


async def _run_one(dut, data_cyc, data_bytes, can_id=0x123):
    got = []
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=4)
    meta = await bfm.send_fd_dualrate(data_bit_time=data_cyc, can_id=can_id,
                                      data=data_bytes, ide=False, esi=0, stuff_count=0)
    await ClockCycles(dut.CLK, 30 * BIT_TIME)
    win = frame_window(got)
    exp = expect_fd_std(can_id, 0, len(data_bytes), data_bytes, gray=0,
                        crc=meta["crc"], crc_w=meta["crc_w"])
    return win, exp


@cocotb.test()
@requires("CAN-REQ-13", "CAN-REQ-24")
async def fd_default_data_rate(dut):
    """BRS=1 dual-rate at the power-on default DataCyc=50 — no data-cfg write."""
    await reset(dut)
    await write_cfg(dut, cfg(DEV_ID, (PRESCALER << 1) | 1))     # enable + nominal prescaler
    win, exp = await _run_one(dut, DEFAULT_DATA_CYC, [0xAB, 0xCD])
    assert win == exp, "default-rate dual-rate decode mismatch:" + _diff(win, exp)
    dut._log.info("PASS fd_default_data_rate — BRS=1 dual-rate decodes at default DataCyc=50")


@cocotb.test()
@requires("CAN-REQ-13", "CAN-REQ-24")
async def fd_sw_set_data_rate(dut):
    """A banked data write (id 20, type 1) sets DataCyc=30; the data phase driven at
    30 clk/bit must decode byte-exact — proving the SW value reached the B2 sampler."""
    await reset(dut)
    await write_cfg(dut, cfg(DEV_ID, CAN_CFG_TYPE_DATA | 30))   # data bank (type 1): DataCyc=30
    await write_cfg(dut, cfg(DEV_ID, (PRESCALER << 1) | 1))     # primary bank (type 0): enable + prescaler
    win, exp = await _run_one(dut, 30, [0x5A, 0xA5, 0x3C])
    assert win == exp, "SW-set-rate dual-rate decode mismatch (DataCyc not applied?):" + _diff(win, exp)
    n_data = sum(1 for t, _ in win if t == T_DATA)
    assert n_data == 3, f"expected 3 data bytes at the SW rate, got {n_data}"
    dut._log.info("PASS fd_sw_set_data_rate — banked data write (type 1) DataCyc=30 applied; "
                  "30 clk/bit data phase decoded byte-exact (DS-P3.108b proven)")


@cocotb.test()
@requires("CAN-REQ-24")
async def data_cfg_does_not_disturb_enable(dut):
    """Coexistence: a type-1 (data) write must NOT reset the primary config (enable/
    bit_prescaler, type 0) — the two banked config_controls hold independently."""
    await reset(dut)
    await write_cfg(dut, cfg(DEV_ID, (PRESCALER << 1) | 1))    # enable first (primary bank, type 0)
    await write_cfg(dut, cfg(DEV_ID, CAN_CFG_TYPE_DATA | 30))  # then data bank (type 1) — must not disable
    got = []
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=PRESCALER)
    await bfm.idle(bits=4)
    await bfm.send(can_id=0x321, data=[0x11, 0x22])           # a CLASSIC frame
    await ClockCycles(dut.CLK, 20 * BIT_TIME)
    win = frame_window(got)
    assert (T_CTRL, 0x02) in win and (T_DATA, 0x11) in win and (T_DATA, 0x22) in win, (
        f"classic frame did not decode after a data-cfg write (config disturbed?): {win}")
    dut._log.info("PASS data_cfg_does_not_disturb_enable — type-1 write left the type-0 enable intact")


#: bank-1 sub-word selectors (requirements.yml CAN-REQ-24/26): [10]=1 data bank;
#: [9]=0 data_cyc[8:0]; [9]=1 [8]=0 nominal sample point; [9]=1 [8]=1 data sample point.
CAN_CFG_SP = 1 << 9
CAN_CFG_SP_DATA = 1 << 8


@cocotb.test()
@requires("CAN-REQ-24")
async def data_period_with_bit_8_set_reaches_the_sampler(dut):
    """CAN-REQ-24: data_cyc is 9 bits (max 511). A data write of 260 (0x104, bit 8 set)
    must reach DataCyc as 260, and a BRS=1 frame whose data phase runs at 260 clk/bit
    must decode byte-exact on the legacy BRS timing path. Then clean frames (correct stuff
    count, oracle CRC-17, no crc_error): an ISO-timed BRS frame at 260; a BRS=0 FD frame at
    the nominal rate under the same config; while capture is enabled, data_cyc 100 is
    written and a BRS frame at 100 decodes; a bank-1 write to another device ID leaves
    DataCyc at 100; 260 written on DEV_ID reaches DataCyc and a BRS frame at 260 decodes. Nominal prescaler 20 (320 clk/bit)
    keeps the data phase faster than the nominal phase, as on a real bus."""
    await reset(dut)
    await write_cfg(dut, cfg(DEV_ID, CAN_CFG_TYPE_DATA | 260))   # data bank: data_cyc = 0x104
    await write_cfg(dut, cfg(DEV_ID, (20 << 1) | 1))             # primary: enable, prescaler 20
    got = []
    start_collector(dut, got)
    bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=20)
    await bfm.idle(bits=4)
    data = [0x5A, 0xA5, 0x3C]
    meta = await bfm.send_fd_dualrate(data_bit_time=260, can_id=0x123, data=data,
                                      ide=False, esi=0, stuff_count=0)
    await ClockCycles(dut.CLK, 30 * 16 * 20)
    win = frame_window(got)
    exp = expect_fd_std(0x123, 0, len(data), data, gray=0, crc=meta["crc"], crc_w=meta["crc_w"])
    assert win == exp, "data phase at 260 clk/bit (bit 8 set) did not decode:" + _diff(win, exp)
    assert int(dut.dataCyc_r.value) == 260, (
        f"data_cyc write 260 (bit 8 set) gave DataCyc={int(dut.dataCyc_r.value)}")
    # Clean ISO-timed frames: each with its correct stuff count (dynamic stuff bits mod 8)
    # and its CRC-17 from the repository oracle (_fd_crc_oracle over _fd_crc_region,
    # test_can_fd_crc_golden.py), so each must decode with NO crc_error.
    async def clean_fd(cid, data, brs, sc, crc, rate):
        got.clear()
        await bfm.idle(bits=8)
        if brs:
            await bfm.send_fd_dualrate(data_bit_time=rate, iso_brs=True, tx_sample_point=(0.75, 0.75),
                                       iso_delim=True, can_id=cid, data=data, ide=False, esi=0,
                                       stuff_count=sc, force_crc=crc)
        else:
            await bfm.send_fd(can_id=cid, data=data, ide=False, brs=0, esi=0, stuff_count=sc,
                              force_crc=crc)
        await ClockCycles(dut.CLK, 30 * 16 * 20)
        drained = [(mtype(m), payload(m)) for m in got]       # the whole drain, not a window
        exp = expect_fd_clean(cid, brs, len(data), data, sc, crc)
        assert drained == exp, (f"frame {cid:#x} (BRS={brs}, data_cyc {int(dut.dataCyc_r.value)}) "
                                f"drained output differs:" + _diff(drained, exp))

    await clean_fd(0x2A5, [0x11, 0x22, 0x33, 0x44], 1, 1, 0x17ABB, 260)   # ISO BRS path at 260
    await clean_fd(0x155, [0xC3, 0x3C], 0, 1, 0x05370, 260)               # BRS=0: nominal rate throughout
    # a runtime change while capture is enabled: 100, used on the wire, then another
    # device's bank-1 write (must not reach this datalogger), then 260 on DEV_ID
    await write_cfg(dut, cfg(DEV_ID, CAN_CFG_TYPE_DATA | 100))
    assert int(dut.dataCyc_r.value) == 100, f"data_cyc 100 while enabled gave DataCyc={int(dut.dataCyc_r.value)}"
    await clean_fd(0x0A7, [0x12, 0x34], 1, 0, 0x13C62, 100)
    await write_cfg(dut, cfg(OTHER_DEV_ID, CAN_CFG_TYPE_DATA | 260))
    assert int(dut.dataCyc_r.value) == 100, (
        f"a data_cyc write to device {OTHER_DEV_ID} changed this datalogger's DataCyc to "
        f"{int(dut.dataCyc_r.value)}")
    await write_cfg(dut, cfg(DEV_ID, CAN_CFG_TYPE_DATA | 260))
    assert int(dut.dataCyc_r.value) == 260, (
        f"data_cyc 260 written while enabled gave DataCyc={int(dut.dataCyc_r.value)}")
    await clean_fd(0x3C1, [0x0F, 0xF0, 0x99], 1, 2, 0x05BD8, 260)


@cocotb.test()
@requires("CAN-REQ-26")
async def zero_sample_point_write_falls_back_to_192(dut):
    """CAN-REQ-26: reset gives both sample points 192 (75 %), and a sample-point sub-word
    written as 0 means 192, on its own register only. Registers (nominal SP, data SP,
    data_cyc) are read directly.
    1. Set (224, 189, 30); nominal written 0 -> (192, 189, 30): the data SP is kept.
    2. Set nominal 224 again -> (224, 189, 30); data written 0 -> (224, 192, 30): the
       nominal SP is kept.
    3. Set (224, 189, 30) again, assert RST -> (192, 192, 50): reset restores all three."""
    await reset(dut)
    regs = lambda: (int(dut.nomSpFrac_r.value), int(dut.dataSpFrac_r.value), int(dut.dataCyc_r.value))
    nom = lambda v: write_cfg(dut, cfg(DEV_ID, CAN_CFG_TYPE_DATA | CAN_CFG_SP | v))
    dat = lambda v: write_cfg(dut, cfg(DEV_ID, CAN_CFG_TYPE_DATA | CAN_CFG_SP | CAN_CFG_SP_DATA | v))
    await write_cfg(dut, cfg(DEV_ID, CAN_CFG_TYPE_DATA | 30))
    await nom(224)
    await dat(189)
    assert regs() == (224, 189, 30), f"setup: {regs()}, expected (224, 189, 30)"
    await nom(0)
    assert regs() == (192, 189, 30), f"nominal SP written 0: {regs()}, expected (192, 189, 30)"
    await nom(224)
    assert regs() == (224, 189, 30), f"nominal SP set again: {regs()}, expected (224, 189, 30)"
    await dat(0)
    assert regs() == (224, 192, 30), f"data SP written 0: {regs()}, expected (224, 192, 30)"
    await dat(189)
    assert regs() == (224, 189, 30), f"before reset: {regs()}, expected (224, 189, 30)"
    dut.CONFIG.value = 0
    dut.RST.value = 1
    await ClockCycles(dut.CLK, 4)
    dut.RST.value = 0
    await ClockCycles(dut.CLK, 2)
    assert regs() == (192, 192, DEFAULT_DATA_CYC), f"after RST: {regs()}, expected (192, 192, 50)"
    dut._log.info("PASS zero_sample_point_write_falls_back_to_192 — each zero write keeps the other "
                  "SP, reset restores (192, 192, 50)")

@cocotb.test()
@requires("CAN-REQ-24")
async def primary_rewrite_while_enabled_keeps_the_data_period(dut):
    """CAN-REQ-24: a type-0 (primary) write must not disturb the data rate, also when it
    arrives while capture is already enabled. data_cyc 260, primary prescaler 20, then a
    clean ISO BRS frame decodes; then the primary is rewritten to prescaler 25 (400
    clk/bit) while enabled: DataCyc still reads 260, and a clean ISO BRS frame with its
    nominal phase at 400 and its data phase at 260 clk/bit decodes. Each vector's WHOLE
    drained output is compared (no records before or after the frame)."""
    await reset(dut)
    await write_cfg(dut, cfg(DEV_ID, CAN_CFG_TYPE_DATA | 260))
    await write_cfg(dut, cfg(DEV_ID, (20 << 1) | 1))
    got = []
    start_collector(dut, got)

    async def clean_iso_frame(prescaler, cid, data, sc, crc):
        bfm = CanBusBFM(dut.CAN_PINS, dut.CLK, prescaler=prescaler)
        await bfm.idle(bits=8)
        await ClockCycles(dut.CLK, 16)
        got.clear()
        await bfm.send_fd_dualrate(data_bit_time=260, iso_brs=True, tx_sample_point=(0.75, 0.75),
                                   iso_delim=True, can_id=cid, data=data, ide=False, esi=0,
                                   stuff_count=sc, force_crc=crc)
        await ClockCycles(dut.CLK, 30 * 16 * prescaler)
        drained = [(mtype(m), payload(m)) for m in got]
        exp = expect_fd_clean(cid, 1, len(data), data, sc, crc)
        assert drained == exp, (f"prescaler {prescaler}, data_cyc {int(dut.dataCyc_r.value)}: frame "
                                f"{cid:#x} drained output differs:" + _diff(drained, exp))

    await clean_iso_frame(20, 0x2A5, [0x11, 0x22, 0x33, 0x44], 1, 0x17ABB)
    await write_cfg(dut, cfg(DEV_ID, (25 << 1) | 1))              # primary rewrite while enabled
    assert int(dut.dataCyc_r.value) == 260, (
        f"a primary rewrite while enabled changed DataCyc to {int(dut.dataCyc_r.value)}")
    await clean_iso_frame(25, 0x3C1, [0x0F, 0xF0, 0x99], 2, 0x05BD8)
    assert int(dut.dataCyc_r.value) == 260, f"DataCyc after the frame: {int(dut.dataCyc_r.value)}"
    dut._log.info("PASS primary_rewrite_while_enabled_keeps_the_data_period — prescaler 20 -> 25 "
                  "while enabled, data_cyc 260 kept, both frames clean")

def main():
    run_simulation(
        top_level="can_datalogger",
        module="test_can_datalogger_datacfg",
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
