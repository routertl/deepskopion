# rr unknown-llm (AI-generated)
"""DS-P2.445: the daemon log survives a power cut.

MEASURED on the DE25: /var/log/deepskopion-stream.log was written only through
a shell `>>` redirect, and lines written up to ~30 s before an outlet power cut
were lost or read back as NUL bytes. These tests pin the desk half of the fix:

* DurableLogHandler fsyncs every record before emit returns, and the line is
  already in the file when fsync runs (os.fsync replaced by a recorder);
* `python -m sw.stream --log-file PATH` sends its log records AND its own
  stderr messages to PATH, not to stderr;
* an uncaught exception, in the main thread or in another thread, lands in
  the file with its traceback, fsynced, and the previous hook still runs;
* every log call the drain loop can repeat on each tick is rate-limited, so a
  persistent failure produces a bounded number of fsynced records.
"""
from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from sw.stream import protocol as proto
from sw.stream import server
from sw.stream.data_source import Annotation, Batch, EyeSweepDataSource, Sample
from sw.stream.ddr_mmap import FakeDdrMmap
from sw.stream.eye_sweep import FreqProfile
from sw.stream.regbank import FakeRegbank, Regs
from sw.stream.tests.test_ddr_ring_data_source import _clean_uart_byte, _make_source, _MirrorRegbank

_REPO = Path(__file__).resolve().parents[3]
_RUN_TIMEOUT_S = 60


def _dl():
    """sw.stream.durable_log, imported per test so each test fails on its own
    assertion (not a collection error) where the module is missing."""
    from sw.stream import durable_log
    return durable_log


# ---------------------------------------------------------------------------
# (b) the handler: one fsync per record, before emit returns, line already written
# ---------------------------------------------------------------------------

@pytest.fixture
def fsync_calls(monkeypatch):
    """Replace os.fsync with a recorder of (inode, size at call time, file bytes at call time)."""
    calls = []
    real_fsync = os.fsync

    def _record(fd):
        st = os.fstat(fd)
        with open(f"/proc/self/fd/{fd}", "rb") as fh:
            content = fh.read()
        calls.append((st.st_ino, st.st_size, content))
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", _record)
    return calls


def _record(msg, level=logging.WARNING, exc_info=None):
    return logging.LogRecord("t", level, __file__, 1, msg, None, exc_info)


def test_each_record_is_fsynced_before_emit_returns_with_the_line_already_written(tmp_path, fsync_calls):
    durable_log = _dl()
    path = tmp_path / "daemon.log"
    h = durable_log.DurableLogHandler(path)
    h.setFormatter(logging.Formatter(durable_log.LOG_FORMAT))
    try:
        h.handle(_record("first line"))
        assert len(fsync_calls) == 1, "one fsync per record, called inside emit"
        ino, size, content = fsync_calls[0]
        assert ino == path.stat().st_ino
        assert content == b"[ds-stream] first line\n"
        assert size == 23

        h.handle(_record("second"))
        assert len(fsync_calls) == 2
        assert fsync_calls[1][2] == b"[ds-stream] first line\n[ds-stream] second\n"
        assert fsync_calls[1][1] == 42
    finally:
        h.close()
    assert path.read_bytes() == b"[ds-stream] first line\n[ds-stream] second\n"


def test_write_line_is_unformatted_and_fsynced(tmp_path, fsync_calls):
    durable_log = _dl()
    path = tmp_path / "daemon.log"
    h = durable_log.DurableLogHandler(path)
    h.setFormatter(logging.Formatter(durable_log.LOG_FORMAT))
    try:
        h.write_line("ddr source: edge frames walked and packed in Python")
    finally:
        h.close()
    assert [c[2] for c in fsync_calls] == [b"ddr source: edge frames walked and packed in Python\n"]


def test_the_file_is_appended_not_truncated(tmp_path):
    durable_log = _dl()
    path = tmp_path / "daemon.log"
    path.write_bytes(b"python3 self-test output\n")
    h = durable_log.DurableLogHandler(path)
    try:
        h.handle(_record("daemon line"))
    finally:
        h.close()
    assert path.read_bytes() == b"python3 self-test output\ndaemon line\n"


def test_a_failing_fsync_goes_to_handle_error_and_does_not_raise(tmp_path, monkeypatch):
    durable_log = _dl()
    def _fail(fd):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(os, "fsync", _fail)
    h = durable_log.DurableLogHandler(tmp_path / "daemon.log")
    handled = []
    monkeypatch.setattr(h, "handleError", lambda record: handled.append(record.getMessage()))
    try:
        h.handle(_record("kept going"))
        h.write_line("stderr message")
    finally:
        h.close()
    assert handled == ["kept going", "stderr message"]


# ---------------------------------------------------------------------------
# (c) python -m sw.stream --log-file PATH: records go to the file, not stderr
# ---------------------------------------------------------------------------

def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _run_daemon(*extra):
    """The real CLI as S99 runs it, on the stub source for a short duration (no consumer)."""
    cmd = [sys.executable, "-m", "sw.stream", "--source", "stub", "--duration", "0.3",
           "--listen", f"127.0.0.1:{_free_port()}", "--events-listen", "", "-v", *extra]
    return subprocess.run(cmd, cwd=_REPO, capture_output=True, text=True, timeout=_RUN_TIMEOUT_S,
                          check=False, stdin=subprocess.DEVNULL)


def test_without_log_file_the_log_is_on_stderr_as_before(tmp_path):
    """Control: the stderr assertion below can see these lines when they are there."""
    proc = _run_daemon()
    assert proc.returncode == 0, proc.stderr
    assert "[ds-stream] listening on 127.0.0.1:" in proc.stderr
    assert "─" * 60 in proc.stderr


def test_log_file_routes_records_and_stderr_messages_to_the_file_not_stderr(tmp_path):
    log = tmp_path / "deepskopion-stream.log"
    proc = _run_daemon("--log-file", str(log))
    assert proc.returncode == 0, proc.stderr
    text = log.read_text(encoding="utf-8")
    # a logging record (server.serve_fanout, INFO under -v) ...
    assert "[ds-stream] listening on 127.0.0.1:" in text
    assert "[ds-stream] drainer: source exhausted; EOF broadcast" in text
    # ... and a line main() used to print to stderr (the boot banner rule).
    assert "─" * 60 in text
    assert "[ds-stream]" not in proc.stderr, proc.stderr
    assert "─" * 60 not in proc.stderr, proc.stderr


# ---------------------------------------------------------------------------
# (d) uncaught exceptions land in the file with their traceback, fsynced
# ---------------------------------------------------------------------------

@pytest.fixture
def hooks(monkeypatch):
    """Previous hooks that only record, restored after the test by monkeypatch."""
    seen = {"sys": [], "thread": []}
    monkeypatch.setattr(sys, "excepthook", lambda t, v, tb: seen["sys"].append(v))
    monkeypatch.setattr(threading, "excepthook", lambda args: seen["thread"].append(args.exc_value))
    return seen


def _raise_in_thread(exc):
    def _boom():
        raise exc
    t = threading.Thread(target=_boom, name="ds-test-thread")
    t.start()
    t.join()


def test_main_thread_exception_is_logged_with_traceback_and_fsynced(tmp_path, hooks, fsync_calls):
    durable_log = _dl()
    path = tmp_path / "daemon.log"
    h = durable_log.DurableLogHandler(path)
    h.setFormatter(logging.Formatter(durable_log.LOG_FORMAT))
    try:
        durable_log.install_excepthooks(h)
        boom = ValueError("boom-main")
        try:
            raise boom
        except ValueError:
            sys.excepthook(*sys.exc_info())
    finally:
        h.close()
    text = path.read_text(encoding="utf-8")
    assert "[ds-stream] uncaught exception in the main thread\nTraceback (most recent call last):\n" in text
    assert text.endswith("ValueError: boom-main\n")
    assert len(fsync_calls) == 1 and fsync_calls[0][2] == text.encode("utf-8")
    assert hooks["sys"] == [boom], "the previous sys.excepthook must still run"


def test_thread_exception_is_logged_with_traceback_and_fsynced(tmp_path, hooks, fsync_calls):
    durable_log = _dl()
    path = tmp_path / "daemon.log"
    h = durable_log.DurableLogHandler(path)
    h.setFormatter(logging.Formatter(durable_log.LOG_FORMAT))
    try:
        durable_log.install_excepthooks(h)
        boom = RuntimeError("boom-thread")
        _raise_in_thread(boom)
        _raise_in_thread(SystemExit(0))
    finally:
        h.close()
    text = path.read_text(encoding="utf-8")
    assert "[ds-stream] uncaught exception in thread ds-test-thread\nTraceback (most recent call last):\n" in text
    assert text.endswith("RuntimeError: boom-thread\n")
    assert text.count("uncaught exception") == 1, "SystemExit in a thread is not an error"
    assert len(fsync_calls) == 1
    assert [type(e) for e in hooks["thread"]] == [RuntimeError, SystemExit]


def test_cli_log_file_installs_both_hooks(tmp_path, hooks):
    """main()'s own logging setup, not just the helper: with --log-file a thread
    exception and a main-thread exception both reach the file."""
    from sw.stream import __main__ as cli
    path = tmp_path / "daemon.log"
    root = logging.getLogger()
    before = (root.level, list(root.handlers))
    cli._configure_logging(cli._build_parser().parse_args(["--log-file", str(path)]))
    try:
        _raise_in_thread(RuntimeError("cli-thread"))
        try:
            raise KeyError("cli-main")
        except KeyError:
            sys.excepthook(*sys.exc_info())
    finally:
        for h in [h for h in root.handlers if h not in before[1]]:
            root.removeHandler(h)
            h.close()
        root.setLevel(before[0])
    text = path.read_text(encoding="utf-8")
    assert "uncaught exception in thread ds-test-thread" in text and "RuntimeError: cli-thread" in text
    assert "uncaught exception in the main thread" in text and "KeyError: 'cli-main'" in text


def test_an_uncaught_exception_in_the_daemon_lands_in_the_log_file(tmp_path):
    """End to end: an exception main() does not catch (the --capture-edges file
    cannot be created) is in the --log-file with its traceback."""
    log = tmp_path / "deepskopion-stream.log"
    proc = _run_daemon("--log-file", str(log),
                       "--capture-edges", str(tmp_path / "no-such-dir" / "edges.jsonl"))
    assert proc.returncode == 1
    text = log.read_text(encoding="utf-8")
    assert "[ds-stream] uncaught exception in the main thread\nTraceback (most recent call last):\n" in text
    assert "FileNotFoundError" in text


# ---------------------------------------------------------------------------
# Drain hot path: a repeated failure produces a bounded number of records
# ---------------------------------------------------------------------------

def test_rate_limiter_logs_first_then_counts_then_reports_the_count():
    durable_log = _dl()
    now = [100.0]
    lim = durable_log.LogRateLimiter(interval_s=10.0, clock=lambda: now[0])
    log = logging.getLogger("ds445.limiter")
    records = []

    class _Keep(logging.Handler):
        def emit(self, record):
            records.append((record.levelno, record.getMessage()))

    keep = _Keep()
    log.addHandler(keep)
    log.propagate = False
    try:
        assert lim.log(log, logging.WARNING, "write failed: %s", "EIO") is True
        for _ in range(5):
            now[0] += 1.0
            assert lim.log(log, logging.WARNING, "write failed: %s", "EIO") is False
        now[0] = 110.0
        assert lim.log(log, logging.WARNING, "write failed: %s", "EIO") is True
    finally:
        log.removeHandler(keep)
        log.propagate = True
    assert records == [(logging.WARNING, "write failed: EIO"),
                       (logging.WARNING, "write failed: EIO (5 more suppressed since the last report)")]


def _messages(caplog, needle):
    return [r.getMessage() for r in caplog.records if needle in r.getMessage()]


class _ReadPtrWriteFails(_MirrorRegbank):
    def write_u32(self, offset, value):
        if offset == Regs.RING_READ_PTR:
            raise OSError(5, "Input/output error")
        super().write_u32(offset, value)


def test_a_persistent_read_ptr_write_back_failure_is_logged_once_not_per_tick(caplog):
    ddr = FakeDdrMmap(8192)
    rb = _ReadPtrWriteFails()
    src = _make_source(rb, ddr)
    ofs = 0
    with caplog.at_level(logging.WARNING, logger="sw.stream.data_source"):
        src.next_batch()        # seed
        for i in range(50):
            frame = _clean_uart_byte(ts=1000 + i)
            ddr.write_bytes(ofs, frame)
            ofs += len(frame)
            rb.set(Regs.RING_WRITE_PTR, ofs // 4)
            src.next_batch()
    msgs = _messages(caplog, "RING_READ_PTR write-back failed")
    assert msgs == ["RING_READ_PTR write-back failed: [Errno 5] Input/output error"], msgs


class _EyeBusDead(FakeRegbank):
    def read_u32(self, offset):
        raise RuntimeError("bus error")

    def write_u32(self, offset, value):
        raise RuntimeError("bus error")


def test_a_persistent_eye_measure_failure_is_logged_once_not_per_cell(caplog):
    src = EyeSweepDataSource(_EyeBusDead(), freqs=[FreqProfile(sel=0, hz=50_000_000)],
                             phases=list(range(32)), loop=False, poll_timeout_s=0.01)
    with caplog.at_level(logging.WARNING, logger="sw.stream.data_source"):
        cells = 0
        while src.next_batch() is not None:
            cells += 1
    assert cells == 32
    msgs = _messages(caplog, "eye-scan: measure(")
    assert msgs == ["eye-scan: measure(f=0 phi=0) failed: bus error"], msgs


def test_a_persistent_eye_max_freq_scan_failure_is_logged_once_not_per_frequency(caplog):
    freqs = [FreqProfile(sel=i, hz=25_000_000 * (i + 1)) for i in range(10)]
    src = EyeSweepDataSource(_EyeBusDead(), freqs=freqs, phases=[0], loop=False,
                             poll_timeout_s=0.01, max_freq=True)
    with caplog.at_level(logging.WARNING, logger="sw.stream.data_source"):
        ticks = 0
        while src.next_batch() is not None:
            ticks += 1
    assert ticks == 10
    msgs = _messages(caplog, "eye max-freq: scan(")
    assert msgs == ["eye max-freq: scan(f=0) failed: bus error"], msgs


class _RefuseEverything:
    """A conformance guard that accepts the priming HELO / HELO_OK and refuses every batch frame."""
    native_full_checked = 0
    native_header_checked = 0
    native_full_every = 1

    def check(self, tag, payload, direction="p2c"):
        if direction == "c2p" or tag == proto.TAG_HELO:
            return None
        return f"forced violation on tag {tag}"

    def check_native_edge_frame(self, *args):
        return "forced violation on a native edge frame"


class _Scripted:
    def __init__(self, batches):
        self._batches = list(batches)

    def sample_clk_hz(self):
        return 100_000_000

    def next_batch(self):
        return self._batches.pop(0) if self._batches else None


def _violating_batch(i):
    b = Batch(samples=[Sample(ts_ns=1000 * i, packed_value=0)],
              annotations=[Annotation(channel_id=100, ts_start_ns=1000 * i, ts_end_ns=1000 * i + 1,
                                      kind="uart_byte", text="x")])
    b.add_edge(0x1234, 1000 * i)
    return b


def test_a_persistent_batch_refusal_is_logged_once_per_site_not_per_batch(caplog, monkeypatch):
    monkeypatch.setattr(server, "LiveConformanceGuard", _RefuseEverything)
    hub = server._Hub(backfill_frames=8)
    with caplog.at_level(logging.ERROR, logger="sw.stream.server"):
        server._drainer_loop(_Scripted([_violating_batch(i) for i in range(50)]), hub, threading.Event())
    for kind, tag in (("SAMPLES", proto.TAG_SAMPLES), ("ANNOTATIONS", proto.TAG_ANNOTATIONS),
                      ("EDGE_EVENTS", proto.TAG_EDGE_EVENTS)):
        msgs = _messages(caplog, f"drainer: refusing {kind} batch")
        assert msgs == [f"drainer: refusing {kind} batch — not broadcast (contract violation): "
                        f"forced violation on tag {tag}"], msgs


class _BrokenEncoder:
    def annotation(self, a):
        raise ValueError("encoder broke")

    def edges(self, words, anchor_ns):
        raise ValueError("encoder broke")


class _EdgeMatcher:
    def matches(self, event):
        return True

    def wants_kind(self, kind):
        return True


class _Sub:
    matcher = _EdgeMatcher()

    def offer(self, event):
        pass


def test_a_persistent_events_lane_failure_is_logged_once_per_site_not_per_batch(caplog):
    hub = server._EventHub(_BrokenEncoder())
    hub.register(_Sub())
    ann = Annotation(channel_id=100, ts_start_ns=1, ts_end_ns=2, kind="uart_byte", text="x")
    with caplog.at_level(logging.ERROR, logger="sw.stream.server"):
        for _ in range(50):
            hub.publish_annotations([ann])
            hub.publish_edges([0x1234], 0)
    assert _messages(caplog, "annotation batch not published") == [
        "events lane: annotation batch not published: encoder broke"]
    assert _messages(caplog, "edge batch not published") == [
        "events lane: edge batch not published: encoder broke"]
