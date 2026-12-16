# rr unknown-llm (AI-generated)
"""The one time scale of the stream: nanoseconds of the FPGA's counter since the FPGA was reset.

Edges, decoded records and the daemon's own status messages all get their time from ``FpgaTimeline``.

The FPGA has one free-running 64-bit counter. Its time reaches the daemon in two ways:

- every record and every edge batch carries the counter in its header: ``of_ticks``;
- the register ``HEARTBEAT_CNT`` counts the same clock from the same reset, so it is the low 32 bits of the counter:
  ``now`` extends it to the full counter for messages that no record belongs to.

``HEARTBEAT_CNT`` wraps every 42.9 s at 100 MHz. The first record tells which wrap the counter is in; after that the
daemon follows it. Before the first record the high bits are unknown: a status message then carries the low 32 bits
alone, which is right for the first 42.9 s after the reset and a whole number of wraps too early later.

A reset of the FPGA sets the counter to 0. It also switches every data logger off, so the daemon ends the stream then
(``DdrRingDataSource.next_batch``) and a restarted daemon begins a new one; one stream never holds two zero points.

Times use the low 48 bits of the counter, so they also return to 0 after 2^48 counts, 32.6 days at 100 MHz.
"""
from __future__ import annotations

from typing import Optional

#: Times are taken from the low 48 bits of the counter, as the edge path in C does (sw/stream/native/edge_drain.c).
COUNTER_MASK = (1 << 48) - 1
_HEARTBEAT_SPAN = 1 << 32


class FpgaTimeline:
    """Converts counter values to stream times, and knows the counter's value now."""

    #: Above a poll period and the drift of two clocks between polls, far below the 42.9 s of a wrap.
    TOLERANCE_S = 1.0

    def __init__(self, sample_clk_hz: int) -> None:
        self.ns_per_tick = 1_000_000_000 // sample_clk_hz if sample_clk_hz > 0 else 0
        self._clk_hz = max(int(sample_clk_hz), 0)
        self._now_ticks: Optional[int] = None       # full counter at _now_host_s, once a record has told the high bits
        self._now_host_s = 0.0
        self._heartbeat: Optional[int] = None
        self._heartbeat_runs = False
        self._ahead = 0                             # wraps the last record was ahead of the time followed

    def of_ticks(self, ticks: int) -> int:
        """Stream time in ns of a counter value. The only conversion in the Python code."""
        return (int(ticks) & COUNTER_MASK) * self.ns_per_tick

    def _expected(self, host_s: float) -> int:
        return self._now_ticks + int((host_s - self._now_host_s) * self._clk_hz)

    def poll(self, heartbeat: int, host_s: float) -> int:
        """Call once per tick with HEARTBEAT_CNT. Returns the stream time of this moment in ns."""
        heartbeat = int(heartbeat) & (_HEARTBEAT_SPAN - 1)
        if self._heartbeat is not None and heartbeat != self._heartbeat:
            self._heartbeat_runs = True
        self._heartbeat = heartbeat
        if self._now_ticks is None:
            return self.of_ticks(heartbeat)
        expected = self._expected(host_s)
        if self._heartbeat_runs:
            # the value with these low 32 bits that lies nearest to the expected one
            off = (heartbeat - expected) % _HEARTBEAT_SPAN
            if off >= _HEARTBEAT_SPAN // 2:
                off -= _HEARTBEAT_SPAN
            expected += off
        # A replay has no running HEARTBEAT_CNT: the time then runs on from the last record with the daemon's clock.
        self._now_ticks, self._now_host_s = expected, host_s
        return self.of_ticks(expected)

    @property
    def wrap_known(self) -> bool:
        """True once a record has told which wrap of the register the counter is in."""
        return self._now_ticks is not None

    def latest(self) -> int:
        """Stream time of the last ``poll`` or of a newer record read since, in ns. For messages about those records."""
        return self.of_ticks(self._now_ticks if self._now_ticks is not None else self._heartbeat or 0)

    def saw_record(self, ticks: int, host_s: float) -> None:
        """Call with the counter value of a record that was just read."""
        ticks = int(ticks) & COUNTER_MASK
        if self._now_ticks is not None:
            if self._heartbeat_runs:
                # poll follows the register. No record can be newer than now, so one that is says that the first record
                # named too low a wrap; two in a row must say the same, or one damaged record would move the time.
                late = ticks - self._expected(host_s) - int(self.TOLERANCE_S * self._clk_hz)
                ahead = -(-late // _HEARTBEAT_SPAN) if late > 0 else 0
                if ahead and ahead == self._ahead:
                    self._now_ticks += ahead * _HEARTBEAT_SPAN
                    ahead = 0
                self._ahead = ahead
                return
            # a replay: the time follows the records, also back to an older one
            if ticks < self._now_ticks - self.TOLERANCE_S * self._clk_hz:
                self._now_ticks = ticks
            self._now_ticks, self._now_host_s = max(ticks, self._now_ticks), host_s
            return
        full = ticks
        if self._heartbeat is not None and self._heartbeat_runs:
            # the record is older than now, by less than one wrap: the first value from it on with these low 32 bits
            age = (self._heartbeat - ticks) % _HEARTBEAT_SPAN
            if age < _HEARTBEAT_SPAN - self.TOLERANCE_S * self._clk_hz:      # else it is a moment newer than the reading
                full = ticks + age
        self._now_ticks, self._now_host_s = full, host_s
