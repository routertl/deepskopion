# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: MPL-2.0
"""DS-T3.54: software side of EDGE_OVF_CNT_UART (0x012C), UART capture-FIFO entries refused while FULL.

WHAT THIS GUARDS
----------------
* capability: the register exists only on images whose register manifest (REGBANK_DATA) names it. On an older image
  the slot is a hole that reads 0, so STATS reports ``uart_edge_ovf: None`` there ("unavailable"), never 0, and the
  loss watcher never reads the slot. An unreadable manifest is retried, not cached as "absent".
* the loss watcher (LossProvenanceWatcher) reports a rising count as an ERR_EVT_INTERNAL_FIFO_OVERFLOW ``loss``
  annotation on the UART domain, judging the delta against the physical bound (one refusal per UART lane per sample
  clock, lanes from the built mix) instead of the fixed 1 << 24 cap:
  - a true wrap (0xFFFFFFFE -> 2) is 4 refusals, not a reset;
  - a delta above the old cap that fits the bound is reported;
  - a delta above the bound (a reload from a large count) re-seeds, and the next real delta is reported;
  - a reload near the wrap boundary whose delta fits the bound cannot be told from real refusals (no reload counter
    exists): it is reported, which is the documented ambiguity, pinned here so it cannot change silently;
  - a gap long enough to hold a full wrap re-seeds;
  - a failed read leaves the baseline (value AND time) untouched, so the next good read is judged over the real gap;
  - the lane count comes from the built mix: the same delta is in bound for 5 lanes and out of bound for 1.

DEPLOYMENT ENVIRONMENT
----------------------
No hardware. The register manifest served by the fake is the committed hw/rtl/regbank/regbank_schema.hex (this
build), or that manifest with EDGE_OVF_CNT_UART removed (an older image).
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from sw.stream import arm_datalogger_defaults
from sw.stream import zs_msg
from sw.stream.data_source import LossProvenanceWatcher, read_regbank_stats
from sw.stream.regbank import FakeRegbank, Regs, manifest_register_names

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_HEX = ROOT / "hw" / "rtl" / "regbank" / "regbank_schema.hex"
CLK = 100_000_000


def _manifest_words(drop: str | None = None) -> list[int]:
    words = [int(w, 16) for w in SCHEMA_HEX.read_text(encoding="utf-8").split()]
    if drop is None:
        return words
    raw = b"".join(w.to_bytes(4, "little") for w in words)
    text = raw.decode("utf-8", errors="replace")
    start = text.index(f"- name: {drop}\n")
    end = text.index("- name:", start + 1)
    out = (text[:start] + text[end:]).encode("utf-8")
    out += b"\0" * (-len(out) % 4)
    return [int.from_bytes(out[i:i + 4], "little") for i in range(0, len(out), 4)]


class Rom:
    """One manifest ROM with ONE cursor, as in the hardware; several regbank objects may share it."""

    def __init__(self, manifest):
        self.manifest = manifest
        self.ptr = 0


class ImageRegbank(FakeRegbank):
    """A FakeRegbank with a streaming register manifest (REGBANK_NUM_WORDS resets, REGBANK_DATA advances)."""

    def __init__(self, manifest: list[int] | None, fail_manifest: int = 0, forbid: tuple[int, ...] = (),
                 rom: Rom | None = None, data_delay: float = 0.0, ident: int = 0x396B4E71):
        super().__init__()
        self.rom = rom if rom is not None else Rom(manifest)
        self.fail_manifest = fail_manifest     # this many REGBANK_NUM_WORDS reads raise first
        self.forbid = set(forbid)
        self.fail_reads: set[int] = set()
        self.data_delay = data_delay           # a pause per REGBANK_DATA read, so two readers interleave
        self.reads: list[int] = []
        self.set(Regs.GIT_HASH, ident)

    @property
    def manifest(self):
        return self.rom.manifest

    @manifest.setter
    def manifest(self, m):
        self.rom.manifest = m

    def read_u32(self, offset: int) -> int:
        self.reads.append(offset)
        assert offset not in self.forbid, f"read of {offset:#06x}, which this image does not have"
        if offset in self.fail_reads:
            raise OSError("bus error")
        if offset == Regs.REGBANK_NUM_WORDS:
            if self.fail_manifest:
                self.fail_manifest -= 1
                raise OSError("bus error")
            self.rom.ptr = 0
            return len(self.manifest or [])
        if offset == Regs.REGBANK_DATA:
            m, i = self.manifest, self.rom.ptr
            self.rom.ptr = i + 1
            if self.data_delay:
                time.sleep(self.data_delay)
            return m[i] if m and i < len(m) else 0
        return super().read_u32(offset)


NEW = _manifest_words()
OLD = _manifest_words(drop="EDGE_OVF_CNT_UART")


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def lanes(monkeypatch):
    """Set the UART lane count the built mix reports (the config ROM reader)."""
    box = {"ids": [1, 2]}
    monkeypatch.setattr(arm_datalogger_defaults, "read_uart_ids_from_regbank", lambda rb, *a, **k: box["ids"])
    return box


def _ovf(anns):
    return [a for a in anns if a.fields["domain"] == "uart"
            and a.fields["provenance_code"] == zs_msg.ERR_EVT_INTERNAL_FIFO_OVERFLOW]


# ── capability ────────────────────────────────────────────────────────────


def test_the_manifest_names_the_register_only_on_this_image():
    assert Regs.EDGE_OVF_CNT_UART == 0x012C
    new = manifest_register_names(ImageRegbank(NEW))
    old = manifest_register_names(ImageRegbank(OLD))
    assert new is not None and "EDGE_OVF_CNT_UART" in new and "DROP_CNT_UART" in new
    assert old is not None and "EDGE_OVF_CNT_UART" not in old and "DROP_CNT_UART" in old
    assert manifest_register_names(ImageRegbank(NEW, fail_manifest=1)) is None


def test_stats_report_the_count_on_this_image_and_unavailable_on_an_older_one():
    rb = ImageRegbank(NEW)
    rb.set(Regs.EDGE_OVF_CNT_UART, 1234)
    assert read_regbank_stats(rb)["uart_edge_ovf"] == 1234
    old = ImageRegbank(OLD)                      # its hole reads 0, which must not read as "no loss"
    assert read_regbank_stats(old)["uart_edge_ovf"] is None
    assert Regs.EDGE_OVF_CNT_UART not in old.reads


def test_an_unreadable_manifest_is_retried_not_cached_as_absent():
    rb = ImageRegbank(NEW, fail_manifest=1)
    rb.set(Regs.EDGE_OVF_CNT_UART, 7)
    assert read_regbank_stats(rb)["uart_edge_ovf"] is None
    assert read_regbank_stats(rb)["uart_edge_ovf"] == 7


def test_the_watcher_never_reads_the_slot_on_an_older_image(lanes):
    rb = ImageRegbank(OLD)
    clk = Clock()
    w = LossProvenanceWatcher(sample_clk_hz=CLK, clock=clk)
    w.poll(rb, 0, 50)
    clk.t = 0.05
    rb.set(Regs.DROP_CNT_SPI, 3)                 # the other rows still work
    rb.set(Regs.EDGE_OVF_CNT_UART, 9)            # the hole: whatever it reads must not be reported
    anns = w.poll(rb, 100, 50)
    assert [a.fields["loss_stage"] for a in anns] == ["arbiter_drop"]
    # asserted on the recorded reads: the watcher swallows read exceptions, so a forbid-on-read fake proves nothing
    assert Regs.EDGE_OVF_CNT_UART not in rb.reads


# ── the loss watcher on this image ────────────────────────────────────────


def _watch(lanes_ids, values, times, fail_at=()):
    """Poll once per (value, time); return the UART FIFO-overflow lost_count of each poll (None = no annotation)."""
    rb = ImageRegbank(NEW)
    clk = Clock()
    w = LossProvenanceWatcher(sample_clk_hz=CLK, clock=clk)
    out = []
    for i, (v, t) in enumerate(zip(values, times)):
        clk.t = t
        rb.set(Regs.EDGE_OVF_CNT_UART, v)
        rb.fail_reads = {Regs.EDGE_OVF_CNT_UART} if i in fail_at else set()
        got = _ovf(w.poll(rb, int(t * 1e9), 50))
        assert len(got) <= 1
        out.append(got[0].fields["lost_count"] if got else None)
    return out, got


def test_a_rising_count_is_one_uart_fifo_overflow_annotation(lanes):
    out, got = _watch(lanes["ids"], [100, 137], [0.0, 0.05])
    assert out == [None, 37]
    a = got[0]
    assert a.kind == "loss" and a.is_error and a.fields["in_band"] is False
    assert a.fields["loss_stage"] == "internal_fifo_overflow" and a.fields["provenance_code"] == 0xF0
    assert a.channel_id == 100


def test_a_true_wrap_is_counted_not_dropped(lanes):
    out, _ = _watch(lanes["ids"], [0xFFFFFFFE, 2], [0.0, 0.05])
    assert out == [None, 4]


def test_a_delta_above_the_old_cap_that_fits_the_bound_is_reported(lanes):
    lanes["ids"] = [1, 2, 3, 4, 5]
    big = (1 << 25) + 3                         # > 1 << 24; 5 lanes x 100 MHz x 0.5 s = 2.5e8
    out, _ = _watch(lanes["ids"], [10, 10 + big], [0.0, 0.5])
    assert out == [None, big]


def test_a_reload_from_a_large_count_reseeds_then_counts(lanes):
    out, _ = _watch(lanes["ids"], [0x80000000, 5, 9], [0.0, 0.05, 0.10])
    assert out == [None, None, 4]


def test_a_reload_near_the_wrap_inside_the_bound_is_reported_documented_ambiguity(lanes):
    # 0xFFFFFFF0 -> reload -> 5 is indistinguishable from 21 real refusals across the wrap
    out, _ = _watch(lanes["ids"], [0xFFFFFFF0, 5], [0.0, 0.05])
    assert out == [None, 21]


def test_a_gap_that_could_hold_a_full_wrap_reseeds(lanes):
    lanes["ids"] = [1, 2, 3, 4, 5]               # 5 x 1e8 = 5e8 per s: 2^32 in about 8.6 s
    out, _ = _watch(lanes["ids"], [10, 20, 25], [0.0, 9.0, 9.05])
    assert out == [None, None, 5]


def test_a_failed_read_keeps_the_baseline_and_its_time(lanes):
    lanes["ids"] = [1]
    # bound over 0.1 s with 1 lane: 1e8 x (0.125 + 0.01) = 1.35e7. The good read at 0.1 s is judged over 0.1 s, not
    # over the 0.05 s since the failed read: 1.2e7 fits only the former.
    out, _ = _watch(lanes["ids"], [0, 999, 12_000_000], [0.0, 0.05, 0.1], fail_at=(1,))
    assert out == [None, None, 12_000_000]


def test_the_bound_uses_the_lane_count_of_the_built_mix(lanes):
    delta = 60_000_000                           # over 0.1 s: above 1 lane's 1.35e7, inside 5 lanes' 6.75e7
    lanes["ids"] = [1, 2, 3, 4, 5]
    assert _watch(lanes["ids"], [0, delta], [0.0, 0.1])[0] == [None, delta]
    lanes["ids"] = [1]
    assert _watch(lanes["ids"], [0, delta], [0.0, 0.1])[0] == [None, None]


# ── T5 rv-2a38951a7b: concurrency, image changes, one envelope ────────────


def _manifest_names_of(rb):
    from sw.stream.data_source import _manifest_names
    return _manifest_names(rb)


def _concurrent(rbs):
    out = [None] * len(rbs)
    go = threading.Barrier(len(rbs))

    def run(k):
        go.wait()
        out[k] = _manifest_names_of(rbs[k])
    ts = [threading.Thread(target=run, args=(k,)) for k in range(len(rbs))]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    return out


def test_two_concurrent_first_reads_of_one_regbank_both_find_the_register():
    rb = ImageRegbank(NEW, data_delay=1e-5)
    got = _concurrent([rb, rb])
    assert all(g is not None and "EDGE_OVF_CNT_UART" in g for g in got), [None if g is None else len(g) for g in got]


def test_two_regbank_objects_sharing_the_rom_cursor_both_find_the_register():
    rom = Rom(NEW)
    got = _concurrent([ImageRegbank(None, rom=rom, data_delay=1e-5), ImageRegbank(None, rom=rom, data_delay=1e-5)])
    assert all(g is not None and "EDGE_OVF_CNT_UART" in g for g in got), [None if g is None else len(g) for g in got]


def test_a_malformed_stream_is_not_taken_for_a_manifest_and_not_cached():
    rb = ImageRegbank([0x41414141] * 64)        # words that decode to no register list
    assert manifest_register_names(rb) is None
    rb.set(Regs.EDGE_OVF_CNT_UART, 7)
    assert read_regbank_stats(rb)["uart_edge_ovf"] is None
    rb.manifest = NEW
    assert read_regbank_stats(rb)["uart_edge_ovf"] == 7


def test_a_new_image_behind_the_same_regbank_is_read_again_both_ways():
    rb = ImageRegbank(OLD, ident=0x648AF7EE)
    rb.set(Regs.EDGE_OVF_CNT_UART, 9)
    assert read_regbank_stats(rb)["uart_edge_ovf"] is None          # old image: the hole
    rb.manifest, _ = NEW, rb.set(Regs.GIT_HASH, 0x396B4E71)
    assert read_regbank_stats(rb)["uart_edge_ovf"] == 9             # new image: the counter
    rb.manifest, _ = OLD, rb.set(Regs.GIT_HASH, 0x648AF7EE)
    assert read_regbank_stats(rb)["uart_edge_ovf"] is None          # back to the old image


def test_the_watcher_reseeds_and_recounts_lanes_on_an_image_change(lanes):
    rb = ImageRegbank(NEW, ident=0xAAAA0001)
    clk = Clock()
    w = LossProvenanceWatcher(sample_clk_hz=CLK, clock=clk)
    lanes["ids"] = [1]
    rb.set(Regs.EDGE_OVF_CNT_UART, 0xFFFFFFF0)
    w.poll(rb, 0, 50)
    clk.t = 0.05
    rb.set(Regs.GIT_HASH, 0xBBBB0002)                               # another bitstream
    rb.set(Regs.EDGE_OVF_CNT_UART, 5)                               # 21 "across the wrap" if not re-seeded
    assert _ovf(w.poll(rb, 100, 50)) == []
    lanes["ids"] = [1, 2, 3, 4, 5]                                  # the new image's mix
    clk.t = 0.15
    rb.set(Regs.EDGE_OVF_CNT_UART, 5 + 60_000_000)                  # fits 5 lanes over 0.1 s, not 1
    got = _ovf(w.poll(rb, 200, 50))
    assert [a.fields["lost_count"] for a in got] == [60_000_000]


def test_a_moderate_reset_over_a_long_gap_is_not_a_loss(lanes):
    lanes["ids"] = [1, 2, 3, 4, 5]
    # 7 s at 5 lanes x 100 MHz: the raw bound is 3.5e9 but the envelope (x1.25 + 10 ms) passes 2^32, so any
    # delta would fit: the gap is ambiguous and re-seeds instead of reporting ~4.29e9 lost entries
    out, _ = _watch(lanes["ids"], [1000, 0, 4], [0.0, 7.0, 7.05])
    assert out == [None, None, 4]
