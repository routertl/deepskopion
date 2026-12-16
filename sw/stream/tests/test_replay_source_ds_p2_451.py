# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P2.451: ``--source replay:<dump>`` serves a ring dump once, paced, through the
daemon's own server path.

The dump is DS-P2.211's ``edge.bin``, ``ring_dump.edge_dump(4096)``. The oracle is
``ring_dump.daemon_wire``: the bytes server._drain sends for that dump in one
unpaced walk (DS-P1.74 / DS-P2.211).

- One step: the replay's wire bytes equal daemon_wire's, byte for byte.
- Paced (50 steps): the same EDGE words in the same order and at the same decoded
  times, every word delivered, one HELO first and one EOF last, _drain returns 0.
- Pacing: the pass lasts the requested time, measured on the real clock.
"""
import io
import socket
import threading
import time

import msgpack
import pytest

from sw.stream import protocol as proto
from sw.stream import server
from sw.stream.native import ring_dump
from sw.stream.regbank import Regs
from sw.stream.replay_source import ReplayDataSource, commit_schedule, frame_ends
from sw.stream.testbench.routewave_crosscheck import word_time_ns

CLK_HZ = 100_000_000
EDGE_BIN = ring_dump.edge_dump(4096)          # DS-P2.211 edge.bin
EDGE_BIN_FRAMES = 4096
EDGE_BIN_WORDS = 4096 * 35                    # 35 EDGE entries per EDGE_BATCH frame


def _wire(source) -> tuple:
    """(bytes a consumer received, _drain's return code) for *source*."""
    a, b = socket.socketpair()
    out = bytearray()

    def consumer():
        a.sendall(proto.pack_frame(proto.TAG_HELO_OK, {}))
        while True:
            data = a.recv(1 << 16)
            if not data:
                return
            out.extend(data)

    t = threading.Thread(target=consumer)
    t.start()
    try:
        rc = server._drain(b, source)
    finally:
        b.close()
        t.join(timeout=60)
        a.close()
    return bytes(out), rc


def _frames(wire: bytes) -> list:
    return list(msgpack.Unpacker(io.BytesIO(wire), raw=False, strict_map_key=False))


def _edges(wire: bytes) -> list:
    """Every EDGE word on the wire, in order, with its decoded time."""
    out = []
    for tag, p in _frames(wire):
        if tag == proto.TAG_EDGE_EVENTS:
            out += [(w, word_time_ns(w, p["anchor_ns"], p["clk_mhz"])[0]) for w in p["words"]]
    return out


class _FakeTime:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s


@pytest.fixture(scope="module")
def oracle_wire():
    return ring_dump.daemon_wire(EDGE_BIN, CLK_HZ)


def test_frame_split_finds_every_frame():
    ends = frame_ends(EDGE_BIN)
    assert len(ends) == EDGE_BIN_FRAMES
    assert ends[-1] == len(EDGE_BIN)
    sched = commit_schedule(EDGE_BIN, 50)
    assert len(sched) == 50 and sched[-1] == len(EDGE_BIN)
    assert all(x < y for x, y in zip(sched, sched[1:]))
    assert set(sched) <= set(ends), "a commit step ends inside a frame"


def test_one_step_wire_is_daemon_wire_byte_for_byte(oracle_wire):
    ft = _FakeTime()
    wire, rc = _wire(ReplayDataSource(EDGE_BIN, CLK_HZ, seconds=0.0,
                                      clock=ft.clock, sleep=ft.sleep))
    assert rc == 0
    assert wire == oracle_wire, (
        f"one-step replay wire ({len(wire)} B) differs from daemon_wire ({len(oracle_wire)} B)")


def test_paced_pass_delivers_every_edge_in_order_and_ends_cleanly(oracle_wire):
    ft = _FakeTime()
    src = ReplayDataSource(EDGE_BIN, CLK_HZ, seconds=5.0, clock=ft.clock, sleep=ft.sleep)
    assert len(src.schedule) == 50
    wire, rc = _wire(src)
    assert rc == 0, "_drain did not end cleanly"
    tags = [t for t, _ in _frames(wire)]
    assert tags[0] == proto.TAG_HELO and tags[-1] == proto.TAG_EOF
    assert tags.count(proto.TAG_HELO) == 1 and tags.count(proto.TAG_EOF) == 1
    assert tags.count(proto.TAG_EDGE_EVENTS) >= 50, (
        f"{tags.count(proto.TAG_EDGE_EVENTS)} EDGE_EVENTS frames for 50 steps: the pass was not split")
    got, exp = _edges(wire), _edges(oracle_wire)
    assert len(exp) == EDGE_BIN_WORDS
    assert len(got) == EDGE_BIN_WORDS, f"{len(got)} of {EDGE_BIN_WORDS} edge words delivered"
    first_diff = next((i for i, (g, e) in enumerate(zip(got, exp)) if g != e), None)
    assert first_diff is None, (
        f"edge {first_diff}: replay {got[first_diff]} vs daemon_wire {exp[first_diff]}")
    assert abs(sum(ft.sleeps) - 5.0) < 1e-6, f"paced sleeps sum to {sum(ft.sleeps)} s, not 5 s"


def test_pass_lasts_the_requested_time_on_the_real_clock():
    """Real clock, judged on load-independent pacing facts (DS-P3.435).

    The pass's wall time also holds the whole walk (143360 words through _drain
    and a socketpair), which a starved host stretches (nightly 2026-12-02: 7.29 s
    for 3.0 s), so the wall clock gives only the lower bound and a hang guard.
    The pacing itself is judged step by step: no step is released before its due
    time, every sleep the source asks for ends exactly at its own step's due time,
    and a step that is already late asks for none."""
    seconds = 3.0
    reads, sleeps, released = [], [], {}
    src = None

    def clock():
        t = time.monotonic()
        reads.append(t)
        return t

    def sleep(s):
        # (step being released, requested seconds, the source's last clock read)
        sleeps.append((src._step, s, reads[-1]))
        time.sleep(s)

    src = ReplayDataSource(EDGE_BIN, CLK_HZ, seconds=seconds, clock=clock, sleep=sleep)
    regbank, read_u32 = src._regbank, src._regbank.read_u32

    def recording_read_u32(offset):
        v = read_u32(offset)
        if offset == Regs.RING_COMMIT_PTR and v not in released:
            released[v] = time.monotonic()     # first time the walk sees this commit
        return v

    regbank.read_u32 = recording_read_u32
    t0 = time.monotonic()
    wire, rc = _wire(src)
    elapsed = time.monotonic() - t0
    assert rc == 0
    assert len(_edges(wire)) == EDGE_BIN_WORDS
    n = len(src.schedule)
    due = [src._t0 + seconds * (k + 1) / n for k in range(n)]
    assert elapsed >= seconds, f"pass took {elapsed:.3f} s for {seconds} s requested: released early"
    # Hang guard only: the walk on a starved host may add seconds, never 20.
    assert elapsed <= seconds + 20.0, f"pass took {elapsed:.3f} s for {seconds} s requested: hung"
    early = [(k, released.get(c), due[k]) for k, c in enumerate(src.schedule)
             if c not in released or released[c] < due[k]]
    assert not early, f"steps released before their due time (step, released, due): {early[:3]}"
    total = sum(s for _, s, _ in sleeps)
    assert total <= seconds + 1e-3, f"the source slept {total:.3f} s for a {seconds} s pass"
    # 1 us: float rounding of r + (due - r) at monotonic() magnitudes, far under one step's work.
    off = [(k, s, r + s - due[k]) for k, s, r in sleeps if s <= 0 or abs(r + s - due[k]) > 1e-6]
    assert not off, f"sleeps not ending exactly at their step's due time (step, s, end - due): {off[:3]}"


def test_cli_refuses_replay_without_serve_once(tmp_path):
    from sw.stream.__main__ import main
    dump = tmp_path / "edge.bin"
    dump.write_bytes(EDGE_BIN)
    assert main(["--source", f"replay:{dump}", "--socket", str(tmp_path / "s.sock")]) == 2


def test_cli_rejects_an_unknown_source(capsys):
    from sw.stream.__main__ import main
    with pytest.raises(SystemExit) as exc:
        main(["--source", "replay"])
    assert exc.value.code == 2
    assert "replay:DUMP" in capsys.readouterr().err
