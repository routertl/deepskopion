# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-T3.46: i2c_injector elaborates only with a first-word-fall-through TX FIFO (G_FIFO_FWFT = 1).

The i2c_slave takes the FIFO head (DOUT) on the clock edge that pops it. A registered-read FIFO (G_FIFO_FWFT = 0,
fifo_sync.vhd GEN_REGISTERED_READ) updates DOUT only after the pop edge, so the first byte after reset would go out
as 0x00 and consume a queued byte while STATUS reported it ready. The entity keeps the generic and rejects any other
value at elaboration: its range is 1 to 1 (a language rule every elaborator applies, synthesis included), and an
assertion of severity failure, outside any generate statement, states it. These tests read the range and the assertion
from the source, require that the same generic is the one passed to the TX FIFO, and reject named mutations of both.

The same file pins G_FIFO_DEPTH to 3..11 the same way (range plus a failure assertion at architecture level): STATUS
packs the G_FIFO_DEPTH + 1 bit data count into [G_FIFO_DEPTH + 3 : 3], so at depth 12 its top bit and drain_busy would
both drive STATUS(15), and the TX FIFO's PROG_FULL slack of 6 needs at least 2^3 entries.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "hw" / "rtl" / "responder" / "i2c_injector.vhd"

GUARD = re.compile(r'\bassert\s+G_FIFO_FWFT\s*=\s*1\s+report\s+"[^"]+"\s+severity\s+failure\s*;', re.I)
DEPTH_GUARD = re.compile(r'\bassert\s+G_FIFO_DEPTH\s*>=\s*3\s+and\s+G_FIFO_DEPTH\s*<=\s*11\s+report\s+"[^"]+"\s+severity\s+failure\s*;',
                         re.I)


def _depth_outside_generates(body: str, pos: int) -> bool:
    depth = 0
    for m in re.finditer(r"\bend\s+generate\b|\bgenerate\b", body[:pos], re.I):
        depth += -1 if m.group(0).lower().startswith("end") else 1
    return depth == 0


def _strip(text: str) -> str:
    return "\n".join(ln.split("--", 1)[0] for ln in text.splitlines())


def fwft_violations(text: str) -> list[str]:
    code = _strip(text)
    bad: list[str] = []
    arch = re.search(r"\barchitecture\s+\w+\s+of\s+i2c_injector\s+is\b(.*?)\bend\s+architecture\b", code, re.I | re.S)
    if not arch:
        return ["architecture of i2c_injector not found"]
    body = arch.group(1)
    if len(GUARD.findall(body)) != 1:
        bad.append("no single 'assert G_FIFO_FWFT = 1 report ... severity failure;' in the architecture")
    else:
        pos = GUARD.search(body).start()
        depth = 0
        for m in re.finditer(r"\bend\s+generate\b|\bgenerate\b", body[:pos], re.I):
            depth += -1 if m.group(0).lower().startswith("end") else 1
        if depth:
            bad.append("the FWFT assertion sits inside a generate statement, so it may never be elaborated")
    if len(DEPTH_GUARD.findall(body)) != 1:
        bad.append("no single 'assert G_FIFO_DEPTH >= 3 and G_FIFO_DEPTH <= 11 report ... severity failure;'")
    elif not _depth_outside_generates(body, DEPTH_GUARD.search(body).start()):
        bad.append("the G_FIFO_DEPTH assertion sits inside a generate statement, so it may never be elaborated")
    if not re.search(r"\bG_FIFO_DEPTH\s*:\s*integer\s+range\s+3\s+to\s+11\b", code, re.I):
        bad.append("G_FIFO_DEPTH is not declared 'integer range 3 to 11': a depth whose count reaches STATUS(15) elaborates")
    if not re.search(r"\bi_tx_fifo\s*:\s*entity\s+tich\.fifo_sync\b.*?\bG_FIFO_DEPTH\s*=>\s*G_FIFO_DEPTH\b", code, re.S):
        bad.append("i_tx_fifo is not given G_FIFO_DEPTH => G_FIFO_DEPTH")
    if not re.search(r"STATUS\(G_FIFO_DEPTH\s*\+\s*3\s+downto\s+3\)", code):
        bad.append("the STATUS data-count slice is not [G_FIFO_DEPTH + 3 : 3]: the 3..11 bound no longer matches the packing")
    if not re.search(r"\bG_FIFO_FWFT\s*:\s*integer\s+range\s+1\s+to\s+1\b", code, re.I):
        bad.append("G_FIFO_FWFT is not declared 'integer range 1 to 1': a registered-read FIFO can be elaborated")
    if not re.search(r"\bi_tx_fifo\s*:\s*entity\s+tich\.fifo_sync\b.*?\bG_FIFO_FWFT\s*=>\s*G_FIFO_FWFT\b", code, re.S):
        bad.append("i_tx_fifo is not given G_FIFO_FWFT => G_FIFO_FWFT, so the guard does not cover the FIFO it describes")
    return bad


def test_i2c_injector_rejects_a_registered_read_fifo_at_elaboration():
    bad = fwft_violations(SRC.read_text(encoding="utf-8"))
    assert bad == [], "i2c_injector FWFT guard:\n  " + "\n  ".join(bad)


def _with_guard(src: str) -> str:
    m = GUARD.search(_strip(src))
    assert m, "the guard is absent from the source: the mutants below have nothing to mutate"
    return src


MUTANTS = {
    "guard_removed": lambda s: GUARD.sub("", s),
    "guard_severity_warning": lambda s: GUARD.sub(lambda m: m.group(0).replace("failure", "warning"), s),
    "guard_allows_both_modes": lambda s: GUARD.sub(lambda m: m.group(0).replace("= 1", "= 0 or G_FIFO_FWFT = 1"), s),
    "fifo_given_a_constant": lambda s: s.replace("G_FIFO_FWFT   => G_FIFO_FWFT", "G_FIFO_FWFT   => 0"),
    "range_constraint_removed": lambda s: s.replace("G_FIFO_FWFT   : integer range 1 to 1 := 1;", "G_FIFO_FWFT   : integer := 1;"),
    "depth_range_removed": lambda s: s.replace("G_FIFO_DEPTH  : integer range 3 to 11 := 6;", "G_FIFO_DEPTH  : integer := 6;"),
    "depth_range_upper_bound_12": lambda s: s.replace("G_FIFO_DEPTH  : integer range 3 to 11 := 6;", "G_FIFO_DEPTH  : integer range 3 to 12 := 6;"),
    "depth_guard_removed": lambda s: DEPTH_GUARD.sub("", s),
    "depth_guard_allows_12": lambda s: DEPTH_GUARD.sub(lambda m: m.group(0).replace("<= 11", "<= 12"), s),
    "depth_guard_severity_warning": lambda s: DEPTH_GUARD.sub(lambda m: m.group(0).replace("failure", "warning"), s),
    "count_slice_widened": lambda s: s.replace("STATUS(G_FIFO_DEPTH + 3 downto 3)", "STATUS(G_FIFO_DEPTH + 4 downto 3)"),
    "guard_moved_into_an_inactive_generate": lambda s: GUARD.sub(
        lambda m: "g_dead : if false generate\n  " + m.group(0) + "\n  end generate g_dead;", s),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_weakening_of_the_guard_is_rejected(name):
    src = _with_guard(SRC.read_text(encoding="utf-8"))
    mut = MUTANTS[name](src)
    assert mut != src, f"mutant {name} changed nothing: its anchor is stale"
    assert fwft_violations(mut), f"mutant {name} weakens the FWFT guard and is not rejected"
