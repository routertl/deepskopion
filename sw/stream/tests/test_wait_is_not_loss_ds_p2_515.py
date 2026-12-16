# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: MPL-2.0
"""DS-P2.515: a counter of clock cycles is never reported as an amount of lost data.

Measured on the DE25 (2026-12-15, image 83a1ab2a): DROP_CNT_UART rose by 252441257 while 1200 of 1200 UART bytes arrived.
The expected values below are literals from the RTL, not read from the code under test.
"""
import sys
from pathlib import Path

import pytest

from sw.stream import data_source as ds
from sw.stream.data_source import LossProvenanceWatcher, build_proto_stats, read_regbank_stats
from sw.stream.regbank import FakeRegbank, Regs
from sw.stream.tests.test_stacked_ds_p2_74 import Rig

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "contracts" / "wave_stream_v1"))
import wave_stream_contract as C  # noqa: E402

#: What one count of each register is, from the RTL that drives it. "cycle": the count rises once per clock while a
#: message waits. "item": it rises once per thing that is gone.
UNIT = {
    Regs.ERR_CNT_EDGE: "item",            # edge entries refused by the internal FIFO
    Regs.EDGE_OVF_CNT_UART: "item",       # UART capture-FIFO entries refused while FULL
    Regs.DROP_CNT_SPI: "item",            # qspi_datalogger pulses VLD for one cycle: VLD and not RDY = one message gone
    Regs.DROP_CNT_I2C: "cycle",           # i2c_datalogger holds VLD until RDY
    Regs.DROP_CNT_UART: "cycle",          # uart_datalogger holds VLD until RDY (UART-REQ-21)
    Regs.DDR_BACKPRESSURE_CNT: "cycle",   # framer_out_valid and not ddr_s_axis_ready, per clock
}


#: BUILD_DATE of real images, read on the DE25: 9e6231e6 (2026-12-11) offers a UART byte for one clock, 83a1ab2a
#: (2026-12-14) holds it.
BUILT_BEFORE_THE_HOLD = 0x6B1C2609
FIRST_HOLDING_SECOND = 1797230124


def _rise(reg, by, build_date=FIRST_HOLDING_SECOND):
    rb = FakeRegbank()
    rb.write_u32(Regs.BUILD_DATE, build_date)
    w = LossProvenanceWatcher()
    w.poll(rb, 0, 50)
    rb.write_u32(reg, by)
    return w.poll(rb, 100, 50)


def test_no_cycle_counter_is_listed_as_a_loss_counter():
    for reg, *_ in ds._LOSS_COUNTERS:
        assert UNIT[reg] == "item", f"register 0x{reg:04x} counts cycles; it cannot say how much was lost"


def test_every_cycle_counter_the_watcher_reads_is_a_known_one():
    for reg, *_ in ds._WAIT_COUNTERS:
        assert UNIT[reg] == "cycle"


def test_uart_waiting_raises_no_annotation_on_an_image_that_holds_the_byte():
    assert _rise(Regs.DROP_CNT_UART, 5_000_000) == []


@pytest.mark.parametrize("build_date", [BUILT_BEFORE_THE_HOLD, FIRST_HOLDING_SECOND - 1, 0])
def test_uart_waiting_warns_on_an_older_or_unidentified_image(build_date):
    """There a refused byte is gone, and EDGE_OVF_CNT_UART does not see it."""
    (a,) = _rise(Regs.DROP_CNT_UART, 3, build_date)
    assert (a.kind, a.fields["loss_stage"], a.fields["domain"], a.channel_id) == ("loss", "arbiter_drop", "uart", 100)
    assert a.text == "! uart data may be missing: back-pressure (3 wait cycles)"


def _uart_stall_through_the_daemon(reg, count):
    """30 UART bytes through the daemon's own drain, with *reg* rising between the two halves."""
    rig = Rig()
    rig.regbank.set(Regs.BUILD_DATE, FIRST_HOLDING_SECOND)
    rig.regbank._ds_manifest = (ds._image_identity(rig.regbank), frozenset({"EDGE_OVF_CNT_UART"}))
    rig.tick()                                        # the image identity is new: seeds the baselines again
    data = bytes(range(0x41, 0x41 + 30))
    rig.uart(data[:15])
    out = rig.tick()
    rig.drop(reg, count)
    rig.uart(data[15:])
    out += rig.tick()
    assert [a.fields["byte"] for a in out if a.kind == "uart_byte"] == list(data)
    return [a for a in out if a.kind == "loss"]


def test_daemon_reports_no_loss_when_every_uart_byte_arrives_through_a_stall():
    assert _uart_stall_through_the_daemon(Regs.DROP_CNT_UART, 252_441) == []


def test_daemon_still_reports_refused_uart_edges():
    (a,) = _uart_stall_through_the_daemon(Regs.EDGE_OVF_CNT_UART, 7)
    assert (a.fields["loss_stage"], a.fields["lost_count"]) == ("internal_fifo_overflow", 7)


@pytest.mark.parametrize("reg, domain, stage, text", [
    (Regs.DROP_CNT_I2C, "i2c", "arbiter_drop", "! i2c data may be missing: back-pressure (5000000 wait cycles)"),
    (Regs.DDR_BACKPRESSURE_CNT, "ring", "ring_full", "! ring data may be missing: ring full (5000000 wait cycles)"),
])
def test_waiting_that_can_hide_data_says_so_without_an_amount(reg, domain, stage, text):
    (a,) = _rise(reg, 5_000_000)
    assert (a.kind, a.fields["loss_stage"], a.fields["domain"]) == ("loss", stage, domain)
    assert a.fields["lost_count"] == 0    # the amount is unknown; the stream contract allows no null here (next test)
    assert a.fields["wait_cycles"] == 5_000_000
    failures = []
    C._check_annotation_payload("loss", {"kind": a.kind, "payload": a.fields}, failures)
    assert failures == []
    assert a.text == text


@pytest.mark.parametrize("lost_count", [{"lost_count": None}, {}])
def test_the_contract_refuses_an_unknown_amount(lost_count):
    """Why the marker sends 0. When the contract can carry an unknown amount, this goes red: send that instead."""
    failures = []
    C._check_annotation_payload("loss", {"kind": "loss", "payload": {
        "loss_stage": "ring_full", "domain": "ring", "in_band": False, **lost_count}}, failures)
    assert failures


def test_spi_dropped_messages_are_still_a_loss_with_an_amount():
    (a,) = _rise(Regs.DROP_CNT_SPI, 3)
    assert (a.kind, a.fields["loss_stage"], a.fields["domain"], a.fields["lost_count"]) == ("loss", "arbiter_drop", "spi", 3)
    assert a.text == "! 3 spi event(s) lost (arbiter drop)"


def test_drops_is_published_only_where_it_counts_messages():
    rb = FakeRegbank()
    rb.write_u32(Regs.DROP_CNT_I2C, 11)
    rb.write_u32(Regs.DROP_CNT_SPI, 22)
    rb.write_u32(Regs.DROP_CNT_UART, 33)
    stats = build_proto_stats(rb.read_u32)
    assert {p: stats[p]["drops"] for p in ("i2c", "spi", "uart")} == {"i2c": None, "spi": 22, "uart": None}


def test_the_waiting_stays_visible_as_cycles():
    rb = FakeRegbank()
    rb.write_u32(Regs.DROP_CNT_I2C, 11)
    rb.write_u32(Regs.DROP_CNT_UART, 33)
    assert read_regbank_stats(rb)["wait_cycles"] == {"i2c": 11, "uart": 33}
