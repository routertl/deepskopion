# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""Every time in the stream counts from one zero point: the FPGA's counter since its reset.

Before, an edge carried the counter and a decoded record the daemon's clock at the first record plus the counter
difference. One event had two times: 55.3 s as an edge and 30.9 s as a record on the DE25 (2026-12-15).
"""
from __future__ import annotations

import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import msgpack
import pytest

from sw.stream import __main__ as cli
from sw.stream import data_source, zs_msg
from sw.stream import protocol as proto
from sw.stream.ddr_mmap import FakeDdrMmap
from sw.stream.fpga_time import FpgaTimeline
from sw.stream.native import edge_frames, ring_dump
from sw.stream.regbank import FakeRegbank, Regs
from sw.stream.server import serve_fanout

CLK = 100_000_000
EVENT_TICK = 5_532_507_901          # 55.32507901 s after the reset, the second wrap of the 32-bit register
EVENT_NS = 55_325_079_010
LOW32 = 0xFFFFFFFF


class _Board(FakeRegbank):
    """The registers of a running FPGA: the commit pointer, and HEARTBEAT_CNT as the low 32 bits of its counter."""

    def __init__(self, ticks: int) -> None:
        super().__init__()
        self.commit, self.ticks, self.other = 0, ticks, {}
        self.reset_before = None        # reset the FPGA just before the next read of this register

    def reset(self) -> None:
        """What a reset of the FPGA does to these registers: the pointers and the counter start at 0."""
        self.commit, self.ticks, self.other = 0, 0, {}
        self.set(Regs.RING_READ_PTR, 0)

    def read_u32(self, offset: int) -> int:
        if offset == self.reset_before:
            self.reset_before = None
            self.reset()
        if offset == Regs.RING_COMMIT_PTR:
            return self.commit
        if offset == Regs.HEARTBEAT_CNT:
            return self.ticks & LOW32
        return self.other.get(offset, super().read_u32(offset))


class _Rig:
    """The production ring source on a fake board, with a daemon clock that has nothing to do with the FPGA's."""

    def __init__(self, native, host_s: float, ticks: int, ring_bytes: int = 1 << 20) -> None:
        self.board, self.host_s, self.ddr = _Board(ticks), host_s, FakeDdrMmap(ring_bytes)
        self.src = data_source.DdrRingDataSource(
            regbank=self.board, ddr=self.ddr, sample_clk_hz=CLK, poll_period_s=0.0, duration_s=0.0,
            write_back_read_ptr=True, clock=lambda: self.host_s, native_edge_drain=native)
        self.src.next_batch()           # the first tick only finds the read position

    def wait(self, seconds: float) -> None:
        self.host_s += seconds
        self.board.ticks += int(seconds * CLK)

    def tick(self, data: bytes = b""):
        for i in range(0, len(data)):
            self.ddr._buf[(self.board.commit + i) % self.ddr.size()] = data[i]
        self.board.commit = (self.board.commit + len(data)) % self.ddr.size()
        return self.src.next_batch()


def _wire_times(anchor_ns: int, words) -> list[int]:
    """Absolute ns of the edges of one wire frame, rebuilt the way contract 2.7.0 tells a consumer to."""
    out = []
    for word in words:
        us = anchor_ns // 1000 - (anchor_ns // 1000) % 65536 + ((word >> 8) & 0xFFFF)
        us = min((us - 65536, us, us + 65536), key=lambda t: abs(t - anchor_ns // 1000))
        out.append(us * 1000 + (word & 0xFF) * 10)
    return out


def _edge_times(batch) -> list[int]:
    return [t for anchor_ns, words in batch.wire_edge_frames() for t in _wire_times(anchor_ns, words)]


def _edge_at(tick: int) -> bytes:
    edge = zs_msg.EdgeEvent(ts_64b=tick, channel=1, s=False, f=False, e=True)
    return zs_msg.pack_edge_batch(datalogger_id=1, channel=1, events=[edge], anchor_ts=tick)


@pytest.fixture(scope="module")
def c_library(tmp_path_factory):
    so = tmp_path_factory.mktemp("native") / edge_frames.LIB_NAME
    source = Path(edge_frames.__file__).with_name("edge_drain.c")
    subprocess.run(["gcc", "-O2", "-shared", "-fPIC", "-o", str(so), str(source)], check=True)
    return edge_frames.load(so, required=True)


@pytest.fixture(params=["python", "c"])
def native(request, c_library):
    """The edge path under test: None is the walk in Python."""
    return c_library if request.param == "c" else None


@pytest.mark.parametrize("edge_first", [True, False])
def test_one_event_has_one_time_as_an_edge_and_as_a_record(native, edge_first):
    rig = _Rig(native, host_s=1000.0, ticks=EVENT_TICK + 1000)
    parts = [_edge_at(EVENT_TICK), ring_dump._uart_frame(EVENT_TICK, 0x41)]
    batch = rig.tick(b"".join(parts if edge_first else parts[::-1]))
    records = [a.ts_start_ns for a in batch.annotations if a.kind.startswith("uart")]
    assert records == [EVENT_NS]
    assert _edge_times(batch) == [EVENT_NS]


def test_a_daemon_started_later_gives_the_same_times(native):
    """Nothing depends on when the daemon started or which record it saw first."""
    times = []
    for host_s, earlier in ((3.0, b""), (9000.0, ring_dump._uart_frame(EVENT_TICK - 5_000_000, 0x40))):
        rig = _Rig(native, host_s=host_s, ticks=EVENT_TICK + 1000)
        batch = rig.tick(earlier + ring_dump._uart_frame(EVENT_TICK, 0x41))
        times.append(batch.annotations[-1].ts_start_ns)
    assert times == [EVENT_NS, EVENT_NS]


def _ring_full(rig):
    rig.board.other[Regs.DDR_BACKPRESSURE_CNT] = rig.board.other.get(Regs.DDR_BACKPRESSURE_CNT, 0) + 500
    batch = rig.tick()
    return [a for a in batch.annotations if a.kind == "loss"]


def test_a_status_message_is_on_the_scale_of_the_records(native):
    rig = _Rig(native, host_s=1000.0, ticks=EVENT_TICK + 1000)
    rig.wait(0.05)
    rig.tick(ring_dump._uart_frame(EVENT_TICK, 0x41))
    rig.wait(0.05)
    (message,) = _ring_full(rig)
    assert message.ts_start_ns == (EVENT_TICK + 1000) * 10 + 100_000_000


def test_a_status_message_without_any_record_still_counts_from_the_reset(native):
    """On an idle bus only the register is known: right for the first 42.9 s after the reset."""
    rig = _Rig(native, host_s=1000.0, ticks=2_000_000_000)
    (message,) = _ring_full(rig)
    assert message.ts_start_ns == 20_000_000_000


def test_a_resync_message_in_the_first_batch_is_beside_its_records(native):
    """A replay has no running register, and this message is about records of the same batch."""
    rig = _Rig(native, host_s=1000.0, ticks=0)
    batch = rig.tick(ring_dump._uart_frame(EVENT_TICK, 0x41) + b"\xff\xff\xff\xff" + ring_dump._uart_frame(EVENT_TICK, 0x42))
    assert [a.ts_start_ns for a in batch.annotations if a.kind == "zs_resync"] == [EVENT_NS]


def _reset_messages(caplog) -> int:
    return sum(r.message.startswith("the FPGA was reset while the daemon ran") for r in caplog.records)


@pytest.mark.parametrize("before_s", [43.0, 55.3], ids=["register-close-to-expected", "register-far-off"])
def test_a_reset_of_the_fpga_ends_the_stream(native, caplog, before_s):
    """At 43.0 s the register has just wrapped, so after a reset it reads almost what it would have read anyway."""
    tick = int(before_s * CLK)
    rig = _Rig(native, host_s=1000.0, ticks=tick)
    rig.tick(b"".join(ring_dump._uart_frame(tick, 0x41) for _ in range(40)))
    rig.wait(0.05)
    rig.board.reset()
    rig.wait(0.03)
    assert rig.tick() is None
    assert _reset_messages(caplog) == 1


@pytest.mark.parametrize("register", [Regs.RING_COMMIT_PTR, Regs.RING_WRITE_PTR, Regs.HEARTBEAT_CNT,
                                      Regs.DDR_BACKPRESSURE_CNT, Regs.RING_READ_PTR], ids=lambda r: f"before-{r:#x}")
def test_a_reset_between_two_register_reads_gives_no_old_data(native, caplog, register):
    rig = _Rig(native, host_s=1000.0, ticks=EVENT_TICK)
    rig.board.other[Regs.DDR_BACKPRESSURE_CNT] = 7
    rig.tick(b"".join(ring_dump._uart_frame(EVENT_TICK, 0x41) for _ in range(40)))
    rig.board.reset_before = register
    assert rig.tick() is None
    assert _reset_messages(caplog) == 1


def test_a_reset_while_a_batch_is_decoded_keeps_the_batch_and_then_ends(native, caplog):
    """The pointer write at the end of the tick must not hide the reset from the next one."""
    rig = _Rig(native, host_s=1000.0, ticks=EVENT_TICK)
    rig.tick(ring_dump._uart_frame(EVENT_TICK, 0x41))
    read_bytes = rig.ddr.read_bytes

    def reset_during_the_read(*args):
        data = read_bytes(*args)
        rig.board.reset()
        return data
    rig.ddr.read_bytes = reset_during_the_read
    batch = rig.tick(ring_dump._uart_frame(EVENT_TICK + 5, 0x42))
    assert [a.ts_start_ns for a in batch.annotations] == [EVENT_NS + 50]
    assert rig.src.next_batch() is None
    assert _reset_messages(caplog) == 1


def test_another_tool_that_moves_the_read_pointer_does_not_end_the_stream(native, caplog):
    rig = _Rig(native, host_s=1000.0, ticks=EVENT_TICK)
    rig.tick(ring_dump._uart_frame(EVENT_TICK, 0x41))
    rig.board.set(Regs.RING_READ_PTR, 4)
    assert rig.tick() is not None
    assert len(rig.tick(ring_dump._uart_frame(EVENT_TICK + 5, 0x42)).annotations) == 1
    assert _reset_messages(caplog) == 0


def test_one_bad_read_of_the_pointer_does_not_end_the_stream(native, caplog):
    rig = _Rig(native, host_s=1000.0, ticks=EVENT_TICK)
    rig.tick(ring_dump._uart_frame(EVENT_TICK, 0x41))
    read_u32, bad = rig.board.read_u32, [0]
    rig.board.read_u32 = lambda o: bad.pop() if o == Regs.RING_READ_PTR and bad else read_u32(o)
    assert rig.tick() is not None
    assert not bad and _reset_messages(caplog) == 0


def test_a_pointer_that_wrapped_to_zero_is_not_a_reset(native, caplog):
    """Four records fill this ring exactly, so the daemon itself writes 0."""
    frame = len(ring_dump._uart_frame(0, 0))
    rig = _Rig(native, host_s=1000.0, ticks=EVENT_TICK, ring_bytes=4 * frame)
    written = []
    for k in range(9):
        assert len(rig.tick(ring_dump._uart_frame(EVENT_TICK + k, 0x41)).annotations) == 1
        written.append(rig.board.read_u32(Regs.RING_READ_PTR))
        assert rig.tick() is not None
    assert written == [frame, 2 * frame, 3 * frame, 0] * 2 + [frame]
    assert _reset_messages(caplog) == 0


def _connect(path, alive, deadline) -> socket.socket:
    """A connection to the daemon, as soon as it accepts one. Its socket file exists a moment earlier."""
    while True:
        assert alive(), "the daemon ended before it accepted a client"
        assert time.monotonic() < deadline, "the daemon did not start"
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            conn.connect(str(path))
            return conn
        except (FileNotFoundError, ConnectionRefusedError):
            conn.close()
            time.sleep(0.01)


def test_after_a_reset_the_client_gets_the_end_message_and_the_daemon_its_own_exit_code(tmp_path, monkeypatch, caplog):
    """The whole daemon, started as the start script starts it, with the registers and the ring replaced."""
    board, ring, path, code = _Board(EVENT_TICK), FakeDdrMmap(1 << 16), tmp_path / "s.sock", []
    seeded, write_u32 = threading.Event(), board.write_u32

    def write_and_tell(offset, value):
        write_u32(offset, value)
        if offset == Regs.RING_READ_PTR:
            seeded.set()
    board.write_u32 = write_and_tell
    board.set(Regs.RING_BASE_LOW, 0x1000_0000)
    board.set(Regs.RING_BYTES, 1 << 16)
    # A subclass, so the constants stay for the parser. Replacing __new__ on the class itself can't be undone: Python
    # then refuses the arguments of every later MmioRegbank(...) in this process.
    monkeypatch.setattr(cli, "MmioRegbank", type("_FakeMmio", (cli.MmioRegbank,), {"__new__": lambda *_, **__: board}))
    monkeypatch.setattr(cli, "RealDdrMmap", lambda **_: ring)
    monkeypatch.setattr(cli, "_configure_logging", lambda _args: lambda _text: None)
    daemon = threading.Thread(daemon=True, target=lambda: code.append(cli.main(
        ["--source", "ddr", "--socket", str(path), "--drain-mode", "poll", "--native-edge-drain", "off"])))
    daemon.start()
    deadline = time.monotonic() + 20
    tags = []
    with _connect(path, daemon.is_alive, deadline) as conn:
        conn.settimeout(10)
        unpacker = msgpack.Unpacker(raw=False)
        while data := conn.recv(65536):
            assert time.monotonic() < deadline, "the stream did not end after the reset"
            unpacker.feed(data)
            for tag, _ in unpacker:
                tags.append(tag)
                if tag == proto.TAG_HELO:
                    conn.sendall(proto.pack_frame(proto.TAG_HELO_OK, {}))
                    # A record written before the daemon's first look at the ring is old history, and it skips that.
                    assert seeded.wait(10), "the daemon did not look at the ring"
                    frame = ring_dump._uart_frame(EVENT_TICK, 0x41)
                    ring._buf[:len(frame)] = frame
                    board.commit = len(frame)
                elif tag == proto.TAG_ANNOTATIONS:
                    board.reset()
    daemon.join(10)
    assert proto.TAG_ANNOTATIONS in tags and tags[-1] == proto.TAG_EOF
    assert code == [cli.EXIT_FPGA_RESET] and cli.EXIT_FPGA_RESET not in (0, 1, 2)
    assert _reset_messages(caplog) == 1
    assert "/etc/init.d/S99deepskopion-stream restart" in caplog.text


def test_a_slow_client_gets_the_end_message_before_the_daemon_process_exits(tmp_path):
    """A real process: in a test thread the send threads would live on and hide the loss."""
    path = tmp_path / "s.sock"
    daemon = subprocess.Popen([sys.executable, "-m", "sw.stream", "--source", "stub", "--annotations", "--rate", "2000000",
                               "--samples-per-batch", "20000", "--duration", "1.5", "--socket", str(path)],
                              cwd=Path(cli.__file__).parents[2], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 30
        tags, received = [], 0
        with _connect(path, lambda: daemon.poll() is None, deadline) as conn:
            conn.settimeout(20)
            buffered = conn.getsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF)
            conn.sendall(proto.pack_frame(proto.TAG_HELO_OK, {}))
            time.sleep(4)               # the source has ended and the daemon wants to exit; its socket buffer is full
            unpacker = msgpack.Unpacker(raw=False, max_buffer_size=1 << 28)
            while data := conn.recv(1 << 20):
                received += len(data)
                unpacker.feed(data)
                tags += [tag for tag, _ in unpacker]
        assert tags[-1] == proto.TAG_EOF
        assert received > 2 * buffered, "too little data: nothing was waiting when the daemon ended"
        assert daemon.wait(20) == 0
    finally:
        daemon.kill()
        daemon.wait()


def test_an_idle_ring_at_offset_zero_is_not_a_reset(native, caplog):
    rig = _Rig(native, host_s=1000.0, ticks=0)
    for _ in range(5):
        rig.wait(0.05)
        assert rig.tick() is not None
    assert _reset_messages(caplog) == 0


def test_a_loss_in_the_batch_of_the_first_record_has_the_full_time(native):
    """The loss is found before the first record tells the wrap of the register."""
    rig = _Rig(native, host_s=1000.0, ticks=EVENT_TICK + 1000)
    rig.wait(0.05)
    rig.board.other[Regs.DDR_BACKPRESSURE_CNT] = 500
    batch = rig.tick(ring_dump._uart_frame(EVENT_TICK, 0x41))
    assert [a.ts_start_ns for a in batch.annotations if a.kind == "loss"] == [(EVENT_TICK + 1000) * 10 + 50_000_000]


class _Paced:
    """The rig as the source of the real server: the event's edge and record in the first batch, then idle batches."""

    def __init__(self, rig) -> None:
        self.rig, self.n, self.stop = rig, 0, threading.Event()

    def __getattr__(self, name):
        return getattr(self.rig.src, name)

    def next_batch(self):
        if self.stop.is_set():
            return None
        self.n += 1
        time.sleep(0.01)
        return self.rig.tick(_edge_at(EVENT_TICK) + ring_dump._uart_frame(EVENT_TICK, 0x41) if self.n == 1 else b"")


def _client_times(path) -> tuple[list[int], list[int]]:
    """(edge times, uart record times) one client of the running server receives."""
    edges, records = [], []
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.connect(str(path))
        conn.settimeout(5)
        unpacker = msgpack.Unpacker(raw=False)
        while not (edges and records):
            unpacker.feed(conn.recv(65536) or pytest.fail("the server closed the connection"))
            for tag, body in unpacker:
                if tag == proto.TAG_HELO:
                    conn.sendall(proto.pack_frame(proto.TAG_HELO_OK, {}))
                elif tag == proto.TAG_EDGE_EVENTS:
                    edges += _wire_times(body["anchor_ns"], body["words"])
                elif tag == proto.TAG_ANNOTATIONS:
                    records += [a["ts_start"] for a in body["annotations"] if a["kind"].startswith("uart")]
    return sorted(set(edges)), sorted(set(records))


def test_a_client_that_joins_late_gets_the_same_one_time(native, tmp_path):
    """Both clients join after the event, the second one a while after the first: the server replays it to each."""
    source = _Paced(_Rig(native, host_s=1000.0, ticks=EVENT_TICK + 1000))
    path = tmp_path / "s.sock"
    server = threading.Thread(target=serve_fanout, args=(path, source), daemon=True,
                              kwargs={"connect_timeout_s": 0.2, "backfill_frames": 64, "max_connections": 2})
    server.start()
    try:
        deadline = time.monotonic() + 20
        while source.n < 5 or not path.exists():
            assert server.is_alive() and time.monotonic() < deadline, "the server did not start"
            time.sleep(0.01)
        first = _client_times(path)
        time.sleep(0.5)
        assert first == _client_times(path) == ([EVENT_NS], [EVENT_NS])
    finally:
        source.stop.set()
        server.join(5)


# -- the time scale alone ---------------------------------------------------------------------------------------------

def _running(ticks: int, record: int) -> FpgaTimeline:
    t = FpgaTimeline(CLK)
    t.poll((ticks - 1000) & LOW32, 0.0)
    t.poll(ticks & LOW32, 0.00001)
    t.saw_record(record, 0.00001)
    return t


def test_the_time_now_follows_the_counter_through_the_wraps_of_the_register():
    t = _running(EVENT_TICK, EVENT_TICK - 500)
    for k in range(1, 2000):                    # 200 s, more than four wraps, with a daemon clock 100 ppm too slow
        ticks = EVENT_TICK + k * CLK // 10
        assert t.poll(ticks & LOW32, 0.00001 + k * 0.1 * 0.9999) == ticks * 10


def test_an_old_first_record_still_gives_the_right_wrap():
    """A backlog: the first record is 40 s old when the daemon reads it."""
    t = _running(EVENT_TICK, EVENT_TICK - 40 * CLK)
    assert t.poll((EVENT_TICK + CLK) & LOW32, 1.00001) == (EVENT_TICK + CLK) * 10


@pytest.mark.parametrize("age_s", [42.5, 45.0, 100.0])
def test_a_first_record_older_than_a_wrap_is_corrected_by_the_next_ones(age_s):
    now = 160 * CLK
    t = _running(now, now - int(age_s * CLK))
    for k in (1, 2):
        t.saw_record(now - 1000 + k, 0.00001)
    assert t.poll((now + CLK) & LOW32, 1.00001) == (now + CLK) * 10


def test_a_record_newer_than_the_register_reading_is_not_one_wrap_old():
    t = _running(EVENT_TICK, EVENT_TICK + 300)
    assert t.poll((EVENT_TICK + CLK) & LOW32, 1.00001) == (EVENT_TICK + CLK) * 10


def test_a_damaged_record_does_not_move_the_time():
    t = _running(EVENT_TICK, EVENT_TICK - 500)
    for damaged in (1 << 46, 12, 1 << 47, EVENT_TICK + 600 * CLK):
        t.saw_record(damaged, 0.00001)
    assert t.poll((EVENT_TICK + CLK) & LOW32, 1.00001) == (EVENT_TICK + CLK) * 10


def test_a_replay_without_a_running_register_follows_the_records():
    t = FpgaTimeline(CLK)
    t.poll(0, 0.0)
    t.saw_record(EVENT_TICK, 0.0)
    assert t.poll(0, 0.0) == EVENT_NS
    t.saw_record(EVENT_TICK + 4_000, 0.0)
    assert t.poll(0, 0.0) == EVENT_NS + 40_000


def test_the_c_code_and_the_python_code_convert_alike(c_library):
    """The C walk multiplies by itself; its edge times equal FpgaTimeline's over the full 48 bits."""
    for tick in (0, 1, EVENT_TICK, (1 << 47) + 12345, (1 << 48) - 1):
        rig = _Rig(c_library, host_s=5.0, ticks=tick)
        assert _edge_times(rig.tick(_edge_at(tick))) == [FpgaTimeline(CLK).of_ticks(tick)], tick
