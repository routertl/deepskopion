# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: MPL-2.0
"""Durable daemon log (DS-P2.445).

MEASURED on the DE25: /var/log/deepskopion-stream.log was written through a
shell `>>` redirect, and lines written up to ~30 s before an outlet power cut
were lost or read back as NUL bytes. A redirect leaves every line in the page
cache until the kernel writes it back; nothing forced it to storage.

DurableLogHandler writes each record with one O_APPEND write and calls
os.fsync on the descriptor before emit() returns, so a line the daemon has
logged is on storage by the time the next statement runs.

install_excepthooks routes an uncaught exception, in the main thread or any
other thread, through the same handler (with its traceback) and then calls
the hook that was installed before, so the stderr copy is kept.

LogRateLimiter bounds a log call that can repeat on every drain tick: with an
fsync per record, an error logged on each tick would slow the drain loop.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from typing import Callable, Optional

#: Same line format the daemon has always used on stderr.
LOG_FORMAT = "[ds-stream] %(message)s"


class DurableLogHandler(logging.Handler):
    """A logging.Handler that appends each record to a file and fsyncs it.

    The file is opened O_WRONLY | O_APPEND | O_CREAT. Each record is formatted,
    a newline is added, the bytes go out with os.write (no user-space buffer,
    so there is nothing to flush), and os.fsync(fd) runs before emit returns.
    A failed write or fsync goes to Handler.handleError, never to the caller.
    """

    def __init__(self, path, level: int = logging.NOTSET) -> None:
        super().__init__(level)
        self.path = os.fspath(path)
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_CLOEXEC", 0)
        self._fd: Optional[int] = os.open(self.path, flags, 0o644)

    def _write_durably(self, text: str) -> None:
        """Write `text` plus a newline and fsync. Caller holds the handler lock."""
        if self._fd is None:
            raise ValueError(f"{self.path}: durable log handler is closed")
        data = (text + "\n").encode("utf-8", errors="replace")
        view = memoryview(data)
        while view:
            written = os.write(self._fd, view)
            view = view[written:]
        os.fsync(self._fd)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._write_durably(self.format(record))
        except RecursionError:
            raise
        except Exception:  # noqa: BLE001 - logging.Handler contract: report, never raise
            self.handleError(record)

    def write_line(self, text: str) -> None:
        """Write one unformatted line durably (for the daemon's stderr messages,
        which carry their own prefix). Errors go to handleError, as for emit."""
        record = logging.LogRecord("sw.stream", logging.WARNING, __file__, 0, text, None, None)
        self.acquire()
        try:
            self._write_durably(text)
        except RecursionError:
            raise
        except Exception:  # noqa: BLE001 - logging.Handler contract: report, never raise
            self.handleError(record)
        finally:
            self.release()

    def close(self) -> None:
        self.acquire()
        try:
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None
        finally:
            self.release()
        super().close()


def install_excepthooks(handler: logging.Handler) -> None:
    """Log every uncaught exception (main thread: sys.excepthook; other
    threads: threading.excepthook) with its traceback through `handler`, then
    call the hook that was installed before. SystemExit in a thread is not
    logged, as the default threading hook does not report it either."""
    prev_sys_hook = sys.excepthook
    prev_thread_hook = threading.excepthook

    def _emit(msg: str, exc_info) -> None:
        record = logging.LogRecord("sw.stream", logging.CRITICAL, __file__, 0, msg, None, exc_info)
        handler.handle(record)

    def _sys_hook(exc_type, exc_value, exc_tb) -> None:
        try:
            _emit("uncaught exception in the main thread", (exc_type, exc_value, exc_tb))
        finally:
            prev_sys_hook(exc_type, exc_value, exc_tb)

    def _thread_hook(args) -> None:
        try:
            if args.exc_type is not SystemExit:
                name = args.thread.name if args.thread is not None else "?"
                _emit(f"uncaught exception in thread {name}",
                      (args.exc_type, args.exc_value, args.exc_traceback))
        finally:
            prev_thread_hook(args)

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


class LogRateLimiter:
    """Bound a log call that can repeat on every tick.

    The first call logs exactly what it is given. Further calls within
    `interval_s` of the last logged one are counted, not logged. The first call
    after the interval logs again and appends how many were suppressed. One
    instance per call site.
    """

    def __init__(self, interval_s: float = 10.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._interval_s = interval_s
        self._clock = clock
        self._last: Optional[float] = None
        self._suppressed = 0
        self._lock = threading.Lock()

    @property
    def suppressed(self) -> int:
        return self._suppressed

    def log(self, logger: logging.Logger, level: int, msg: str, *args) -> bool:
        """Log (or count) one occurrence; return True when a record was logged."""
        with self._lock:
            now = self._clock()
            if self._last is not None and now - self._last < self._interval_s:
                self._suppressed += 1
                return False
            suppressed, self._suppressed = self._suppressed, 0
            self._last = now
        if suppressed:
            msg = msg + " (%d more suppressed since the last report)"
            args = args + (suppressed,)
        logger.log(level, msg, *args, stacklevel=2)
        return True
