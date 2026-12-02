# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P1.133: a stimulus arm disables the data loggers of the protocols it moves off "internal".

Each arm overwrites EMIO_MUX_SEL, so a protocol whose source bit was 1 (the stimulus) returns to its PMOD header
source. On the DE25 an I2C logger left enabled on the PMOD source reports an endless STRETCH_ERROR storm: an i2c arm
followed by an spi arm made the self-test fail (DE25 board runs 2026-11-28, I2C logger enabled 194 ms before the
first STRETCH_ERROR with the mux at PMOD and no stimulus). A logger whose source was already PMOD keeps its state:
the boot defaults enable the UART logger (id 12) on its header source on purpose.

The register offsets and ids are hard-coded here (EMIO_MUX_SEL 0x24, DATALOGGER_CONFIG 0x20; I2C 4, UART 12, SPI 8,
edge 1), so a renamed constant cannot make the test agree with a wrong armer.
"""
from __future__ import annotations

import pytest

from sw.stream import regbank as R
from sw.stream import stimulus_armer as A

EMIO_MUX_SEL, DATALOGGER_CONFIG = 0x24, 0x20


class _Rb:
    """A register file: reads return the last write, so EMIO_MUX_SEL carries the earlier arm's word."""

    def __init__(self, mux: int = 0):
        self.regs = {EMIO_MUX_SEL: mux}
        self.writes = []

    def write_u32(self, off, val):
        self.writes.append((int(off), int(val)))
        self.regs[int(off)] = int(val)

    def read_u32(self, off):
        return self.regs.get(int(off), 0)


def _logger_state(writes, device_id):
    """The last DATALOGGER_CONFIG write for ``device_id``: True enabled, False disabled, None never written."""
    words = [v for o, v in writes if o == DATALOGGER_CONFIG and (v >> 11) == device_id]
    return None if not words else bool(words[-1] & 1)


@pytest.fixture(autouse=True)
def _no_sleep_no_mss(monkeypatch):
    monkeypatch.setattr(A.time, "sleep", lambda _s: None)
    monkeypatch.setenv("DS_MSS_FABRIC", "0")


def test_spi_after_i2c_disables_the_i2c_logger_before_the_mux_moves():
    rb = _Rb()
    A.arm_i2c(rb)
    assert rb.regs[EMIO_MUX_SEL] == 0x1 and _logger_state(rb.writes, 4) is True
    start = len(rb.writes)
    A.arm_spi(rb)
    spi_writes = rb.writes[start:]
    assert _logger_state(rb.writes, 4) is False, f"the I2C logger stays enabled on its PMOD source: {spi_writes}"
    disable = spi_writes.index((DATALOGGER_CONFIG, 4 << 11))
    mux = next(i for i, (o, _) in enumerate(spi_writes) if o == EMIO_MUX_SEL)
    assert disable < mux, f"the I2C logger is disabled only after the mux returned it to PMOD: {spi_writes}"
    assert _logger_state(rb.writes, 8) is True


@pytest.mark.parametrize("first, second, moved", [
    ("i2c", "uart", 4), ("uart", "i2c", 12), ("uart", "spi", 12), ("spi", "i2c", 8), ("edge", "spi", 1),
])
def test_every_arm_disables_the_logger_it_moves_off_the_stimulus(first, second, moved):
    rb = _Rb()
    A.ARMERS[first](rb)
    A.ARMERS[second](rb)
    assert _logger_state(rb.writes, moved) is False, rb.writes


def test_a_logger_already_on_its_header_source_keeps_its_state():
    # Boot state: the UART logger enabled on PMOD (mux bit 0x2 clear). An i2c arm must not touch it.
    rb = _Rb(mux=0x0)
    A.arm_i2c(rb)
    assert _logger_state(rb.writes, 12) is None, rb.writes


def test_a_fresh_spi_arm_writes_no_disable():
    rb = _Rb(mux=0x0)
    A.arm_spi(rb)
    assert [v for o, v in rb.writes if o == DATALOGGER_CONFIG and not v & 1] == [8 << 11], rb.writes


def test_the_board_regbank_can_read_the_mux():
    # The armer learns the earlier source from EMIO_MUX_SEL; the board's regbank classes must be able to read it.
    for name in ("MmioRegbank", "FakeRegbank"):
        assert callable(getattr(getattr(R, name), "read_u32", None)), name
