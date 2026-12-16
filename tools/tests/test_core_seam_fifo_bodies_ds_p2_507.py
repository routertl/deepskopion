# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P2.507: the core-seam simulation runner compiles rr_ddr_stream's FIFO bodies for the active target's vendor.

hw/sim/cocotb/tests/stimulus/core_seam/_core_seam_common.py listed rr_ddr_stream's Xilinx XPM bodies
(support/xilinx/rr_fifo_*_xpm_body.vhd, file-scope ``library xpm``) for every target, so a DE25 (Altera) core-seam
simulation compiled Xilinx XPM. The runner now takes the bodies from _ddr_stream_bodies.fifo_sources, which reads the
package's own ``synthesis.sources_per_vendor`` for the vendor of the target rr runs.
"""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SEAM = ROOT / "hw" / "sim" / "cocotb" / "tests" / "stimulus" / "core_seam"
PKG = ROOT / "libs" / "routertl" / "rr_ddr_stream"
LIBRARY_XPM = re.compile(r"^\s*library\s+[^;]*\bxpm\b", re.I | re.M)

_spec = importlib.util.spec_from_file_location("_ddr_stream_bodies", SEAM / "_ddr_stream_bodies.py")
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)


@pytest.fixture(autouse=True)
def _installed_package():
    assert (PKG / "ip.yml").is_file(), "PRECONDITION: rr_ddr_stream is not installed (rr workspace sync / rr pkg install)"


def _bodies(target: str, monkeypatch) -> list[Path]:
    monkeypatch.setenv("RR_TARGET", target)
    return [Path(p) for p in B.fifo_sources(ROOT)]


def test_the_de25_seam_compiles_no_xpm(monkeypatch):
    files = _bodies("targets/de25_datalogger.yml", monkeypatch)
    assert B.active_vendor(ROOT) == "altera"
    assert [f.name for f in files] == ["rr_fifo_async_mixed_xpm_body_stub.vhd", "rr_fifo_async_mixed.vhd",
                                       "rr_fifo_sync_xpm_body_stub.vhd", "rr_fifo_sync.vhd"]
    with_xpm = [f.name for f in files if LIBRARY_XPM.search(f.read_text(encoding="utf-8"))]
    assert with_xpm == [], f"the DE25 core-seam source list compiles library xpm in {with_xpm}"


def test_the_zybo_seam_keeps_the_xpm_bodies(monkeypatch):
    """Control: the reader is not blind to XPM, and the Zybo still gets the Xilinx bodies it compiled before."""
    files = _bodies("targets/zybo_datalogger.yml", monkeypatch)
    assert [f.relative_to(PKG).as_posix() for f in files] == [
        "rtl/support/xilinx/rr_fifo_async_mixed_xpm_body.vhd", "rtl/support/rr_fifo_async_mixed.vhd",
        "rtl/support/xilinx/rr_fifo_sync_xpm_body.vhd", "rtl/support/rr_fifo_sync.vhd"]
    assert all(LIBRARY_XPM.search(f.read_text(encoding="utf-8")) for f in files if "xpm_body" in f.name)


def test_the_runner_takes_its_fifo_bodies_from_the_selector():
    """The runner's source list names no vendor body file by path, so it cannot fall back to the Xilinx list."""
    text = (SEAM / "_core_seam_common.py").read_text(encoding="utf-8")
    assert "*fifo_sources(DEEPSKOPION_ROOT)" in text
    assert "support/xilinx/" not in text and "support/intel/" not in text


def test_an_unknown_vendor_is_refused():
    with pytest.raises(RuntimeError, match="declares no FIFO bodies"):
        B.fifo_sources(ROOT, vendor="lattice")
