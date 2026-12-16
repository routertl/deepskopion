#!/usr/bin/env python3
# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P2.214: check what RouteWave decoded from a DeepSkopion stream against a
DeepSkopion oracle, by program, not by eye.

RouteWave writes its decode of a wave_stream_v1 session as one JSON object:
``stream summary --json`` in the GUI, or
``routewave_cli stream-summary <recording> --json --out <file>`` on a
recording (logic-trace ``docs/LIVE_STREAM_CHECK.md``, LT-P2.310). Per edge
channel it gives ``id``, ``name``, ``edges``, ``readbacks``,
``first_edge_ns``, ``last_edge_ns``, and the same counts split at the SYNC
(``before_sync`` and ``after_sync``).

This module builds the same per-channel summary from a DeepSkopion source
that does not go through RouteWave, and compares the two.

| Oracle | Input | What it is |
|---|---|---|
| ``rec`` | ``.rec`` (little-endian ``<IQ>`` word, ts_ns) | every ``Batch.add_edge`` of the production drain (``ring_dump.oracle_records``, ``edge_drain_bench --out``): the PL time of each edge |
| ``wire`` | ``.wire`` (the msgpack frames the daemon sent) | the daemon's wire bytes, decoded by the wave_stream_v1 rule |
| ``capture`` | ``live_capture_client --out`` JSON | a second host consumer of the same live daemon |

Time placement of a wire word follows the contract (wave_stream_v1 2.7.0,
``contracts/wave_stream_v1/README.md``): the word's 16-bit ``ts_us`` is put in
the 65.536 ms window nearest its frame's ``anchor_ns``, and the 8-bit ``ext``
adds ``ext`` cycles of the frame clock, rounded to the nearest ns
(``edge_capture.decode_edge_word``).

A ``.rec`` time is the PL tick time. The wire carries whole µs plus whole
cycles counted from that µs, so where a cycle is not a whole number of ns
(80 MHz, 33 MHz) the wire time differs from the ``.rec`` time by less than
one cycle. ``compare`` therefore takes a time tolerance
(``default_time_tolerance_ns``): one cycle, rounded up, for ``rec``; 0 for
``wire`` and ``capture``.

A wire oracle allows one more thing, per edge, not per clock: the contract
does not fix how a time ending in exactly .5 ns is rounded (DS-P2.404).
RouteWave rounds it up (``EdgeClock::ticksToNs``), ``decode_edge_word`` to
even. The oracle keeps each first/last edge time exact (whole ns plus a
remainder of the cycle), and only where that exact time ends in .5 ns does
``compare`` accept a RouteWave time other than the oracle's: the other of the
exact time's two neighbour ns, nothing further. At 80 MHz an odd ``ext`` is
such a time; at 33 MHz no ``ext`` is, so at 33 MHz every time must be equal.
This two-neighbour rule stays until DS-P2.404 fixes one rounding rule.

``--part before_sync|after_sync`` needs an oracle with a SYNC boundary. A
``.rec`` has none, and a wire or capture that carried no SYNC has none, so
that combination is refused (exit 2), never compared on an empty slice.

Besides the channels, a RouteWave summary must show a clean decode:
``parse_errors`` 0 and ``words_beyond_anchor_reach`` 0 (a 2.7.0 producer
sends no such word, so a non-zero count is a wrong placement). For a
``wire`` or ``capture`` oracle its ``saw_sync`` must equal the oracle's: a
viewer that saw no SYNC cannot have the oracle's before/after split.

Every count and first/last time RouteWave reports must be a whole number
(a JSON integer); any other value is a DIFF, never rounded or truncated. A
channel id RouteWave lists more than once is a DIFF, and each of its entries
is compared on its own.

Clock rule (DS-P2.433). Four inputs state a clock: ``--sample-clk-hz``, the
``sample_clk_hz`` of every HELO the oracle carries (wire, capture), the
RouteWave summary's ``sample_clk_hz``, and the ``clk_mhz`` of every
EDGE_EVENTS frame. Every one that is stated is checked, whether or not it
sets the tolerance:

| Step | Input | Refused (exit 2, an ``ERROR:`` line naming the input) |
|---|---|---|
| 1 | ``--sample-clk-hz`` | not above 0, before any input is read |
| 2 | each HELO / summary ``sample_clk_hz``, each frame ``clk_mhz`` | not finite (``1e999``, ``NaN``) |
| 3 | the same | not a JSON integer: a bool, a string or any float (``1.5e8``, ``80000000.0``) |
| 4 | frame ``clk_mhz`` | 0 or below; absent in a frame that has words (the ``ext`` cycles cannot be placed without it; never a default) |
| 5 | the tolerance clock: ``--sample-clk-hz``, else the HELO's, else the summary's | none of them stated and no ``--time-tolerance-ns``; not above 0 (``default_time_tolerance_ns``) |
| 6 | every other Hz clock | not above 0, whether or not a tolerance was given |
| 7 | all stated clocks | two that disagree: every Hz clock must be equal, and every frame ``clk_mhz`` must be that clock in whole MHz (``max(1, hz // 1000000)``, as the producer writes it) |

An absent or null HELO or summary ``sample_clk_hz`` is not stated: it is
neither checked nor compared. A frame without words needs no ``clk_mhz``, but
one it states is checked. Two valid clocks that disagree are a refusal, not
a DIFF: the tolerance, the oracle's placement of every ``ext`` and
RouteWave's are all computed from the clock, so with two clocks no time
comparison means anything, and the run must not end in a PASS or a FAIL.

    python3 -m sw.stream.testbench.routewave_crosscheck \\
        --rec edge.100mhz.rec --sample-clk-hz 100000000 \\
        --routewave edge.summary.json [--part all|before_sync|after_sync] \\
        [--require-build] [--verdict-out verdict.json]

Exit 0: every compared field matches. Exit 1: at least one DIFF line.
Exit 2: an input could not be read (also a RouteWave summary that is not a
JSON object with a ``channels`` list of objects, each with an integer
``id``), a clock the clock rule refuses, a negative
``--time-tolerance-ns``, or ``--part`` asks for a SYNC side the oracle does
not have.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import msgpack

from sw.stream import edge_capture
from sw.stream import protocol as proto

RECORD = struct.Struct("<IQ")
EDGE_TS_PERIOD_US = 1 << 16
#: wave_stream_v1 2.7.0 ``edge_anchor_reach_us``.
EDGE_ANCHOR_REACH_US = 32768
PARTS = ("all", "before_sync", "after_sync")
#: The labels the clock rule names its inputs by (module docstring).
FLAG_CLOCK = "--sample-clk-hz"
HELO_CLOCK = "HELO sample_clk_hz"
SUMMARY_CLOCK = "RouteWave summary sample_clk_hz"
FRAME_CLOCK = "EDGE_EVENTS clk_mhz"


def _span() -> Dict[str, Any]:
    return {"edges": 0, "first_edge_ns": None, "last_edge_ns": None}


#: An exact edge time ``(whole_ns, rem, clk_mhz)`` = ``whole_ns + rem / clk_mhz`` ns.
Exact = Tuple[int, int, int]


def _exact_key(t: Exact) -> Tuple[int, float]:
    # Orders exact times: two different fractions with denominators < 2**10
    # are far further apart than a float's error.
    return t[0], t[1] / t[2]


def _is_half_ns(t: Exact) -> bool:
    return 2 * t[1] == t[2]


def _span_add(span: Dict[str, Any], t_ns: int, exact: Exact) -> None:
    # min/max on the exact time: rounding (either rule) is monotone, so the
    # rounded min/max is the rounded exact min/max, and its tie is known.
    span["edges"] += 1
    key = _exact_key(exact)
    if span.get("_first") is None or key < _exact_key(span["_first"]):
        span["_first"], span["first_edge_ns"] = exact, t_ns
    if span.get("_last") is None or key > _exact_key(span["_last"]):
        span["_last"], span["last_edge_ns"] = exact, t_ns


def _half_ns_neighbours(t: Optional[Exact]) -> Optional[List[int]]:
    # The two whole ns an exact x.5 ns time may round to; None for any other time.
    return [t[0], t[0] + 1] if t is not None and _is_half_ns(t) else None


def _span_out(span: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: span[k] for k in ("edges", "first_edge_ns", "last_edge_ns")}
    # Only where the exact time ends in .5 ns (module docstring, DS-P2.404).
    out["first_edge_half_ns"] = _half_ns_neighbours(span.get("_first"))
    out["last_edge_half_ns"] = _half_ns_neighbours(span.get("_last"))
    return out


class _Builder:
    """Per-channel counts in RouteWave's summary layout."""

    def __init__(self, names: Optional[Dict[int, str]] = None) -> None:
        self.names = dict(names or {})
        self.chans: Dict[int, Dict[str, Any]] = {}
        self.saw_sync = False
        self.words_beyond_anchor_reach = 0
        # Every clock the frames stated, checked (clock rule steps 2-4).
        self.helo_clocks_hz: List[int] = []
        self.frame_clocks_mhz: List[int] = []

    def add(self, word: int, t_ns: int, exact: Optional[Exact] = None) -> None:
        dev = (word >> 27) & 0x1F
        c = self.chans.get(dev)
        if c is None:
            c = self.chans[dev] = {
                "id": dev, "name": self.names.get(dev), "readbacks": 0,
                "all": _span(), "before_sync": _span(), "after_sync": _span()}
        if (word >> 26) & 1:  # S=1: a level readback, not an edge
            c["readbacks"] += 1
            return
        exact = (int(t_ns), 0, 1) if exact is None else exact
        _span_add(c["all"], t_ns, exact)
        _span_add(c["after_sync" if self.saw_sync else "before_sync"], t_ns, exact)

    def summary(self, **identity: Any) -> Dict[str, Any]:
        channels = []
        for dev in sorted(self.chans):
            c = self.chans[dev]
            whole = _span_out(c["all"])
            channels.append({
                "id": dev, "name": c["name"], "edges": whole["edges"],
                "first_edge_ns": whole["first_edge_ns"],
                "last_edge_ns": whole["last_edge_ns"],
                "first_edge_half_ns": whole["first_edge_half_ns"],
                "last_edge_half_ns": whole["last_edge_half_ns"],
                "readbacks": c["readbacks"],
                "before_sync": _span_out(c["before_sync"]),
                "after_sync": _span_out(c["after_sync"])})
        out = dict(identity)
        out.update(saw_sync=self.saw_sync,
                   edges=sum(c["edges"] for c in channels),
                   readbacks=sum(c["readbacks"] for c in channels),
                   # An input this module cannot decode raises; it is never counted.
                   parse_errors=0,
                   words_beyond_anchor_reach=self.words_beyond_anchor_reach,
                   helo_sample_clk_hz=list(self.helo_clocks_hz),
                   frame_clk_mhz=list(self.frame_clocks_mhz),
                   channels=channels)
        return out


def word_time_ns(word: int, anchor_ns: int, clk_mhz: int) -> Tuple[int, int]:
    """``(t_ns, offset_us)``: the wave_stream_v1 placement of one EDGE word.

    ``offset_us`` is the word's whole-µs distance from ``anchor_ns // 1000``,
    the quantity the 2.7.0 reach bound limits."""
    t_ns, _exact, off_us = _word_time(word, anchor_ns, clk_mhz)
    return t_ns, off_us


def _word_time(word: int, anchor_ns: int, clk_mhz: int) -> Tuple[int, Exact, int]:
    """``(t_ns, exact_ns, offset_us)``; ``exact_ns`` is the unrounded time."""
    anchor_us = int(anchor_ns) // 1000
    ts_us = (int(word) >> 8) & 0xFFFF
    base = anchor_us - anchor_us % EDGE_TS_PERIOD_US
    base = min((base - EDGE_TS_PERIOD_US, base, base + EDGE_TS_PERIOD_US),
               key=lambda b: abs(b + ts_us - anchor_us))
    sample = edge_capture.decode_edge_word(int(word), clk_mhz, base_us=base)
    clk = int(clk_mhz)
    sub_q, sub_r = divmod((int(word) & 0xFF) * 1000, clk)
    exact = ((base + ts_us) * 1000 + sub_q, sub_r, clk)
    return sample.timestamp_ns, exact, base + ts_us - anchor_us


def _helo_names(helo: Dict[str, Any]) -> Dict[int, str]:
    # RouteWave names an edge lane after the HELO channel whose id is the
    # word's device_id (server._helo_channels, DS-P3.124).
    return _lane_names(helo.get("channels", []))


def _lane_names(channels: Iterable[Any]) -> Dict[int, str]:
    return {int(c["id"]): str(c["name"]) for c in channels
            if isinstance(c, dict) and "id" in c and "name" in c and 0 <= int(c["id"]) < 32}


def _set_names(b: "_Builder", names: Dict[int, str]) -> None:
    b.names.update(names)
    for c in b.chans.values():
        c["name"] = b.names.get(c["id"])


def _clock(value: Any, source: str, unit: str = "Hz") -> Optional[int]:
    """One clock input (clock rule steps 2 and 3): None when it is not stated
    (absent or null), else *value*, which must be a finite JSON integer.
    Whether it is above 0 is checked where the input is used (steps 4-6)."""
    if value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{source} is not finite: {value!r}")
    if not _whole(value):
        raise ValueError(f"{source} is not a whole number of {unit} (a JSON integer): {value!r}")
    return value


def _helo_clock(b: "_Builder", helo: Dict[str, Any]) -> Optional[int]:
    hz = _clock(helo.get("sample_clk_hz"), HELO_CLOCK)
    if hz is not None:
        b.helo_clocks_hz.append(hz)
    return hz


def summary_from_frames(frames: Iterable[Tuple[int, Dict[str, Any]]],
                        helo: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Summary of ``(tag, payload)`` frames, as a consumer that saw them.

    A lane's name is what the producer last said that lane carries: the HELO
    channel name, replaced by the ``edge_channels`` of a CONTROL_ACK that
    re-routed the lanes (``edge_route``, DS-P3.75). The summary keeps the last
    name, as RouteWave's does, so a viewer still showing the HELO name after
    a re-route differs."""
    b = _Builder()
    identity: Dict[str, Any] = {}
    if helo is not None:
        b.names = _helo_names(helo)
        identity = {"producer": helo.get("producer"),
                    "sample_clk_hz": _helo_clock(b, helo)}
    for tag, payload in frames:
        if tag == proto.TAG_HELO:
            b.names = {}
            _set_names(b, _helo_names(payload))
            identity = {"producer": payload.get("producer"),
                        "sample_clk_hz": _helo_clock(b, payload)}
        elif tag == proto.TAG_CONTROL_ACK:
            if payload.get("ok") and isinstance(payload.get("edge_channels"), list):
                _set_names(b, _lane_names(payload["edge_channels"]))
        elif tag == proto.TAG_SYNC:
            b.saw_sync = True
        elif tag == proto.TAG_EDGE_EVENTS:
            if payload.get("batch"):
                # Not decoded here; a summary that skipped it would under-count.
                raise ValueError("EDGE_EVENTS frame carries a packed batch; this oracle "
                                 "decodes the words form only")
            anchor = int(payload.get("anchor_ns") or 0)
            if not anchor and payload.get("words"):
                raise ValueError("EDGE_EVENTS words without anchor_ns cannot be placed")
            clk = _clock(payload.get("clk_mhz"), FRAME_CLOCK, "MHz")
            # Clock rule step 4: never a default clock (100 MHz decoded an
            # 80 MHz wire 8 differences wrong, without a word of warning).
            if clk is None and payload.get("words"):
                raise ValueError("EDGE_EVENTS frame has words but no clk_mhz: its ext cycles "
                                 "cannot be placed without the frame clock")
            if clk is not None and clk <= 0:
                raise ValueError(f"{FRAME_CLOCK} must be positive, got {clk!r}")
            if clk is not None and clk not in b.frame_clocks_mhz:
                b.frame_clocks_mhz.append(clk)
            for w in payload.get("words", []):
                t_ns, exact, off_us = _word_time(w, anchor, clk)
                if abs(off_us) >= EDGE_ANCHOR_REACH_US:
                    b.words_beyond_anchor_reach += 1
                b.add(int(w), t_ns, exact)
    return b.summary(**identity)


def summary_from_wire(wire: bytes) -> Dict[str, Any]:
    """Summary of the daemon's wire bytes (HELO first, as a consumer reads them).

    Every byte must belong to a whole frame: a cut-off last frame is an
    unreadable wire (``ValueError``), never a frame quietly left out."""
    unpacker = msgpack.Unpacker(raw=False, strict_map_key=False)
    unpacker.feed(wire)
    frames = []
    # The end of the last WHOLE frame. Unpacker.tell() after the loop is not
    # it: a cut-off header (e.g. only the 0x92 of the next frame) is consumed
    # into the unpacker's state and counted, so the cut would go unseen.
    used = 0
    for obj in unpacker:
        if not (isinstance(obj, list) and len(obj) == 2 and isinstance(obj[1], dict)):
            raise ValueError(f"not a wave_stream_v1 frame: {obj!r:.80}")
        frames.append((int(obj[0]), obj[1]))
        used = unpacker.tell()
    if used != len(wire):
        raise ValueError(f"wire ends inside a frame: {len(wire) - used} byte(s) after the "
                         f"last whole frame (byte {used} of {len(wire)})")
    return summary_from_frames(frames)


def summary_from_capture(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Summary of a ``live_capture_client --out`` document ``{helo, captured}``."""
    if not isinstance(doc, dict) or not isinstance(doc.get("captured"), list):
        raise ValueError("capture is not a live_capture_client document "
                         "(a JSON object with a 'captured' list)")
    helo = doc.get("helo")
    if helo is not None and not isinstance(helo, dict):
        raise ValueError("capture 'helo' is not a JSON object")
    frames = []
    for i, f in enumerate(doc["captured"]):
        if not (isinstance(f, list) and len(f) == 2 and isinstance(f[1], dict)):
            raise ValueError(f"capture frame {i} is not [tag, payload]: {f!r:.80}")
        frames.append((int(f[0]), f[1]))
    return summary_from_frames(frames, helo=helo)


def check_routewave_summary(summary: Any) -> Dict[str, Any]:
    """*summary* if it has the shape of a RouteWave stream summary, else
    ``ValueError``: a JSON object whose ``channels`` is a list of objects,
    each with an integer ``id``."""
    if not isinstance(summary, dict):
        raise ValueError(f"RouteWave summary is not a JSON object: {type(summary).__name__}")
    channels = summary.get("channels")
    if not isinstance(channels, list):
        raise ValueError("RouteWave summary has no 'channels' list")
    for i, c in enumerate(channels):
        if not isinstance(c, dict):
            raise ValueError(f"RouteWave summary channel {i} is not a JSON object: {c!r:.80}")
        if not _whole(c.get("id")):
            raise ValueError(f"RouteWave summary channel {i} has no integer 'id': {c.get('id')!r:.80}")
    return summary


def summary_from_records(rec: bytes) -> Dict[str, Any]:
    """Summary of drain records: exact PL times, no SYNC, no lane names."""
    if len(rec) % RECORD.size:
        raise ValueError(f".rec length {len(rec)} is not a multiple of {RECORD.size}")
    b = _Builder()
    for word, ts_ns in RECORD.iter_unpack(rec):
        b.add(word, ts_ns)
    return b.summary()


def default_time_tolerance_ns(oracle_kind: str, sample_clk_hz: int) -> int:
    """The time tolerance for *oracle_kind* at *sample_clk_hz* (module docstring)."""
    clk_hz = int(sample_clk_hz)
    if clk_hz <= 0:
        raise ValueError(f"sample_clk_hz must be positive, got {sample_clk_hz!r}")
    if oracle_kind == "rec":
        # Under one cycle of the frame clock (whole MHz): one cycle, rounded up.
        clk_mhz = max(1, clk_hz // 1_000_000)
        return -(-1000 // clk_mhz)
    if oracle_kind in ("wire", "capture"):
        # Exact; a .5 ns time is allowed per edge by compare(), not here.
        return 0
    raise ValueError(f"unknown oracle kind {oracle_kind!r}")


def _whole(v: Any) -> bool:
    # A JSON integer: not a float (13194139546150.75 or 1077.0), not a bool.
    return isinstance(v, int) and not isinstance(v, bool)


def _same_count(a: Any, b: Any) -> bool:
    # Equal and both whole, or both absent. 1077.0 is not RouteWave's 1077.
    return (a is None and b is None) or (_whole(a) and _whole(b) and a == b)


def _by_id(channels: Iterable[Dict[str, Any]]) -> Dict[Any, List[Dict[str, Any]]]:
    # Every entry per id, in order: a duplicate id must not overwrite the first.
    out: Dict[Any, List[Dict[str, Any]]] = {}
    for c in channels:
        out.setdefault(c.get("id"), []).append(c)
    return out


def compare(oracle: Dict[str, Any], routewave: Dict[str, Any], *, part: str = "all",
            time_tolerance_ns: int = 0, half_ns_ties: bool = True,
            ties_used: Optional[List[str]] = None, check_sync: bool = False) -> List[str]:
    """Every difference between the oracle and RouteWave's summary, one line each.

    An empty list is a match. Channels are compared in both directions: a
    channel only RouteWave shows is as much a difference as a missing one,
    and a channel id listed more than once is a difference, each entry
    compared on its own. A count or time that is not a whole number is a
    difference. With *half_ns_ties*, a first/last time the oracle marks as
    exactly .5 ns may be either neighbour ns; each such allowance used is
    appended to *ties_used*. With *check_sync* (an oracle that knows whether
    a SYNC was sent: wire, capture), RouteWave's ``saw_sync`` must equal the
    oracle's."""
    if part not in PARTS:
        raise ValueError(f"part must be one of {PARTS}")
    diffs: List[str] = []
    for key in ("parse_errors", "words_beyond_anchor_reach"):
        if not _same_count(routewave.get(key), 0):
            diffs.append(f"DIFF routewave {key}: {routewave.get(key)!r}, expected 0")
    if oracle.get("words_beyond_anchor_reach"):
        diffs.append(f"DIFF oracle words_beyond_anchor_reach: "
                     f"{oracle['words_beyond_anchor_reach']}, the producer broke the 2.7.0 bound")
    if check_sync and routewave.get("saw_sync") is not bool(oracle.get("saw_sync")):
        # A viewer that saw no SYNC has no before/after split to agree with.
        diffs.append(f"DIFF routewave saw_sync: {routewave.get('saw_sync')!r}, "
                     f"oracle {bool(oracle.get('saw_sync'))}")
    ours = _by_id(oracle.get("channels", []))
    theirs = _by_id(routewave.get("channels", []))

    def pick(c: Dict[str, Any], field: str) -> Any:
        if part == "all":
            return c.get(field)
        side = c.get(part)
        return side.get(field) if isinstance(side, dict) else None

    for dev in sorted(set(ours) | set(theirs)):
        if len(ours.get(dev, [])) > 1:
            diffs.append(f"DIFF channel {dev}: the oracle lists it {len(ours[dev])} times")
        if len(theirs.get(dev, [])) > 1:
            diffs.append(f"DIFF channel {dev}: RouteWave lists it {len(theirs[dev])} times")
        o = (ours.get(dev) or [None])[0]
        for r in theirs.get(dev) or [None]:
            diffs.extend(_compare_channel(dev, o, r, part, pick, time_tolerance_ns,
                                          half_ns_ties, ties_used))
    if part == "all" and not _same_count(routewave.get("edges"), oracle.get("edges")):
        diffs.append(f"DIFF total edges: oracle {oracle.get('edges')} "
                     f"routewave {routewave.get('edges')}")
    return diffs


def _compare_channel(dev: Any, o: Optional[Dict[str, Any]], r: Optional[Dict[str, Any]],
                     part: str, pick: Any, time_tolerance_ns: int, half_ns_ties: bool,
                     ties_used: Optional[List[str]]) -> List[str]:
    """The differences of one oracle channel *o* and one RouteWave entry *r*."""
    if r is None:
        return [f"DIFF channel {dev}: absent from RouteWave (oracle {pick(o, 'edges')} edge(s))"]
    if o is None:
        # Even with no edges and no readbacks: the oracle has no such lane.
        return [f"DIFF channel {dev}: only RouteWave shows it "
                f"({pick(r, 'edges')} edge(s), {r.get('readbacks')} readback(s))"]
    diffs: List[str] = []
    if o.get("name") is not None and r.get("name") != o["name"]:
        diffs.append(f"DIFF channel {dev} name: oracle {o['name']!r} "
                     f"routewave {r.get('name')!r}")
    if not _same_count(pick(r, "edges"), pick(o, "edges")):
        diffs.append(f"DIFF channel {dev} {part}.edges: oracle {pick(o, 'edges')} "
                     f"routewave {pick(r, 'edges')!r}")
    if part == "all" and not _same_count(r.get("readbacks"), o.get("readbacks")):
        diffs.append(f"DIFF channel {dev} readbacks: oracle {o.get('readbacks')} "
                     f"routewave {r.get('readbacks')!r}")
    for field in ("first_edge_ns", "last_edge_ns"):
        ov, rv = pick(o, field), pick(r, field)
        note = ""
        if ov is None or rv is None:
            ok = ov is None and rv is None
        elif not _whole(rv):
            # Never int(rv): 13194139546150.75 is not 13194139546150.
            ok, note = False, " (not a whole ns)"
        else:
            ok = abs(int(ov) - rv) <= time_tolerance_ns
            # Only the exact time's two neighbours, not 1 ns either side
            # of the oracle's rounded value (DS-P2.404).
            tie = pick(o, field.replace("_ns", "_half_ns")) or []
            if not ok and half_ns_ties and rv in tie:
                ok = True
                if ties_used is not None:
                    ties_used.append(f"channel {dev} {part}.{field}: oracle {ov} "
                                     f"routewave {rv}, exact time ends in .5 ns")
        if not ok:
            diffs.append(f"DIFF channel {dev} {part}.{field}: oracle {ov} routewave {rv!r}{note}"
                         + (f" (tolerance {time_tolerance_ns} ns)" if time_tolerance_ns else ""))
    return diffs


def _compared(summary: Dict[str, Any], part: str) -> List[Dict[str, Any]]:
    # The values the verdict was reached on, for the part asked for.
    out = []
    for c in summary.get("channels", []):
        span = c if part == "all" else c.get(part)
        span = span if isinstance(span, dict) else {}
        out.append({"id": c.get("id"), "name": c.get("name"), "edges": span.get("edges"),
                    "first_edge_ns": span.get("first_edge_ns"),
                    "last_edge_ns": span.get("last_edge_ns")})
    return out


def _ids(summary: Dict[str, Any]) -> set:
    return {c.get("id") for c in summary.get("channels", [])}


def _sorted_ids(ids: Iterable[Any]) -> List[Any]:
    return sorted(ids, key=lambda d: (d is None, d))


def verdict(oracle: Dict[str, Any], routewave: Dict[str, Any], *, oracle_kind: str,
            part: str = "all", time_tolerance_ns: int = 0) -> Dict[str, Any]:
    if part != "all" and not oracle.get("saw_sync"):
        raise ValueError(_no_sync_reason(oracle_kind, part))
    ties: List[str] = []
    diffs = compare(oracle, routewave, part=part, time_tolerance_ns=time_tolerance_ns,
                    half_ns_ties=oracle_kind != "rec", ties_used=ties,
                    # A .rec has no SYNC frames, so it cannot say whether one was sent.
                    check_sync=oracle_kind != "rec")
    return {
        "verdict": "PASS" if not diffs else "FAIL",
        "oracle": oracle_kind,
        "part": part,
        "time_tolerance_ns": time_tolerance_ns,
        "half_ns_ties_allowed": ties,
        "oracle_channels": _compared(oracle, part),
        "routewave_channels": _compared(routewave, part),
        # LT-P3.451: the RouteWave build is recorded, never required.
        "routewave": routewave.get("routewave"),
        "routewave_commit": routewave.get("routewave_commit"),
        # Compared: on both sides. A channel on one side only is a DIFF.
        "channels_compared": _sorted_ids(_ids(oracle) & _ids(routewave)),
        "channels_only_oracle": _sorted_ids(_ids(oracle) - _ids(routewave)),
        "channels_only_routewave": _sorted_ids(_ids(routewave) - _ids(oracle)),
        "diffs": diffs,
    }


def _no_sync_reason(oracle_kind: str, part: str) -> str:
    what = ("a .rec has none" if oracle_kind == "rec"
            else f"this {oracle_kind} carried no SYNC frame")
    return (f"--part {part} needs a SYNC boundary; {what}, so there is no "
            f"{part} slice to compare (use --part all)")


def _refuse_non_positive_clocks(clocks: List[Tuple[str, int]], first_set_tolerance: bool) -> None:
    # Clock rule step 6: every Hz clock that did not set the tolerance
    # (default_time_tolerance_ns refused that one already, step 5).
    for source, hz in clocks[1:] if first_set_tolerance else clocks:
        if hz <= 0:
            raise ValueError(f"{source} must be positive, got {hz!r}")


def _refuse_disagreeing_clocks(clocks: List[Tuple[str, int]], frame_mhz: List[int]) -> None:
    # Clock rule step 7: one clock, or no verdict.
    if clocks:
        ref, ref_hz = clocks[0]
        for source, hz in clocks[1:]:
            if hz != ref_hz:
                raise ValueError(f"clocks disagree: {ref} {ref_hz}, {source} {hz}")
        want = max(1, ref_hz // 1_000_000)
        for mhz in frame_mhz:
            if mhz != want:
                raise ValueError(f"clocks disagree: {ref} {ref_hz} ({want} MHz), {FRAME_CLOCK} {mhz}")
    elif len(frame_mhz) > 1:
        raise ValueError(f"clocks disagree: {FRAME_CLOCK} {frame_mhz[0]}, {FRAME_CLOCK} {frame_mhz[1]}")


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python3 -m sw.stream.testbench.routewave_crosscheck",
                                description=__doc__.split("\n\n")[0])
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--rec", type=Path, help="drain records (<IQ> word, ts_ns)")
    src.add_argument("--wire", type=Path, help="daemon wire bytes (msgpack frames)")
    src.add_argument("--capture", type=Path, help="live_capture_client --out JSON")
    p.add_argument("--routewave", type=Path, required=True,
                   help="RouteWave stream summary JSON (LT-P2.310)")
    p.add_argument("--sample-clk-hz", type=int, default=None,
                   help="the clock the dump was drained at (sets the time tolerance); "
                        "default: the HELO's, else the summary's")
    p.add_argument("--part", choices=PARTS, default="all")
    p.add_argument("--time-tolerance-ns", type=int, default=None,
                   help="default: default_time_tolerance_ns for the oracle and clock")
    p.add_argument("--require-build", action="store_true",
                   help="fail when the summary names no RouteWave version (a board leg)")
    p.add_argument("--verdict-out", type=Path, default=None)
    a = p.parse_args(argv)
    try:
        # Refused before any input is read; 0 is not "use the summary's clock".
        if a.sample_clk_hz is not None and a.sample_clk_hz <= 0:
            raise ValueError(f"--sample-clk-hz must be positive, got {a.sample_clk_hz}")
        if a.time_tolerance_ns is not None and a.time_tolerance_ns < 0:
            raise ValueError(f"--time-tolerance-ns must not be negative, got {a.time_tolerance_ns}")
        routewave = check_routewave_summary(json.loads(a.routewave.read_text()))
        summary_hz = _clock(routewave.get("sample_clk_hz"), SUMMARY_CLOCK)
        if a.rec:
            kind, oracle = "rec", summary_from_records(a.rec.read_bytes())
        elif a.wire:
            kind, oracle = "wire", summary_from_wire(a.wire.read_bytes())
        else:
            kind, oracle = "capture", summary_from_capture(json.loads(a.capture.read_text()))
        clocks = ([(FLAG_CLOCK, a.sample_clk_hz)]
                  + [(HELO_CLOCK, hz) for hz in oracle.get("helo_sample_clk_hz", [])]
                  + [(SUMMARY_CLOCK, summary_hz)])
        clocks = [(source, hz) for source, hz in clocks if hz is not None]
        tol = a.time_tolerance_ns
        if tol is None:
            # Clock rule step 5: --sample-clk-hz, else the HELO's, else the summary's.
            if not clocks:
                raise ValueError("no sample clock: pass --sample-clk-hz")
            tol = default_time_tolerance_ns(kind, clocks[0][1])
        _refuse_non_positive_clocks(clocks, a.time_tolerance_ns is None)
        _refuse_disagreeing_clocks(clocks, oracle.get("frame_clk_mhz", []))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # TypeError: a frame or field of the wrong JSON/msgpack type.
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    try:
        v = verdict(oracle, routewave, oracle_kind=kind, part=a.part, time_tolerance_ns=tol)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if a.require_build and not v["routewave"]:
        # A board leg's evidence names the viewer build (DS-P2.214 done-when).
        v["diffs"].append("DIFF routewave build: the summary names no RouteWave version")
        v["verdict"] = "FAIL"
    if v["routewave"] is None and v["routewave_commit"] is None:
        print("routewave build: NOT RECORDED (the summary has no routewave / "
              "routewave_commit; a RouteWave before LT-P3.451)")
    else:
        print(f"routewave build: {v['routewave']} {v['routewave_commit']}")
    print(f"oracle {kind}, part {a.part}, time tolerance {tol} ns, "
          f"channels {v['channels_compared']}"
          + (f", only oracle {v['channels_only_oracle']}" if v["channels_only_oracle"] else "")
          + (f", only RouteWave {v['channels_only_routewave']}" if v["channels_only_routewave"] else ""))
    for line in v["half_ns_ties_allowed"]:
        print(f"TIE {line}")
    for line in v["diffs"]:
        print(line)
    print(v["verdict"] if not v["diffs"] else f"FAIL: {len(v['diffs'])} difference(s)")
    if a.verdict_out:
        a.verdict_out.write_text(json.dumps(v, indent=1) + "\n")
    return 0 if not v["diffs"] else 1


if __name__ == "__main__":
    sys.exit(main())
