# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P3.166 — Raw ja[*], jb[*] and PS7 EMIO pins reach regs_in_reg status bits with no synchronizer.

Finding F5 (DS-T1.17 Zybo constraint evidence): EMIO_PROBE (slot 11, byte address 44)
sampled raw external PMOD pins (ja[7:4], ja[1:0], jb[0]) and PS7 EMIO peripheral
outputs (UART0_TX, I2C0_*, SPI0_*) directly through emioProbeWord into
telemetryIn, which i_regbank registered into regs_in_reg[11] on clk_fpga_0 without
a synchronizer or timing constraint.

The fix introduces one scalar 2-FF synchronizer per independent probe bit, with
ASYNC_REG="TRUE" in deepskopion_core.vhd before presenting the assembled snapshot
to the AXI-Lite regbank. It first declared the asynchronous first stages as false
paths in timing.xdc and de25_timing.sdc. DS-P2.466 (DE25) and DS-P2.467 (Zybo)
measured that those -to cuts removed only same-clock core paths, so both constraint
files now carry no exception on these first stages, and the tests below forbid one;
a post-implementation build check guards new asynchronous arrivals instead.
"""
from __future__ import annotations

from pathlib import Path
import re

import pytest


ROOT = Path(__file__).resolve().parents[2]

# Receipt intended-assertion markers, assembled via concatenation so the contiguous
# substring exists nowhere in this test source file.
_MARKER_SYNC = "EMIO_PROBE status readback " + "is not synchronized with 2-FF async_reg"
_MARKER_XDC = "timing.xdc cuts the same-clock arrivals " + "into the EMIO probe first stages"
_MARKER_DE25 = "de25_timing.sdc cuts the same-clock arrivals " + "into the EMIO probe first stages"


def _code(path: Path) -> str:
    """Return file text stripped of comments and trailing whitespace."""
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text(encoding="utf-8").splitlines())


def test_emio_probe_status_readback_is_synchronized() -> None:
    """DS-P3.166 / Finding F5: EMIO_PROBE must be 2-FF synchronized with ASYNC_REG
    before feeding the AXI-Lite register file (telemetryIn). Sampling raw
    emioProbeWord directly propagates metastability from PMOD pins (ja, jb)
    and PS7 EMIO outputs into regs_in_reg[11]."""
    core_path = ROOT / "hw/rtl/deepskopion_core.vhd"
    core = core_path.read_text(encoding="utf-8")

    # 1. Each of the 31 independent inputs must have its own two-flop chain.
    sync_type = re.search(
        r"type\s+t_emio_probe_sync\s+is\s+array\s*\(30\s+downto\s+0\)\s+of\s+std_logic_vector\s*\(1\s+downto\s+0\)",
        core,
    )
    assert sync_type, f"{_MARKER_SYNC}: per-bit 31 x 2-FF synchronizer type missing"
    sync_decl = re.search(r"signal\s+emioProbeSync_r\s*:\s*t_emio_probe_sync", core)
    assert sync_decl, f"{_MARKER_SYNC}: emioProbeSync_r per-bit array missing"

    # 2. The complete per-bit array must carry attribute async_reg = "TRUE".
    sync_async = re.search(r"attribute\s+async_reg\s+of\s+emioProbeSync_r\s*:\s*signal\s+is\s+\"TRUE\"", core, re.I)
    assert sync_async, f"{_MARKER_SYNC}: attribute async_reg of emioProbeSync_r is not TRUE"

    # 3. The clk_sys process must shift each raw bit through its dedicated chain.
    p_sync = re.search(
        r"emioProbeSync_r\(i\)\s*<=\s*emioProbeSync_r\(i\)\(0\)\s*&\s*emioProbeWord\(i\)",
        core,
    )
    assert p_sync, f"{_MARKER_SYNC}: per-bit 2-FF shift assignment missing"

    # 4. telemetry must sample only the assembled synchronized stages.
    tel_sync = re.search(
        r"telemetryIn\s*\(\s*C_INDEX_EMIO_PROBE\s*/\s*4\s*\)\.data\s*<=\s*reaTrigSticky_r\s*&\s*emioProbeSyncW\s*;",
        core,
    )
    assert tel_sync, f"{_MARKER_SYNC}: telemetry does not sample emioProbeSyncW"

    tel_raw = re.search(
        r"telemetryIn\s*\(\s*C_INDEX_EMIO_PROBE\s*/\s*4\s*\)\.data\s*<=\s*reaTrigSticky_r\s*&\s*emioProbeWord",
        core,
    )
    assert not tel_raw, f"{_MARKER_SYNC}: telemetryIn(C_INDEX_EMIO_PROBE / 4) still samples raw emioProbeWord"


def test_timing_xdc_keeps_the_clk_fpga_0_arrivals_into_the_emio_first_stages_timed() -> None:
    """DS-P3.166, revised by DS-P2.467 (MC ruling 2026-12-07): on the Zybo the EMIO first
    stages receive no timed asynchronous arrival (the PMOD ports carry no input delay, the
    PS-side sources are unclocked); every timed arrival is a clk_fpga_0 path from the status
    bits packed into emio_probe_word, which must stay timed. So timing.xdc must not cut into
    those first stages at all (the old -to cut removed exactly those paths); the build's
    hw/vivado/ds_cdc_first_stage_check_impl.tcl guards new asynchronous arrivals instead."""
    xdc_path = ROOT / "hw/xdc/timing.xdc"
    xdc = _code(xdc_path)

    cuts = [ln for ln in xdc.splitlines() if re.search(r"set_(false_path|max_delay|multicycle_path)\b", ln)]
    into_emio = [ln for ln in cuts if "emio_probe" in ln or "emioProbe" in ln]
    assert not into_emio, f"{_MARKER_XDC}: timing.xdc cuts into the EMIO first stages: {into_emio}"
    assert "emioProbeSync_r" not in xdc, f"{_MARKER_XDC}: timing.xdc still selects the EMIO first stages"


def test_de25_timing_sdc_keeps_the_clk_sys_arrivals_into_the_emio_first_stages_timed() -> None:
    """DS-P3.166, revised by DS-P2.466 (MC ruling 2026-12-07): on the DE25 the EMIO
    first stages receive no timed asynchronous arrival (the pins carry no input delay,
    the HPS-side sources are unclocked); every timed arrival is a clk_sys path from
    the internal status bits packed into emioProbeWord, which must stay timed. So
    de25_timing.sdc must not cut into those first stages at all (a -to cut there
    removes clk_sys timing); the build's ds_cdc_first_stage_check.tcl guards new
    asynchronous arrivals instead."""
    sdc_path = ROOT / "hw/sdc/de25/de25_timing.sdc"
    sdc = _code(sdc_path)

    cuts = [ln for ln in sdc.splitlines() if re.search(r"set_(false_path|max_delay|multicycle_path)\b", ln)]
    into_emio = [ln for ln in cuts if "emio_probe" in ln or "emioProbe" in ln]
    assert not into_emio, f"{_MARKER_DE25}: de25_timing.sdc cuts into the EMIO first stages: {into_emio}"
    assert "emioProbeSync_r" not in sdc and "_ds_emio_probe_meta" not in sdc, (
        f"{_MARKER_DE25}: de25_timing.sdc still selects the EMIO first stages for an exception"
    )
