# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P2.451: serve a recorded DDR ring dump once, live, through the daemon's own path.

``ReplayDataSource`` puts the dump in a fake DDR ring and walks it with the
production ``DdrRingDataSource`` (the same walk, guard and packing as
``--source ddr``), so the consumer receives what the daemon would send for that
ring. The only difference from a live ring is WHEN the bytes become visible: the
ring's commit pointer advances in frame-aligned steps spread evenly over
``seconds``, so a 0.3 s drain lasts as long as a viewer needs to watch it.

One pass only. Edge times come from the dump itself, never from the clock, and
the dump is never repeated or shifted: a desk recording of the same dump (a
``.rec``) must still compare edge for edge.

The pass starts at the first ``next_batch()`` call. Under ``serve_one`` that is
the moment the consumer finishes its handshake; the daemon therefore requires
``--serve-once`` for this source.
"""
from __future__ import annotations

import time
from typing import Callable, List, Optional

from . import data_source, zs_msg
from .ddr_mmap import FakeDdrMmap
from .regbank import FakeRegbank, Regs

#: Steps per second of pass. 10 gives the viewer new edges every 100 ms.
DEFAULT_STEPS_PER_SECOND = 10


class _CommitRegbank(FakeRegbank):
    """A regbank whose RING_COMMIT_PTR is set by the replay."""

    def __init__(self) -> None:
        super().__init__()
        self.commit = 0

    def read_u32(self, offset: int) -> int:
        if offset == Regs.RING_COMMIT_PTR:
            return self.commit
        return super().read_u32(offset)


def frame_ends(dump: bytes) -> List[int]:
    """Byte offset just past each zs_msg frame of *dump*, in order.

    A word that is not a frame header (bad magic, a truncated tail) ends the walk
    there; the remaining bytes are still committed by the last step, so the
    production walk sees and judges them exactly as it would on a ring."""
    ends, ofs = [], 0
    while ofs + zs_msg.HEADER_SIZE <= len(dump):
        try:
            size = zs_msg.parse_header(dump, ofs).total_size
        except ValueError:      # bad magic or a short tail: the split stops here
            break
        if size <= 0 or ofs + size > len(dump):
            break
        ofs += size
        ends.append(ofs)
    return ends


def commit_schedule(dump: bytes, steps: int) -> List[int]:
    """Frame-aligned commit offsets, one per step, the last one ``len(dump)``.

    Step k commits up to the first frame end at or past ``len(dump) * k / steps``.
    Offsets strictly increase, so fewer steps than requested come back when the
    dump has fewer frames than steps."""
    if steps < 1:
        raise ValueError("steps must be >= 1")
    n = len(dump)
    ends = frame_ends(dump)
    out: List[int] = []
    j = 0
    for k in range(1, steps):
        target = n * k / steps
        while j < len(ends) and ends[j] < target:
            j += 1
        if j < len(ends) and (not out or ends[j] > out[-1]) and ends[j] < n:
            out.append(ends[j])
    out.append(n)
    return out


class ReplayDataSource:
    """A DdrRingDataSource over a recorded dump, its commit paced over *seconds*."""

    def __init__(self, dump: bytes, sample_clk_hz: int, seconds: float,
                 steps_per_second: int = DEFAULT_STEPS_PER_SECOND,
                 native_edge_drain=None,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        if seconds < 0:
            raise ValueError("seconds must be >= 0")
        if not dump:
            raise ValueError("the replay dump is empty")
        steps = max(1, round(seconds * steps_per_second))
        self.schedule = commit_schedule(dump, steps)
        self.seconds = float(seconds)
        self._clock = clock
        self._sleep = sleep
        self._regbank = _CommitRegbank()
        ddr = FakeDdrMmap(len(dump) + 4096)
        ddr.write_bytes(0, dump)
        self._src = data_source.DdrRingDataSource(
            regbank=self._regbank, ddr=ddr, sample_clk_hz=sample_clk_hz,
            poll_period_s=0.0, duration_s=0.0, write_back_read_ptr=True,
            clock=lambda: 0.0, native_edge_drain=native_edge_drain)
        # Each step's bytes are walked in full, whatever the host's speed: the
        # time budget would otherwise make the split depend on the machine.
        self._src._TICK_BUDGET_S = 1e9
        self._src.next_batch()          # seeds the read pointer at commit 0
        self._step = 0
        self._t0: Optional[float] = None

    def next_batch(self):
        """The next step's frames, released at its time; None once the pass is done.

        After the last step, bytes the walk left unread (a step longer than one
        walk's span) are drained without waiting; None comes back once the read
        pointer stops moving."""
        if self._step >= len(self.schedule):
            before = self._src._read_byte_ofs
            batch = self._src.next_batch()
            return None if self._src._read_byte_ofs == before else batch
        if self._t0 is None:
            self._t0 = self._clock()
        due = self._t0 + self.seconds * (self._step + 1) / len(self.schedule)
        wait = due - self._clock()
        if wait > 0:
            self._sleep(wait)
        self._regbank.commit = self.schedule[self._step]
        self._step += 1
        return self._src.next_batch()

    def __getattr__(self, name):
        return getattr(self._src, name)
