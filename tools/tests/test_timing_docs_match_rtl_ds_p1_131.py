# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""The shipped docs state the time base and record sizes the RTL builds (DS-P1.131).

A blind review of the public release found the timing model giving a 1 µs, 48-bit timestamp while the RTL counts
a 64-bit `clk_sys` counter at 10 ns: a 100x error for anyone writing a client. The facts are read here from the RTL,
never retyped, and every Markdown file the public export ships is checked against them:

- no doc describes a microsecond fabric tick, a 48-bit range, a sub-µs field in a fabric word or a 16-byte header;
- every "<N>-byte header" / "header ... <N> bytes" claim equals the RTL header size;
- every "<T> ns at <F> MHz" claim equals one clock cycle at F, and F is the boards' `clk_sys`;
- the global timing model states the counter width and the tick the RTL builds.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import public_artifact_hygiene as H  # noqa: E402

CORE = ROOT / "hw/rtl/deepskopion_core.vhd"
TOPS_SETTING_CLK = (ROOT / "hw/rtl/de25/deepskopion_de25_top.vhd", ROOT / "hw/rtl/pfsoc/deepskopion_pfsoc_fabric.vhd")
ZS_PKG = ROOT / "hw/rtl/pkg/zs_msg_pkg.vhd"
TIMING_MODEL = ROOT / "docs/software/data_plane/global_timing_model.md"

FORBIDDEN = (
    (re.compile(r"global\s+1\s*[µu]s", re.I), "a 1 µs global timestamp"),
    (re.compile(r"\b1\s*[µu]s\s+timestamp", re.I), "a 1 µs timestamp"),
    (re.compile(r"TIMESTAMP_TICK_US"), "a microsecond timestamp tick"),
    (re.compile(r"pre-?scaled to generate (this|the) tick", re.I), "a prescaled timestamp tick"),
    (re.compile(r"sub-[µu]s counter", re.I), "a sub-µs counter in a fabric word"),
    (re.compile(r"2\^48\s*(?:[µu]s\b|microsecond)", re.I), "a 48-bit microsecond timestamp range"),
    (re.compile(r"\b16-byte header", re.I), "a 16-byte header"),
    (re.compile(r"\b1\s*[µu]s\s+at\s+\d+\s*MHz", re.I), "a 1 µs resolution at a clock rate"),
)
HEADER_CLAIM = re.compile(r"\b(\d+)[- ]byte (?:zs_msg |common message |message )?header|header (?:size|is)\D{0,12}(\d+) bytes",
                          re.I)
TICK_CLAIM = re.compile(r"\b(\d+(?:\.\d+)?)\s*ns\b[^.\n|]{0,40}?\bat\s+(\d+)\s*MHz", re.I)


def rtl_facts() -> dict:
    core = CORE.read_text(encoding="utf-8")
    width = int(re.search(r"signal\s+timestamp_r\s*:\s*unsigned\((\d+)\s+downto\s+0\)", core).group(1)) + 1
    assert re.search(r"timestamp_r\s*<=\s*timestamp_r\s*\+\s*1\s*;", core), "the counter no longer adds 1 per clock"
    clocks = {int(re.search(r"G_SYS_CLK_HZ\s*:\s*positive\s*:=\s*([\d_]+)", core).group(1).replace("_", ""))}
    for top in TOPS_SETTING_CLK:
        clocks.add(int(re.search(r"G_SYS_CLK_HZ\s*=>\s*([\d_]+)", top.read_text(encoding="utf-8")).group(1).replace("_", "")))
    assert len(clocks) == 1, f"the boards' clk_sys differ ({clocks}); state the tick per board"
    hdr_words = int(re.search(r"C_ZS_NUM_HDR_WORDS\s*:\s*natural\s*:=\s*(\d+)", ZS_PKG.read_text(encoding="utf-8")).group(1))
    clk = clocks.pop()
    return {"width": width, "clk_hz": clk, "tick_ns": 1e9 / clk, "header_bytes": 4 * hdr_words}


def shipped_markdown() -> list[str]:
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "*.md"], capture_output=True, text=True,
                           check=True).stdout.split()
    return [f for f in files if H._matches_drop_list(f) is None and not os.path.islink(ROOT / f)
            and (ROOT / f).is_file()]


def problems(rel: str, text: str, facts: dict) -> list[str]:
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for pattern, what in FORBIDDEN:
            if pattern.search(line):
                out.append(f"{rel}:{n}: states {what}")
        for m in HEADER_CLAIM.finditer(line):
            size = int(m.group(1) or m.group(2))
            if size != facts["header_bytes"]:
                out.append(f"{rel}:{n}: a {size}-byte header (the RTL header is {facts['header_bytes']} bytes)")
        for m in TICK_CLAIM.finditer(line):
            ns, mhz = float(m.group(1)), int(m.group(2))
            if abs(ns - 1e3 / mhz) > 1e-9 or mhz * 1_000_000 != facts["clk_hz"]:
                out.append(f"{rel}:{n}: {m.group(0)!r} is not one clk_sys cycle ({facts['tick_ns']:g} ns at "
                           f"{facts['clk_hz'] // 1_000_000} MHz)")
    return out


def test_rtl_facts_are_read():
    facts = rtl_facts()
    assert facts == {"width": 64, "clk_hz": 100_000_000, "tick_ns": 10.0, "header_bytes": 20}, facts


def test_shipped_docs_match_the_rtl():
    facts = rtl_facts()
    files = shipped_markdown()
    assert "docs/software/data_plane/global_timing_model.md" in files and len(files) > 50
    bad, header_claims = [], 0
    for rel in files:
        text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        header_claims += sum(1 for _ in HEADER_CLAIM.finditer(text))
        bad += problems(rel, text, facts)
    assert header_claims >= 3, "no header-size claims found; the check would be vacuous"
    assert bad == [], "docs disagree with the RTL:\n" + "\n".join(bad)


def test_the_timing_model_states_the_built_counter():
    facts, text = rtl_facts(), TIMING_MODEL.read_text(encoding="utf-8")
    assert f"{facts['width']}-bit counter" in text
    assert f"{facts['tick_ns']:g} ns at {facts['clk_hz'] // 1_000_000} MHz" in text


def test_a_wrong_claim_is_reported():
    facts = {"width": 64, "clk_hz": 100_000_000, "tick_ns": 10.0, "header_bytes": 20}
    assert problems("x.md", "The global 1µs timestamp bus.\n", facts)
    assert problems("x.md", "a 24-byte header\n", facts)
    assert problems("x.md", "Resolution 1 ns at 100 MHz.\n", facts)
    assert problems("x.md", "Range 2^48 microseconds.\n", facts)
    assert problems("x.md", "Typically 1µs at 100 MHz\n", facts)
    assert problems("x.md", "a 20-byte header; 10 ns at 100 MHz; events 1 µs apart; corners 0, 2^48, 2^64-1; 2.55 µs at 100 MHz\n", facts) == []
