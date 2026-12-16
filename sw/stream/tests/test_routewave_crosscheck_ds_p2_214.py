# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P2.214: RouteWave's decode of a DeepSkopion stream, checked against a
DeepSkopion oracle by ``sw.stream.testbench.routewave_crosscheck``.

The RouteWave side is real: ``data/ds_p2_214/*.routewave.json`` are the
unedited ``routewave_cli stream-summary --json`` output of RouteWave 2.7.0
(logic-trace 895e4cbab647) on the daemon wire bytes of each case
(``MANIFEST.json``). ``sync_split`` and ``routed`` are wires re-framed from
the 80 MHz case (a SYNC between two halves; a CONTROL_ACK edge_route), also
decoded by real RouteWave 2.7.0 (``MANIFEST.json`` ``derived``). Each test
regenerates the dump, checks that the wire is still the byte stream RouteWave
read, and runs the cross-check through its CLI, the surface a board leg uses.
"""
from __future__ import annotations

import copy
import gzip
import hashlib
import io
import json
from functools import lru_cache
from pathlib import Path

import msgpack
import pytest

from sw.stream import protocol as proto
from sw.stream.native import ring_dump
from sw.stream.testbench import routewave_crosscheck as xc

DATA = Path(__file__).parent / "data" / "ds_p2_214"
MANIFEST = json.loads((DATA / "MANIFEST.json").read_text())
LEG1 = DATA / "zybo_leg1"


@lru_cache(maxsize=None)
def _case(name: str):
    """``(rec, wire, routewave_summary, clk_hz)`` for a pinned case."""
    c = MANIFEST["cases"][name]
    dump = getattr(ring_dump, c["generator"])(*c["args"])
    rec = ring_dump.oracle_records(dump, c["clk_hz"])
    wire = ring_dump.daemon_wire(dump, c["clk_hz"])
    assert hashlib.sha256(wire).hexdigest() == c["wire_sha256"], (
        f"{name}: the daemon wire changed since RouteWave decoded it; re-run "
        f"routewave_cli stream-summary on the new wire and re-pin {name}.routewave.json")
    assert hashlib.sha256(rec).hexdigest() == c["rec_sha256"], f"{name}: the drain records changed"
    summary = json.loads((DATA / f"{name}.routewave.json").read_text())
    return rec, wire, summary, c["clk_hz"]


@lru_cache(maxsize=None)
def _derived(name: str):
    """``(wire, routewave_summary)`` for a wire re-framed from a pinned case
    (``MANIFEST.json`` ``derived``); the summary is real RouteWave 2.7.0 output."""
    d = MANIFEST["derived"][name]
    _rec, base, _summary, _clk = _case(d["from"])
    unpacker = msgpack.Unpacker(raw=False, strict_map_key=False)
    unpacker.feed(base)
    frames = [(int(t), p) for t, p in unpacker]
    if name == "sync_split.80mhz":
        assert [t for t, _ in frames] == [proto.TAG_HELO, proto.TAG_EDGE_EVENTS, proto.TAG_EOF]
        edge = frames[1][1]
        frames = [frames[0],
                  (proto.TAG_EDGE_EVENTS, dict(edge, words=edge["words"][:1500])),
                  (proto.TAG_SYNC, {"live": True}),
                  (proto.TAG_EDGE_EVENTS, dict(edge, words=edge["words"][1500:])),
                  frames[2]]
    elif name == "routed.80mhz":
        lane = {"width": 0, "type": "Signal", "role": "Wire", "radix": "Binary"}
        ack = {"datalogger_id": 1, "applied_cfg_word": 0, "ok": True, "op": "edge_route",
               "route": "i2c", "emio_mux_sel": 17,
               "edge_channels": [dict(id=1, name="i2c_scl", **lane), dict(id=2, name="i2c_sda", **lane)]}
        frames = [frames[0], (proto.TAG_CONTROL_ACK, ack)] + frames[1:]
    wire = b"".join(proto.pack_frame(t, p) for t, p in frames)
    assert hashlib.sha256(wire).hexdigest() == d["wire_sha256"], f"{name}: the derived wire changed"
    return wire, json.loads((DATA / f"{name}.routewave.json").read_text())


def _write(tmp_path: Path, name: str, data) -> Path:
    p = tmp_path / name
    if isinstance(data, bytes):
        p.write_bytes(data)
    else:
        p.write_text(json.dumps(data))
    return p


def _exit(argv):
    """The CLI's exit status, or the exception it let escape: unreadable input
    must be exit 2 with an ERROR line, never a traceback (exit 1)."""
    try:
        return xc.main([str(a) for a in argv])
    except Exception as exc:  # noqa: BLE001 - the escape IS the defect under test
        return exc


def _run(tmp_path: Path, capsys, args) -> tuple:
    out = tmp_path / "verdict.json"
    rc = xc.main([str(a) for a in args] + ["--verdict-out", str(out)])
    return rc, json.loads(out.read_text()), capsys.readouterr().out


def test_board_session_edge_dump_routewave_matches_rec_oracle(tmp_path, capsys):
    """edge.bin of the Zybo and PolarFire sessions (DS-P2.211/212): RouteWave's
    edge count, readbacks and first/last ns per channel equal the drain records."""
    rec, _wire, summary, clk = _case("edge_4096.100mhz")
    rc, v, out = _run(tmp_path, capsys, [
        "--rec", _write(tmp_path, "e.rec", rec), "--sample-clk-hz", clk,
        "--routewave", _write(tmp_path, "rw.json", summary)])
    assert v["diffs"] == [], out
    assert rc == 0 and v["verdict"] == "PASS"
    assert v["channels_compared"] == [0, 1, 2, 3, 4, 5]
    # Hard-coded drain-record values (ROUTERTL-002): the 32094 S=1 readback
    # words are not edges, on either side.
    assert [(c["id"], c["edges"], c["first_edge_ns"], c["last_edge_ns"]) for c in v["oracle_channels"]] == [
        (0, 18619, 1810, 2814749767102670), (1, 18486, 370, 2814749767087680),
        (2, 18533, 240, 2814749767090840), (3, 18604, 280, 2814749767102850),
        (4, 18565, 3630, 2814749767102920), (5, 18459, 1540, 2814749767096680)], v["oracle_channels"]
    assert [(c["id"], c["edges"], c["first_edge_ns"], c["last_edge_ns"]) for c in v["routewave_channels"]] == [
        (c["id"], c["edges"], c["first_edge_ns"], c["last_edge_ns"]) for c in v["oracle_channels"]]


@pytest.mark.parametrize("name", ["rtl_edge_3000.80mhz", "rtl_edge_3000.33mhz"])
def test_rec_oracle_allows_under_one_cycle_where_a_cycle_is_not_whole_ns(name, tmp_path, capsys):
    """At 80 and 33 MHz the wire's whole-cycle sub-µs time is up to one cycle off
    the PL tick time; RouteWave's decode is within that, so the check passes."""
    rec, _wire, summary, clk = _case(name)
    rc, v, out = _run(tmp_path, capsys, [
        "--rec", _write(tmp_path, "e.rec", rec), "--sample-clk-hz", clk,
        "--routewave", _write(tmp_path, "rw.json", summary)])
    assert v["diffs"] == [], out
    assert rc == 0
    # One cycle rounded up: 12.5 -> 13 ns at 80 MHz, 30.3 -> 31 ns at 33 MHz.
    assert v["time_tolerance_ns"] == {"rtl_edge_3000.80mhz": 13, "rtl_edge_3000.33mhz": 31}[name]
    # The tolerance is used: at 0 ns the same summary has 7 (80 MHz) and
    # 8 (33 MHz) time differences against the PL tick times.
    exact = xc.compare(xc.summary_from_records(rec), summary, time_tolerance_ns=0)
    assert len(exact) == {"rtl_edge_3000.80mhz": 7, "rtl_edge_3000.33mhz": 8}[name], exact
    assert all("_edge_ns: oracle" in d for d in exact), exact


def test_rec_oracle_refuses_a_time_over_one_cycle_off(tmp_path, capsys):
    """The tolerance is one cycle (12.5 ns, 13 rounded up), not more. RouteWave's
    channel-1 first edge is 2 ns before the .rec; moved 16 ns later it is 14 ns
    after, just over one cycle, and fails."""
    rec, _wire, summary, clk = _case("rtl_edge_3000.80mhz")
    moved = copy.deepcopy(summary)
    assert moved["channels"][0]["id"] == 1
    assert moved["channels"][0]["first_edge_ns"] == 13194139546150
    moved["channels"][0]["first_edge_ns"] += 16
    rc, v, out = _run(tmp_path, capsys, [
        "--rec", _write(tmp_path, "e.rec", rec), "--sample-clk-hz", clk,
        "--routewave", _write(tmp_path, "rw.json", moved)])
    assert rc == 1, out
    assert any(d.startswith("DIFF channel 1 all.first_edge_ns") for d in v["diffs"]), v["diffs"]


def test_wire_oracle_places_each_word_by_its_frame_anchor():
    """The wire oracle follows the contract rule (nearest 65.536 ms window to the
    frame's anchor_ns), so on mixed_dump, whose channels step back in time inside
    a frame, it still equals the drain's exact PL times."""
    rec, wire, _summary, _clk = _case("mixed.100mhz")
    ours, truth = xc.summary_from_wire(wire), xc.summary_from_records(rec)
    assert xc.compare(truth, ours) == []
    assert ours["words_beyond_anchor_reach"] == 0


def test_the_mixed_wire_routewave_read_differs_only_in_the_time_of_one_annotation():
    """DS-P1.141 moved that one time. Putting the old one back gives the very bytes RouteWave 2.7.0 read, so its
    summary still describes the stream pinned here."""
    frames = list(msgpack.Unpacker(io.BytesIO(_case("mixed.100mhz")[1]), raw=False))
    (moved,) = [a for tag, body in frames if tag == proto.TAG_ANNOTATIONS
                for a in body["annotations"] if a["kind"] == "uart_unknown"]
    moved["ts_start"], moved["ts_end"] = 50_000_000, 50_000_000
    old = b"".join(proto.pack_frame(tag, body) for tag, body in frames)
    assert hashlib.sha256(old).hexdigest() == MANIFEST["cases"]["mixed.100mhz"]["routewave_read_wire_sha256"]


def test_routewave_window_misplacement_on_mixed_dump_is_reported(tmp_path, capsys):
    """RouteWave 2.7.0 places 700 mixed_dump words relative to the channel's
    previous word, one 65.536 ms window off; the check fails and says so."""
    rec, _wire, summary, clk = _case("mixed.100mhz")
    rc, v, out = _run(tmp_path, capsys, [
        "--rec", _write(tmp_path, "e.rec", rec), "--sample-clk-hz", clk,
        "--routewave", _write(tmp_path, "rw.json", summary)])
    assert rc == 1 and v["verdict"] == "FAIL"
    assert "DIFF routewave words_beyond_anchor_reach: 700, expected 0" in v["diffs"], v["diffs"]
    assert any(d.startswith("DIFF channel 1 all.last_edge_ns: oracle 2814749719283600 "
                            "routewave 2814749783883890") for d in v["diffs"]), v["diffs"]


def test_a_channel_only_routewave_shows_is_a_difference(tmp_path, capsys):
    rec, _wire, summary, clk = _case("edge_4096.100mhz")
    extra = copy.deepcopy(summary)
    ghost = copy.deepcopy(extra["channels"][0])
    ghost.update(id=9, name="edge_9")
    extra["channels"].append(ghost)
    rc, v, out = _run(tmp_path, capsys, [
        "--rec", _write(tmp_path, "e.rec", rec), "--sample-clk-hz", clk,
        "--routewave", _write(tmp_path, "rw.json", extra)])
    assert rc == 1, out
    assert any(d.startswith("DIFF channel 9: only RouteWave shows it") for d in v["diffs"]), v["diffs"]


def test_a_channel_routewave_lost_is_a_difference(tmp_path, capsys):
    rec, _wire, summary, clk = _case("edge_4096.100mhz")
    lost = copy.deepcopy(summary)
    lost["channels"] = [c for c in lost["channels"] if c["id"] != 4]
    lost["edges"] -= next(c["edges"] for c in summary["channels"] if c["id"] == 4)
    rc, v, out = _run(tmp_path, capsys, [
        "--rec", _write(tmp_path, "e.rec", rec), "--sample-clk-hz", clk,
        "--routewave", _write(tmp_path, "rw.json", lost)])
    assert rc == 1, out
    assert any(d.startswith("DIFF channel 4: absent from RouteWave") for d in v["diffs"]), v["diffs"]


def _shift(summary, dev, field, by):
    moved = copy.deepcopy(summary)
    c = next(c for c in moved["channels"] if c["id"] == dev)
    c[field] += by
    return moved


def test_wire_oracle_allows_1ns_only_on_an_exact_half_ns_time(tmp_path, capsys):
    """At 80 MHz an odd ext is a time ending in .5 ns: RouteWave rounds it up,
    decode_edge_word to even. Channel 6's last edge is such a time and differs
    by 1 ns; the CLI passes and names that one allowance, nothing else."""
    _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
    rc, v, out = _run(tmp_path, capsys, [
        "--wire", _write(tmp_path, "e.wire", wire),
        "--routewave", _write(tmp_path, "rw.json", summary)])
    assert v["diffs"] == [], out
    assert rc == 0 and v["time_tolerance_ns"] == 0
    assert v["half_ns_ties_allowed"] == [
        "channel 6 all.last_edge_ns: oracle 13194147593962 routewave 13194147593963, "
        "exact time ends in .5 ns"], v["half_ns_ties_allowed"]
    # The tie is real: without the tie rule that one field differs by 1 ns.
    strict = xc.compare(xc.summary_from_wire(wire), summary, half_ns_ties=False)
    assert strict == ["DIFF channel 6 all.last_edge_ns: oracle 13194147593962 "
                      "routewave 13194147593963"], strict


@pytest.mark.parametrize("name, dev, field, value", [
    # 80 MHz, a time that is a whole ns (ext even): no allowance.
    ("rtl_edge_3000.80mhz", 1, "first_edge_ns", 13194139546150),
    # 80 MHz, the .5 ns tie moved one ns further: 2 ns off the decode.
    ("rtl_edge_3000.80mhz", 6, "last_edge_ns", 13194147593963),
    # 33 MHz: no ext gives a .5 ns time, so 1 ns is a difference (review case).
    ("rtl_edge_3000.33mhz", 1, "first_edge_ns", 32985348865394),
    # 100 MHz: a cycle is 10 ns, every time exact.
    ("edge_4096.100mhz", 0, "first_edge_ns", 1810),
])
def test_wire_oracle_refuses_1ns_where_the_time_is_not_a_half_ns_tie(
        name, dev, field, value, tmp_path, capsys):
    _rec, wire, summary, clk = _case(name)
    c = next(c for c in summary["channels"] if c["id"] == dev)
    assert c[field] == value
    rc, v, out = _run(tmp_path, capsys, [
        "--wire", _write(tmp_path, "e.wire", wire),
        "--routewave", _write(tmp_path, "rw.json", _shift(summary, dev, field, 1))])
    assert rc == 1, out
    assert v["diffs"] == [f"DIFF channel {dev} all.{field}: oracle "
                          f"{value - (1 if (name, dev) == ('rtl_edge_3000.80mhz', 6) else 0)} "
                          f"routewave {value + 1}"], v["diffs"]
    assert xc.default_time_tolerance_ns("wire", clk) == 0


def test_a_wire_cut_inside_its_last_frame_is_unreadable(tmp_path, capsys):
    """A wire whose last frame is cut off is refused (exit 2), not decoded
    without that frame; the same frame whole is one more edge (exit 1)."""
    _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
    frame = proto.pack_frame(proto.TAG_EDGE_EVENTS, {
        "seq": 1, "clk_mhz": 80, "anchor_ns": 13194147616000,
        "words": [(1 << 27) | (((13194147617 % 65536) & 0xFFFF) << 8)]})
    rw = _write(tmp_path, "rw.json", summary)
    rc = xc.main(["--wire", str(_write(tmp_path, "cut.wire", wire + frame[:-2])),
                  "--routewave", str(rw)])
    err = capsys.readouterr().err
    assert rc == 2, err
    assert "wire ends inside a frame: " in err, err
    rc, v, out = _run(tmp_path, capsys, [
        "--wire", _write(tmp_path, "whole.wire", wire + frame), "--routewave", rw])
    assert rc == 1, out
    assert "DIFF channel 1 all.edges: oracle 1078 routewave 1077" in v["diffs"], v["diffs"]


SYNC_SPLIT_AFTER = [(1, 540, 13194143532163, 13194147616325), (2, 560, 13194143656350, 13194147633975),
                    (3, 41, 13194143372250, 13194147457900), (6, 16, 13194143620138, 13194147593963)]
# The oracle's after-SYNC values: channel 1's first and channel 6's last edge
# are .5 ns times, rounded to even here and up by RouteWave.
SYNC_SPLIT_AFTER_ORACLE = [(1, 540, 13194143532162, 13194147616325), SYNC_SPLIT_AFTER[1],
                           SYNC_SPLIT_AFTER[2], (6, 16, 13194143620138, 13194147593962)]
SYNC_SPLIT_BEFORE = [(1, 537, 13194139546150, 13194143524238), (2, 559, 13194139534138, 13194143653825),
                     (3, 62, 13194139549788, 13194143370138), (6, 9, 13194140233775, 13194143492225)]


@pytest.mark.parametrize("part, oracle, routewave, ties", [
    ("after_sync", SYNC_SPLIT_AFTER_ORACLE, SYNC_SPLIT_AFTER, 2),
    ("before_sync", SYNC_SPLIT_BEFORE, SYNC_SPLIT_BEFORE, 0)])
def test_part_compares_only_the_asked_side_of_the_sync(part, oracle, routewave, ties, tmp_path, capsys):
    """A wire with edges on both sides of its SYNC: the CLI compares the side
    --part names, on the values of that side only."""
    wire, summary = _derived("sync_split.80mhz")
    rc, v, out = _run(tmp_path, capsys, [
        "--wire", _write(tmp_path, "s.wire", wire),
        "--routewave", _write(tmp_path, "rw.json", summary), "--part", part])
    assert v["diffs"] == [], out
    assert rc == 0 and v["part"] == part
    for side, expected in (("oracle_channels", oracle), ("routewave_channels", routewave)):
        got = [(c["id"], c["edges"], c["first_edge_ns"], c["last_edge_ns"]) for c in v[side]]
        assert got == expected, (side, got)
    assert len(v["half_ns_ties_allowed"]) == ties, v["half_ns_ties_allowed"]


def test_part_after_sync_ignores_a_difference_before_the_sync(tmp_path, capsys):
    """A difference that lies only before the SYNC fails --part all and
    before_sync and passes --part after_sync."""
    wire, summary = _derived("sync_split.80mhz")
    moved = copy.deepcopy(summary)
    c3 = next(c for c in moved["channels"] if c["id"] == 3)
    c3["edges"] -= 1
    c3["before_sync"]["edges"] -= 1
    moved["edges"] -= 1
    w, rw = _write(tmp_path, "s.wire", wire), _write(tmp_path, "rw.json", moved)
    verdicts = {}
    for part in ("all", "before_sync", "after_sync"):
        rc, v, out = _run(tmp_path, capsys, ["--wire", w, "--routewave", rw, "--part", part])
        verdicts[part] = (rc, v["diffs"])
    assert verdicts["after_sync"] == (0, []), verdicts
    assert verdicts["before_sync"] == (1, ["DIFF channel 3 before_sync.edges: oracle 62 routewave 61"]), verdicts
    assert verdicts["all"] == (1, ["DIFF channel 3 all.edges: oracle 103 routewave 102",
                                   "DIFF total edges: oracle 2324 routewave 2323"]), verdicts


def test_control_ack_route_renames_the_lanes_in_the_oracle(tmp_path, capsys):
    """After a CONTROL_ACK edge_route, lanes 1 and 2 are i2c_scl and i2c_sda.
    RouteWave 2.7.0, given that ack on its own wire, shows those names; the
    oracle names them so too and the check passes."""
    wire, summary = _derived("routed.80mhz")
    rc, v, out = _run(tmp_path, capsys, [
        "--wire", _write(tmp_path, "r.wire", wire),
        "--routewave", _write(tmp_path, "rw.json", summary)])
    assert v["diffs"] == [], out
    assert rc == 0
    assert [(c["id"], c["name"]) for c in v["oracle_channels"]] == [
        (1, "i2c_scl"), (2, "i2c_sda"), (3, "pmod_jb4"), (6, "pmod_jb5")]


def test_a_viewer_showing_helo_names_after_a_route_is_a_difference(tmp_path, capsys):
    """The same routed wire against a RouteWave summary that kept the HELO
    names (RouteWave on the un-routed wire): two name differences, nothing else."""
    wire, _routed = _derived("routed.80mhz")
    _rec, _w, plain, _clk = _case("rtl_edge_3000.80mhz")
    rc, v, out = _run(tmp_path, capsys, [
        "--wire", _write(tmp_path, "r.wire", wire),
        "--routewave", _write(tmp_path, "rw.json", plain)])
    assert rc == 1, out
    assert v["diffs"] == ["DIFF channel 1 name: oracle 'i2c_scl' routewave 'pmod_jb2'",
                          "DIFF channel 2 name: oracle 'i2c_sda' routewave 'pmod_jb3'"], v["diffs"]


def test_zybo_leg1_routewave_shows_helo_names_for_the_routed_i2c_lanes(tmp_path, capsys):
    """Zybo leg 1 (2026-11-05): the host consumer's live capture holds the
    CONTROL_ACK of its edge_route i2c; RouteWave, a second consumer, never got
    that ack and kept pmod_jb2/pmod_jb3. Edges and times after the SYNC agree;
    the names do not (README finding 3), and the summary names no build."""
    capture = json.loads(gzip.decompress((LEG1 / "live.json.gz").read_bytes()))
    rc, v, out = _run(tmp_path, capsys, [
        "--capture", _write(tmp_path, "live.json", capture),
        "--routewave", LEG1 / "zybo.summary.json", "--part", "after_sync", "--require-build"])
    assert rc == 1, out
    assert v["diffs"] == ["DIFF channel 1 name: oracle 'i2c_scl' routewave 'pmod_jb2'",
                          "DIFF channel 2 name: oracle 'i2c_sda' routewave 'pmod_jb3'",
                          "DIFF routewave build: the summary names no RouteWave version"], v["diffs"]
    assert "routewave build: NOT RECORDED" in out, out
    assert [(c["id"], c["edges"], c["first_edge_ns"], c["last_edge_ns"]) for c in v["oracle_channels"]] == [
        (1, 4057, 557921930060, 564404279540), (2, 1611, 557927090000, 564404281220)]
    ours = xc.summary_from_capture(capture)
    assert ours["saw_sync"] is True
    assert [c["before_sync"]["edges"] for c in ours["channels"]] == [0, 0]


def test_a_wire_ending_in_one_frame_header_byte_is_unreadable(tmp_path, capsys):
    """A whole recording followed by only the 0x92 array header of another
    EDGE_EVENTS frame is cut inside a frame: refused (exit 2), never a PASS."""
    _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
    frame = proto.pack_frame(proto.TAG_EDGE_EVENTS, {
        "seq": 1, "clk_mhz": 80, "anchor_ns": 13194147616000,
        "words": [(1 << 27) | (((13194147617 % 65536) & 0xFFFF) << 8)]})
    assert frame[:1] == b"\x92"
    rc = xc.main(["--wire", str(_write(tmp_path, "cut.wire", wire + frame[:1])),
                  "--routewave", str(_write(tmp_path, "rw.json", summary))])
    err = capsys.readouterr().err
    assert rc == 2, err
    assert f"wire ends inside a frame: 1 byte(s) after the last whole frame (byte {len(wire)} " in err, err


def test_wire_half_ns_time_allows_only_its_two_neighbours(tmp_path, capsys):
    """Channel 6's last edge is exactly 13194147593962.5 ns. Its two rounded
    times, ...962 and ...963, pass; ...961 is 1 ns from the even-rounded
    oracle but 1.5 ns from the exact time, and fails (DS-P2.404)."""
    _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
    w = _write(tmp_path, "e.wire", wire)
    c6 = next(c for c in summary["channels"] if c["id"] == 6)
    assert c6["last_edge_ns"] == 13194147593963
    got = {}
    for value in (13194147593961, 13194147593962, 13194147593963):
        rc, v, out = _run(tmp_path, capsys, [
            "--wire", w, "--routewave",
            _write(tmp_path, "rw.json", _shift(summary, 6, "last_edge_ns", value - 13194147593963))])
        got[value] = (rc, v["diffs"])
    assert got == {
        13194147593961: (1, ["DIFF channel 6 all.last_edge_ns: oracle 13194147593962 "
                             "routewave 13194147593961"]),
        13194147593962: (0, []),
        13194147593963: (0, [])}, got


@pytest.mark.parametrize("part", ["after_sync", "before_sync"])
def test_rec_oracle_refuses_a_part_of_the_sync(part, tmp_path, capsys):
    """A .rec has no SYNC boundary, so --rec with --part other than all is
    refused (exit 2, saying why), never a comparison of an empty slice."""
    rec, _wire, summary, clk = _case("edge_4096.100mhz")
    out = tmp_path / "verdict.json"
    rc = xc.main(["--rec", str(_write(tmp_path, "e.rec", rec)), "--sample-clk-hz", str(clk),
                  "--routewave", str(_write(tmp_path, "rw.json", summary)),
                  "--part", part, "--verdict-out", str(out)])
    err = capsys.readouterr().err
    assert rc == 2, err
    assert f"--part {part} needs a SYNC boundary; a .rec has none" in err, err
    assert not out.exists()


def test_a_routewave_only_channel_with_no_edges_is_a_difference(tmp_path, capsys):
    """A channel only RouteWave shows fails the two-way check even with zero
    edges and zero readbacks, and is not listed as compared."""
    rec, _wire, summary, clk = _case("edge_4096.100mhz")
    extra = copy.deepcopy(summary)
    ghost = copy.deepcopy(extra["channels"][0])
    ghost.update(id=9, name="edge_9", edges=0, readbacks=0, first_edge_ns=None, last_edge_ns=None)
    for side in ("before_sync", "after_sync"):
        ghost[side] = {"edges": 0, "first_edge_ns": None, "last_edge_ns": None}
    extra["channels"].append(ghost)
    rc, v, out = _run(tmp_path, capsys, [
        "--rec", _write(tmp_path, "e.rec", rec), "--sample-clk-hz", clk,
        "--routewave", _write(tmp_path, "rw.json", extra)])
    assert rc == 1 and v["verdict"] == "FAIL", out
    assert v["diffs"] == ["DIFF channel 9: only RouteWave shows it (0 edge(s), 0 readback(s))"], v["diffs"]
    assert v["channels_compared"] == [0, 1, 2, 3, 4, 5], v["channels_compared"]
    assert v["channels_only_routewave"] == [9], v


def test_a_duplicate_routewave_channel_id_is_a_difference(tmp_path, capsys):
    """Two entries with one channel id are a DIFF, and each entry is compared:
    a second, correct copy of channel 1 must not hide the first one's 100 ns
    error (landing review 2026-11-26)."""
    _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
    original = copy.deepcopy(next(c for c in summary["channels"] if c["id"] == 1))
    moved = _shift(summary, 1, "first_edge_ns", 100)
    w = _write(tmp_path, "e.wire", wire)
    rc, v, out = _run(tmp_path, capsys, ["--wire", w, "--routewave", _write(tmp_path, "rw.json", moved)])
    assert rc == 1 and v["diffs"] == ["DIFF channel 1 all.first_edge_ns: oracle 13194139546150 "
                                      "routewave 13194139546250"], v["diffs"]
    moved["channels"].append(original)
    rc, v, out = _run(tmp_path, capsys, ["--wire", w, "--routewave", _write(tmp_path, "rw.json", moved)])
    assert rc == 1 and v["verdict"] == "FAIL", out
    assert v["diffs"] == ["DIFF channel 1: RouteWave lists it 2 times",
                          "DIFF channel 1 all.first_edge_ns: oracle 13194139546150 "
                          "routewave 13194139546250"], v["diffs"]
    # Two identical copies are still a DIFF.
    twice = copy.deepcopy(summary)
    twice["channels"].append(copy.deepcopy(original))
    rc, v, out = _run(tmp_path, capsys, ["--wire", w, "--routewave", _write(tmp_path, "rw.json", twice)])
    assert (rc, v["diffs"]) == (1, ["DIFF channel 1: RouteWave lists it 2 times"]), out


@pytest.mark.parametrize("src", ["wire", "rec"])
def test_a_fractional_routewave_time_is_a_difference(src, tmp_path, capsys):
    """RouteWave writes whole ns. 13194139546150.75 is not one: a DIFF at
    tolerance 0 (wire) and also inside the 13 ns rec tolerance, never
    truncated to 13194139546150 (landing review 2026-11-26)."""
    rec, wire, summary, clk = _case("rtl_edge_3000.80mhz")
    frac = _shift(summary, 1, "first_edge_ns", 0.75)
    assert next(c for c in frac["channels"] if c["id"] == 1)["first_edge_ns"] == 13194139546150.75
    oracle = (["--wire", _write(tmp_path, "e.wire", wire)] if src == "wire"
              else ["--rec", _write(tmp_path, "e.rec", rec), "--sample-clk-hz", clk])
    rc, v, out = _run(tmp_path, capsys, oracle + ["--routewave", _write(tmp_path, "rw.json", frac)])
    want = {"wire": "DIFF channel 1 all.first_edge_ns: oracle 13194139546150 routewave "
                    "13194139546150.75 (not a whole ns)",
            "rec": "DIFF channel 1 all.first_edge_ns: oracle 13194139546152 routewave "
                   "13194139546150.75 (not a whole ns) (tolerance 13 ns)"}[src]
    assert rc == 1 and v["diffs"] == [want], v["diffs"]


def test_a_fractional_routewave_edge_count_is_a_difference(tmp_path, capsys):
    """A count is a whole number too: 1077.0 edges is not RouteWave's output."""
    _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
    frac = copy.deepcopy(summary)
    next(c for c in frac["channels"] if c["id"] == 1)["edges"] = 1077.0
    rc, v, out = _run(tmp_path, capsys, ["--wire", _write(tmp_path, "e.wire", wire),
                                         "--routewave", _write(tmp_path, "rw.json", frac)])
    assert rc == 1 and v["diffs"] == ["DIFF channel 1 all.edges: oracle 1077 routewave 1077.0"], v["diffs"]


@pytest.mark.parametrize("part", ["after_sync", "before_sync", "all"])
def test_a_routewave_summary_that_saw_no_sync_differs_from_a_wire_with_one(part, tmp_path, capsys):
    """sync_split's wire carries a SYNC. A RouteWave summary saying
    saw_sync false contradicts it: a DIFF for every --part, not a PASS on
    the oracle's SYNC boundary alone (landing review 2026-11-26)."""
    wire, summary = _derived("sync_split.80mhz")
    assert summary["saw_sync"] is True
    nosync = dict(copy.deepcopy(summary), saw_sync=False)
    rc, v, out = _run(tmp_path, capsys, [
        "--wire", _write(tmp_path, "s.wire", wire),
        "--routewave", _write(tmp_path, "rw.json", nosync), "--part", part])
    assert rc == 1 and v["verdict"] == "FAIL", out
    assert v["diffs"] == ["DIFF routewave saw_sync: False, oracle True"], v["diffs"]


def test_a_routewave_summary_that_saw_a_sync_differs_from_a_wire_without_one(tmp_path, capsys):
    _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
    rc, v, out = _run(tmp_path, capsys, [
        "--wire", _write(tmp_path, "e.wire", wire),
        "--routewave", _write(tmp_path, "rw.json", dict(copy.deepcopy(summary), saw_sync=True))])
    assert rc == 1 and v["diffs"] == ["DIFF routewave saw_sync: True, oracle False"], v["diffs"]


@pytest.mark.parametrize("text", [
    "[]", '"summary"', "{}", '{"channels": {}}', '{"channels": [1]}',
    '{"channels": [{"id": [1]}]}', '{"channels": [{"name": "edge_0"}]}', "{not json"])
def test_an_unreadable_routewave_summary_exits_2(text, tmp_path, capsys):
    """A summary that is not a JSON object with a list of channel objects is
    unreadable input: exit 2 and an ERROR line, no verdict, no traceback
    (landing review 2026-11-26: ``[]`` raised AttributeError, exit 1)."""
    rec, _wire, _summary, clk = _case("edge_4096.100mhz")
    rw = tmp_path / "rw.json"
    rw.write_text(text)
    out = tmp_path / "verdict.json"
    rc = _exit(["--rec", _write(tmp_path, "e.rec", rec), "--sample-clk-hz", clk,
                "--routewave", rw, "--verdict-out", out])
    err = capsys.readouterr().err
    assert rc == 2, err
    assert err.startswith("ERROR: "), err
    assert not out.exists()


@pytest.mark.parametrize("text", ["[]", '{"helo": {}}', '{"captured": 5}'])
def test_an_unreadable_capture_exits_2(text, tmp_path, capsys):
    _rec, _wire, summary, _clk = _case("edge_4096.100mhz")
    cap = tmp_path / "live.json"
    cap.write_text(text)
    rc = _exit(["--capture", cap, "--sample-clk-hz", "100000000",
                "--routewave", _write(tmp_path, "rw.json", summary)])
    err = capsys.readouterr().err
    assert rc == 2, err
    assert err.startswith("ERROR: "), err


@pytest.mark.parametrize("args, why", [
    (["--sample-clk-hz", "-1"], "--sample-clk-hz must be positive, got -1"),
    (["--sample-clk-hz", "0"], "--sample-clk-hz must be positive, got 0"),
    (["--sample-clk-hz", "-1", "--time-tolerance-ns", "10"], "--sample-clk-hz must be positive, got -1"),
    (["--time-tolerance-ns", "-1"], "--time-tolerance-ns must not be negative, got -1"),
])
def test_a_bad_clock_or_tolerance_is_refused(args, why, tmp_path, capsys):
    """A non-positive clock is refused (exit 2) with a reason, never an
    uncaught ValueError (landing review 2026-11-26: -1 exited 1), and 0 is
    not silently replaced by the summary's clock."""
    rec, _wire, summary, _clk = _case("edge_4096.100mhz")
    out = tmp_path / "verdict.json"
    rc = _exit(["--rec", _write(tmp_path, "e.rec", rec),
                "--routewave", _write(tmp_path, "rw.json", summary),
                "--verdict-out", out] + args)
    err = capsys.readouterr().err
    assert rc == 2, err
    assert err == f"ERROR: {why}\n", err
    assert not out.exists()


def test_a_bad_clock_in_the_summary_is_refused(tmp_path, capsys):
    """Without --sample-clk-hz the clock comes from the summary; a negative one
    there is refused the same way, inside the CLI's error handling."""
    rec, _wire, summary, _clk = _case("edge_4096.100mhz")
    rc = _exit(["--rec", _write(tmp_path, "e.rec", rec), "--routewave",
                _write(tmp_path, "rw.json", dict(summary, sample_clk_hz=-1))])
    err = capsys.readouterr().err
    assert rc == 2, err
    assert err == "ERROR: sample_clk_hz must be positive, got -1\n", err


# ---------------------------------------------------------------------------
# DS-P2.433: a test for each state of the checker's state table that had
# none (DS-P2.214 split proposal, "Audit: checker states"). Each docstring
# names its state number.


def _frames(wire: bytes) -> list:
    unpacker = msgpack.Unpacker(raw=False, strict_map_key=False)
    unpacker.feed(wire)
    return [(int(t), p) for t, p in unpacker]


def _pack(frames) -> bytes:
    return b"".join(proto.pack_frame(t, p) for t, p in frames)


def _edit_frames(wire: bytes, tag: int, edit) -> bytes:
    """*wire* with every *tag* frame's payload replaced by ``edit(copy)``."""
    out = []
    for t, p in _frames(wire):
        if t == tag:
            p = edit(copy.deepcopy(p))
        out.append((t, p))
    return _pack(out)


def _without(d: dict, *keys) -> dict:
    return {k: v for k, v in d.items() if k not in keys}


def _refused(argv, capsys) -> tuple:
    """``(exit status or escaped exception, stderr)`` of the CLI."""
    rc = _exit(argv)
    return rc, capsys.readouterr().err


def _rec_80_wire_80(tmp_path, summary_edit=None):
    _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
    summary = copy.deepcopy(summary)
    if summary_edit:
        summary = summary_edit(summary)
    return _write(tmp_path, "e.wire", wire), _write(tmp_path, "rw.json", summary)


# --- clock rule (routewave_crosscheck module docstring) ----------------------

_HELO_M1 = "helo_minus_1"


@pytest.mark.parametrize("oracle, extra, summary_clk, why", [
    # The audit's three reproductions (summary clock -1, exit 0 PASS before).
    ("rec", ["--sample-clk-hz", "100000000"], -1,
     "RouteWave summary sample_clk_hz must be positive, got -1"),
    ("rec", ["--time-tolerance-ns", "10"], -1,
     "RouteWave summary sample_clk_hz must be positive, got -1"),
    ("wire", [], -1, "RouteWave summary sample_clk_hz must be positive, got -1"),
    ("rec", ["--sample-clk-hz", "100000000"], 0,
     "RouteWave summary sample_clk_hz must be positive, got 0"),
    # A HELO clock that does not set the tolerance (--sample-clk-hz does).
    (_HELO_M1, ["--sample-clk-hz", "80000000"], 80000000,
     "HELO sample_clk_hz must be positive, got -1"),
], ids=["summary-1-flag", "summary-1-tolerance", "summary-1-helo", "summary0-flag", "helo-1-flag"])
def test_a_bad_clock_that_does_not_set_the_tolerance_is_refused(
        oracle, extra, summary_clk, why, tmp_path, capsys):
    """State 4: a clock that is not above 0 is refused (exit 2, an ERROR line
    naming it) also when another input sets the tolerance."""
    if oracle == "rec":
        rec, _wire, summary, _clk = _case("edge_4096.100mhz")
        src = ["--rec", _write(tmp_path, "e.rec", rec)]
    else:
        _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
        if oracle == _HELO_M1:
            wire = _edit_frames(wire, proto.TAG_HELO, lambda p: dict(p, sample_clk_hz=-1))
        src = ["--wire", _write(tmp_path, "e.wire", wire)]
    out = tmp_path / "verdict.json"
    rc, err = _refused(src + extra + ["--verdict-out", out, "--routewave",
                                      _write(tmp_path, "rw.json", dict(summary, sample_clk_hz=summary_clk))],
                       capsys)
    assert (rc, err) == (2, f"ERROR: {why}\n"), (rc, err)
    assert not out.exists()


@pytest.mark.parametrize("where, extra, why", [
    # The audit's reproduction: OverflowError escaped main (exit 1).
    ("summary:1e999", [], "RouteWave summary sample_clk_hz is not finite: inf"),
    ("summary:1e999", ["--sample-clk-hz", "100000000"],
     "RouteWave summary sample_clk_hz is not finite: inf"),
    ("summary:NaN", ["--sample-clk-hz", "100000000"],
     "RouteWave summary sample_clk_hz is not finite: nan"),
    ("helo", [], "HELO sample_clk_hz is not finite: inf"),
    ("frame", [], "EDGE_EVENTS clk_mhz is not finite: inf"),
], ids=["summary-inf-tolerance", "summary-inf-flag", "summary-nan-flag", "helo-inf", "frame-inf"])
def test_a_clock_that_is_not_finite_is_refused(where, extra, why, tmp_path, capsys):
    """State 5: a non-finite clock is refused by name (exit 2), never a
    traceback, wherever it is stated."""
    if where.startswith("summary:"):
        rec, _wire, summary, _clk = _case("edge_4096.100mhz")
        text = json.dumps(dict(summary, sample_clk_hz="@CLK@")).replace('"@CLK@"', where[8:])
        rw = tmp_path / "rw.json"
        rw.write_text(text)
        argv = ["--rec", _write(tmp_path, "e.rec", rec), "--routewave", rw] + extra
    else:
        _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
        tag, key = (proto.TAG_HELO, "sample_clk_hz") if where == "helo" else (proto.TAG_EDGE_EVENTS, "clk_mhz")
        wire = _edit_frames(wire, tag, lambda p: dict(p, **{key: float("inf")}))
        argv = ["--wire", _write(tmp_path, "e.wire", wire),
                "--routewave", _write(tmp_path, "rw.json", summary)] + extra
    rc, err = _refused(argv, capsys)
    assert (rc, err) == (2, f"ERROR: {why}\n"), (rc, err)


@pytest.mark.parametrize("where, value, why", [
    # The audit's reproductions: each PASSed (true as a 1 Hz clock, 1000 ns).
    ("summary", True, "RouteWave summary sample_clk_hz is not a whole number of Hz (a JSON integer): True"),
    ("summary", "100000000",
     "RouteWave summary sample_clk_hz is not a whole number of Hz (a JSON integer): '100000000'"),
    ("summary", 1.5e8,
     "RouteWave summary sample_clk_hz is not a whole number of Hz (a JSON integer): 150000000.0"),
    ("summary", 100000000.0,
     "RouteWave summary sample_clk_hz is not a whole number of Hz (a JSON integer): 100000000.0"),
    ("helo", True, "HELO sample_clk_hz is not a whole number of Hz (a JSON integer): True"),
    ("frame", 80.0, "EDGE_EVENTS clk_mhz is not a whole number of MHz (a JSON integer): 80.0"),
    ("frame", "80", "EDGE_EVENTS clk_mhz is not a whole number of MHz (a JSON integer): '80'"),
], ids=["summary-true", "summary-string", "summary-float", "summary-integral-float", "helo-true",
        "frame-float", "frame-string"])
def test_a_clock_that_is_not_a_json_integer_is_refused(where, value, why, tmp_path, capsys):
    """State 6: a clock that is a bool, a string or a float is refused
    (exit 2), never read as a number."""
    if where == "summary":
        rec, _wire, summary, _clk = _case("edge_4096.100mhz")
        argv = ["--rec", _write(tmp_path, "e.rec", rec),
                "--routewave", _write(tmp_path, "rw.json", dict(summary, sample_clk_hz=value))]
    else:
        _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
        tag, key = (proto.TAG_HELO, "sample_clk_hz") if where == "helo" else (proto.TAG_EDGE_EVENTS, "clk_mhz")
        wire = _edit_frames(wire, tag, lambda p: dict(p, **{key: value}))
        argv = ["--wire", _write(tmp_path, "e.wire", wire),
                "--routewave", _write(tmp_path, "rw.json", summary)]
    rc, err = _refused(argv, capsys)
    assert (rc, err) == (2, f"ERROR: {why}\n"), (rc, err)


@pytest.mark.parametrize("oracle, extra, summary_clk, frame_mhz, why", [
    # The audit's reproductions (both PASSed: the clocks were never compared).
    ("wire", [], 100000000, None,
     "clocks disagree: HELO sample_clk_hz 80000000, RouteWave summary sample_clk_hz 100000000"),
    ("rec", ["--sample-clk-hz", "80000000"], 100000000, None,
     "clocks disagree: --sample-clk-hz 80000000, RouteWave summary sample_clk_hz 100000000"),
    ("wire", ["--sample-clk-hz", "100000000"], 80000000, None,
     "clocks disagree: --sample-clk-hz 100000000, HELO sample_clk_hz 80000000"),
    ("wire", [], 80000000, 100,
     "clocks disagree: HELO sample_clk_hz 80000000 (80 MHz), EDGE_EVENTS clk_mhz 100"),
], ids=["helo-summary", "flag-summary", "flag-helo", "helo-frame"])
def test_clocks_that_disagree_are_refused(oracle, extra, summary_clk, frame_mhz, why, tmp_path, capsys):
    """State 7: two valid clocks that disagree are a refusal (exit 2, both
    values named), not a DIFF: no time comparison means anything then."""
    rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
    if frame_mhz is not None:
        wire = _edit_frames(wire, proto.TAG_EDGE_EVENTS, lambda p: dict(p, clk_mhz=frame_mhz))
    src = (["--rec", _write(tmp_path, "e.rec", rec)] if oracle == "rec"
           else ["--wire", _write(tmp_path, "e.wire", wire)])
    out = tmp_path / "verdict.json"
    rc, err = _refused(src + extra + ["--verdict-out", out, "--routewave",
                                      _write(tmp_path, "rw.json", dict(summary, sample_clk_hz=summary_clk))],
                       capsys)
    assert (rc, err) == (2, f"ERROR: {why}\n"), (rc, err)
    assert not out.exists()


@pytest.mark.parametrize("name, edit, why", [
    ("edge_4096.100mhz", lambda p: _without(p, "clk_mhz"),
     "EDGE_EVENTS frame has words but no clk_mhz: its ext cycles cannot be placed without the frame clock"),
    ("edge_4096.100mhz", lambda p: dict(p, clk_mhz=0), "EDGE_EVENTS clk_mhz must be positive, got 0"),
    ("rtl_edge_3000.80mhz", lambda p: _without(p, "clk_mhz"),
     "EDGE_EVENTS frame has words but no clk_mhz: its ext cycles cannot be placed without the frame clock"),
], ids=["100mhz-absent", "100mhz-zero", "80mhz-absent"])
def test_an_edge_frame_without_a_clock_is_refused(name, edit, why, tmp_path, capsys):
    """State 8: an EDGE_EVENTS frame whose clk_mhz is absent or 0 is refused
    (exit 2); the oracle never decodes it at a default 100 MHz, which passes
    by luck at 100 MHz and is wrong at 80 MHz."""
    _rec, wire, summary, _clk = _case(name)
    rc, err = _refused(["--wire", _write(tmp_path, "e.wire", _edit_frames(wire, proto.TAG_EDGE_EVENTS, edit)),
                        "--routewave", _write(tmp_path, "rw.json", summary)], capsys)
    assert (rc, err) == (2, f"ERROR: {why}\n"), (rc, err)


@pytest.mark.parametrize("oracle", ["rec", "wire"])
def test_no_clock_and_no_tolerance_is_refused(oracle, tmp_path, capsys):
    """State 9: no clock anywhere and no --time-tolerance-ns: exit 2, never
    a tolerance from an assumed clock."""
    rec, wire, summary, _clk = _case("edge_4096.100mhz")
    if oracle == "rec":
        src = ["--rec", _write(tmp_path, "e.rec", rec)]
    else:
        src = ["--wire", _write(tmp_path, "e.wire",
                                _edit_frames(wire, proto.TAG_HELO, lambda p: _without(p, "sample_clk_hz")))]
    rc, err = _refused(src + ["--routewave", _write(tmp_path, "rw.json", _without(summary, "sample_clk_hz"))],
                       capsys)
    assert (rc, err) == (2, "ERROR: no sample clock: pass --sample-clk-hz\n"), (rc, err)


# --- unreadable input ---------------------------------------------------------

@pytest.mark.parametrize("missing", ["routewave", "rec", "wire", "capture"])
def test_a_missing_input_file_exits_2(missing, tmp_path, capsys):
    """State 11: a summary or oracle file that does not exist is exit 2 with
    an ERROR line naming it, never a traceback."""
    rec, _wire, summary, clk = _case("edge_4096.100mhz")
    gone = tmp_path / "no_such_file"
    rw = gone if missing == "routewave" else _write(tmp_path, "rw.json", summary)
    src = {"routewave": ["--rec", _write(tmp_path, "e.rec", rec)]}.get(missing, [f"--{missing}", gone])
    rc, err = _refused(src + ["--routewave", rw, "--sample-clk-hz", clk], capsys)
    assert rc == 2 and err.startswith("ERROR: [Errno 2] No such file or directory: "), (rc, err)
    assert str(gone) in err, err


@pytest.mark.parametrize("obj, shown", [([7, 5], "[7, 5]"), ([0], "[0]"), (5, "5")],
                         ids=["payload-not-a-map", "no-payload", "not-a-list"])
def test_a_wire_object_that_is_not_a_frame_is_unreadable(obj, shown, tmp_path, capsys):
    """State 15: a msgpack object on the wire that is not [tag, payload] is
    exit 2, not a crash and not a skipped frame."""
    w, rw = _rec_80_wire_80(tmp_path)
    w.write_bytes(w.read_bytes() + msgpack.packb(obj))
    rc, err = _refused(["--wire", w, "--routewave", rw], capsys)
    assert (rc, err) == (2, f"ERROR: not a wave_stream_v1 frame: {shown}\n"), (rc, err)


def _before_eof(wire: bytes, frame) -> bytes:
    frames = _frames(wire)
    assert frames[-1][0] == proto.TAG_EOF
    return _pack(frames[:-1] + [frame, frames[-1]])


def test_an_edge_frame_with_a_packed_batch_is_unreadable(tmp_path, capsys):
    """State 16: this oracle does not decode the packed batch form, so a
    frame carrying one is refused (exit 2), never skipped (an under-count
    that would still PASS against a summary that skipped it too)."""
    w, rw = _rec_80_wire_80(tmp_path)
    w.write_bytes(_before_eof(w.read_bytes(), (proto.TAG_EDGE_EVENTS, {
        "seq": 1, "clk_mhz": 80, "anchor_ns": 13194147616000, "batch": b"\x01\x02\x03\x04"})))
    rc, err = _refused(["--wire", w, "--routewave", rw], capsys)
    assert (rc, err) == (2, "ERROR: EDGE_EVENTS frame carries a packed batch; this oracle decodes "
                            "the words form only\n"), (rc, err)


@pytest.mark.parametrize("anchor", [None, 0], ids=["absent", "zero"])
def test_edge_words_without_an_anchor_are_unreadable(anchor, tmp_path, capsys):
    """State 17: words with no anchor_ns (absent or 0) have no absolute time;
    the frame is refused (exit 2), never placed near time 0."""
    w, rw = _rec_80_wire_80(tmp_path)
    payload = {"seq": 1, "clk_mhz": 80, "words": [(1 << 27) | (5 << 8)]}
    if anchor is not None:
        payload["anchor_ns"] = anchor
    w.write_bytes(_before_eof(w.read_bytes(), (proto.TAG_EDGE_EVENTS, payload)))
    rc, err = _refused(["--wire", w, "--routewave", rw], capsys)
    assert (rc, err) == (2, "ERROR: EDGE_EVENTS words without anchor_ns cannot be placed\n"), (rc, err)


def test_a_rec_cut_inside_a_record_is_unreadable(tmp_path, capsys):
    """State 18: a .rec whose length is not a whole number of 12-byte
    records is exit 2, never a struct.error traceback."""
    rec, _wire, summary, clk = _case("edge_4096.100mhz")
    rc, err = _refused(["--rec", _write(tmp_path, "e.rec", rec + b"\x00" * 5), "--sample-clk-hz", clk,
                        "--routewave", _write(tmp_path, "rw.json", summary)], capsys)
    assert (rc, err) == (2, f"ERROR: .rec length {len(rec) + 5} is not a multiple of 12\n"), (rc, err)


@pytest.mark.parametrize("oracle, part", [
    ("wire", "after_sync"), ("wire", "before_sync"), ("capture", "after_sync"), ("capture", "before_sync")])
def test_a_wire_or_capture_without_sync_refuses_a_part(oracle, part, tmp_path, capsys):
    """State 20: a wire or capture that carried no SYNC has no before/after
    split, so --part other than all is exit 2, never a compare of a slice."""
    _rec, wire, summary, _clk = _case("rtl_edge_3000.80mhz")
    if oracle == "wire":
        src = ["--wire", _write(tmp_path, "e.wire", wire)]
    else:
        frames = _frames(wire)
        assert frames[0][0] == proto.TAG_HELO and proto.TAG_SYNC not in [t for t, _ in frames]
        src = ["--capture", _write(tmp_path, "live.json",
                                   {"helo": frames[0][1], "captured": [[t, p] for t, p in frames[1:]]})]
    out = tmp_path / "verdict.json"
    rc, err = _refused(src + ["--routewave", _write(tmp_path, "rw.json", summary),
                              "--part", part, "--verdict-out", out], capsys)
    assert (rc, err) == (2, f"ERROR: --part {part} needs a SYNC boundary; this {oracle} carried no "
                            f"SYNC frame, so there is no {part} slice to compare (use --part all)\n"), (rc, err)
    assert not out.exists()


# --- compared fields ------------------------------------------------------------

def test_a_readback_count_routewave_got_wrong_is_a_difference(tmp_path, capsys):
    """State 21, the other side of the board-session match: per channel the
    readbacks (S=1 words) are compared too, so one readback too many is a
    DIFF even when every edge count and time agrees."""
    rec, _wire, summary, clk = _case("edge_4096.100mhz")
    extra = copy.deepcopy(summary)
    c2 = next(c for c in extra["channels"] if c["id"] == 2)
    readbacks = c2["readbacks"]
    c2["readbacks"] += 1
    extra["readbacks"] += 1
    rc, v, out = _run(tmp_path, capsys, [
        "--rec", _write(tmp_path, "e.rec", rec), "--sample-clk-hz", clk,
        "--routewave", _write(tmp_path, "rw.json", extra)])
    assert (rc, v["diffs"]) == (1, [f"DIFF channel 2 readbacks: oracle {readbacks} routewave {readbacks + 1}"]), out


@pytest.mark.parametrize("value, shown", [(2, "2"), ("absent", "None")], ids=["two", "absent"])
def test_a_routewave_parse_error_count_is_a_difference(value, shown, tmp_path, capsys):
    """State 26: RouteWave's parse_errors must be 0; any other count, or no
    count at all, is a DIFF."""
    w, rw = _rec_80_wire_80(tmp_path, lambda s: (_without(s, "parse_errors") if value == "absent"
                                                  else dict(s, parse_errors=value)))
    rc, v, out = _run(tmp_path, capsys, ["--wire", w, "--routewave", rw])
    assert (rc, v["diffs"]) == (1, [f"DIFF routewave parse_errors: {shown}, expected 0"]), out


def test_an_oracle_word_beyond_its_anchor_reach_is_a_difference(tmp_path, capsys):
    """State 27: a producer word 32768 us from its frame's anchor breaks the
    2.7.0 reach bound; the oracle counts it and the check says so (a DIFF),
    whatever RouteWave made of it."""
    w, rw = _rec_80_wire_80(tmp_path)
    anchor_ns = 13194147616000
    ts_us = (anchor_ns // 1000 + xc.EDGE_ANCHOR_REACH_US) % xc.EDGE_TS_PERIOD_US
    w.write_bytes(_before_eof(w.read_bytes(), (proto.TAG_EDGE_EVENTS, {
        "seq": 1, "clk_mhz": 80, "anchor_ns": anchor_ns, "words": [(1 << 27) | (ts_us << 8)]})))
    assert xc.summary_from_wire(w.read_bytes())["words_beyond_anchor_reach"] == 1
    rc, v, out = _run(tmp_path, capsys, ["--wire", w, "--routewave", rw])
    assert rc == 1, out
    assert "DIFF oracle words_beyond_anchor_reach: 1, the producer broke the 2.7.0 bound" in v["diffs"], v["diffs"]


@pytest.mark.parametrize("part, expected", [
    ("all", (0, [])),
    ("after_sync", (0, [])),
    ("before_sync", (1, ["DIFF channel 3 before_sync.last_edge_ns: oracle 13194143370138 "
                         "routewave 13194143370143"]))], ids=["all", "after_sync", "before_sync"])
def test_part_finds_a_difference_only_on_its_own_side_of_the_sync(part, expected, tmp_path, capsys):
    """State 34: a time RouteWave got wrong only in its before_sync split
    (channel 3's last edge before the SYNC, 5 ns late) fails --part
    before_sync and nothing else: --part all compares the whole recording,
    whose last edge is after the SYNC."""
    wire, summary = _derived("sync_split.80mhz")
    moved = copy.deepcopy(summary)
    c3 = next(c for c in moved["channels"] if c["id"] == 3)
    assert c3["before_sync"]["last_edge_ns"] == 13194143370138 != c3["last_edge_ns"]
    c3["before_sync"]["last_edge_ns"] += 5
    rc, v, out = _run(tmp_path, capsys, ["--wire", _write(tmp_path, "s.wire", wire),
                                         "--routewave", _write(tmp_path, "rw.json", moved), "--part", part])
    assert (rc, v["diffs"]) == expected, out


def _routed_wire(ack_ok: bool, second_helo: bool = False) -> bytes:
    """The rtl_edge 80 MHz wire with a CONTROL_ACK edge_route i2c (as
    ``_derived('routed.80mhz')``), optionally failed, optionally followed by a
    second HELO that names no edge lane 1 or 2."""
    _rec, wire, _summary, _clk = _case("rtl_edge_3000.80mhz")
    frames = _frames(wire)
    lane = {"width": 0, "type": "Signal", "role": "Wire", "radix": "Binary"}
    ack = {"datalogger_id": 1, "applied_cfg_word": 0, "ok": ack_ok, "op": "edge_route",
           "route": "i2c", "emio_mux_sel": 17,
           "edge_channels": [dict(id=1, name="i2c_scl", **lane), dict(id=2, name="i2c_sda", **lane)]}
    out = [frames[0], (proto.TAG_CONTROL_ACK, ack)]
    if second_helo:
        helo = copy.deepcopy(frames[0][1])
        helo["channels"] = [c for c in helo["channels"] if c["id"] not in (1, 2)]
        out.append((proto.TAG_HELO, helo))
    return _pack(out + frames[1:])


def test_a_control_ack_that_failed_does_not_rename_lanes(tmp_path, capsys):
    """State 36: a CONTROL_ACK with ok false applied nothing, so the lanes
    keep their HELO names: RouteWave showing pmod_jb2/pmod_jb3 passes."""
    _rec, _wire, plain, _clk = _case("rtl_edge_3000.80mhz")
    rc, v, out = _run(tmp_path, capsys, [
        "--wire", _write(tmp_path, "r.wire", _routed_wire(ack_ok=False)),
        "--routewave", _write(tmp_path, "rw.json", plain)])
    assert (rc, v["diffs"]) == (0, []), out
    assert [(c["id"], c["name"]) for c in v["oracle_channels"]] == [
        (1, "pmod_jb2"), (2, "pmod_jb3"), (3, "pmod_jb4"), (6, "pmod_jb5")]


def test_a_second_helo_resets_the_lane_names(tmp_path, capsys):
    """State 37: a HELO starts the session over, so the i2c names of a
    route acked before it are gone; lanes 1 and 2, which the new HELO does
    not name, have no name, and a summary showing pmod_jb2/pmod_jb3 passes."""
    _rec, _wire, plain, _clk = _case("rtl_edge_3000.80mhz")
    rc, v, out = _run(tmp_path, capsys, [
        "--wire", _write(tmp_path, "r.wire", _routed_wire(ack_ok=True, second_helo=True)),
        "--routewave", _write(tmp_path, "rw.json", plain)])
    assert (rc, v["diffs"]) == (0, []), out
    assert [(c["id"], c["name"]) for c in v["oracle_channels"]] == [
        (1, None), (2, None), (3, "pmod_jb4"), (6, "pmod_jb5")]


def test_zybo_leg1_summary_names_no_routewave_build(tmp_path, capsys):
    """State 38: the leg-1 RouteWave summary carries no routewave /
    routewave_commit (a RouteWave before LT-P3.451). The run's first line
    says so in words, NOT RECORDED, not "None None", and the verdict records
    both as null. (The leg's three DIFFs are states 35 and 44.)"""
    capture = json.loads(gzip.decompress((LEG1 / "live.json.gz").read_bytes()))
    rc, v, out = _run(tmp_path, capsys, [
        "--capture", _write(tmp_path, "live.json", capture),
        "--routewave", LEG1 / "zybo.summary.json", "--part", "after_sync"])
    assert out.splitlines()[0] == ("routewave build: NOT RECORDED (the summary has no routewave / "
                                   "routewave_commit; a RouteWave before LT-P3.451)"), out
    assert (v["routewave"], v["routewave_commit"]) == (None, None)


def test_a_total_edge_count_routewave_got_wrong_is_a_difference(tmp_path, capsys):
    """State 43: the summary's total edge count is compared on its own: one
    edge short in the total, with every channel right, is a DIFF."""
    w, rw = _rec_80_wire_80(tmp_path, lambda s: dict(s, edges=s["edges"] - 1))
    rc, v, out = _run(tmp_path, capsys, ["--wire", w, "--routewave", rw])
    assert (rc, v["diffs"]) == (1, ["DIFF total edges: oracle 2324 routewave 2323"]), out


def test_require_build_fails_a_summary_without_a_routewave_version(tmp_path, capsys):
    """State 44: a summary with no routewave key passes the comparison, and
    with --require-build (a board leg) it is a FAIL naming the missing build."""
    w, rw = _rec_80_wire_80(tmp_path, lambda s: _without(s, "routewave", "routewave_commit"))
    rc, v, out = _run(tmp_path, capsys, ["--wire", w, "--routewave", rw])
    assert (rc, v["diffs"]) == (0, []), out
    rc, v, out = _run(tmp_path, capsys, ["--wire", w, "--routewave", rw, "--require-build"])
    assert (rc, v["verdict"], v["diffs"]) == (
        1, "FAIL", ["DIFF routewave build: the summary names no RouteWave version"]), out
