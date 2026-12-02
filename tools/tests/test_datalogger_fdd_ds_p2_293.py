# rr unknown-llm (AI-generated)
"""DS-P2.293: shipped datalogger and shared infrastructure blocks pass rr fdd check.

Scope of DS-P2.293: the blocks in the shipped default mix and their shared
infrastructure: datalogger/uart, i2c, qspi, can, nonstd/edge_datalogger,
infra/datalogger_gather, arbiter, edge_batcher, edge_batcher_aggregator,
zs_msg_framer, timestamp_sync.

Each named block must carry an FDD.md discovered by rr, pass strict FDD
checking, and exit non-zero when its FDD is missing.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

NAMED_BLOCKS: list[tuple[str, str]] = [
    ("uart_datalogger", "hw/rtl/datalogger/uart/FDD.md"),
    ("i2c_datalogger", "hw/rtl/datalogger/i2c/FDD.md"),
    ("qspi_datalogger", "hw/rtl/datalogger/qspi/FDD.md"),
    ("can_datalogger", "hw/rtl/datalogger/can/FDD.md"),
    ("edge_datalogger", "hw/rtl/datalogger/nonstd/edge_datalogger/FDD.md"),
    ("datalogger_gather", "hw/rtl/datalogger/infra/datalogger_gather/FDD.md"),
    ("arbiter", "hw/rtl/datalogger/infra/arbiter/FDD.md"),
    ("edge_batcher", "hw/rtl/datalogger/infra/edge_batcher/FDD.md"),
    ("edge_batcher_aggregator", "hw/rtl/datalogger/infra/edge_batcher_aggregator/FDD.md"),
    ("zs_msg_framer", "hw/rtl/datalogger/infra/zs_msg_framer/FDD.md"),
    ("timestamp_sync", "hw/rtl/datalogger/infra/timestamp_sync/FDD.md"),
]

GATE_RED = "DS-P2.293 datalogger FDD does not pass rr fdd check --strict"


def _rr() -> str:
    rr = shutil.which("rr")
    assert rr, "PRECONDITION: rr is not on PATH; the FDD gate cannot run"
    return rr


def _tracked_copy(dest: Path) -> Path:
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True
    ).stdout.decode("utf-8").split("\0")
    for rel in filter(None, listed):
        src = ROOT / rel
        if src.is_file() and not src.is_symlink():
            out = dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, out)
    return dest


def test_shipped_datalogger_blocks_pass_fdd_check(tmp_path):
    tree = _tracked_copy(tmp_path / "tree")
    for ip, rel_path in NAMED_BLOCKS:
        proc = subprocess.run(
            [_rr(), "fdd", "check", "--ip", ip, "--strict", "--json"],
            cwd=tree,
            capture_output=True,
            text=True,
            timeout=300,
        )
        report = None
        try:
            report = json.loads(proc.stdout)
        except json.JSONDecodeError:
            pass
        assert proc.returncode == 0, (
            f"{GATE_RED} for {ip} ({rel_path}) (rc={proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
        )
        assert report is not None, f"PRECONDITION: rr fdd check --json is not JSON:\n{proc.stdout}"
        assert report.get("checked") == 1, (
            f"{GATE_RED}: expected exactly 1 target checked for {ip}, got {report}"
        )
        assert not report.get("findings"), (
            f"{GATE_RED}: expected no findings for {ip}, got {report.get('findings')}"
        )

    # Failure effect: deleting one of the named block's FDD in a scratch tree exits non-zero
    scratch_fdd = tree / NAMED_BLOCKS[0][1]
    scratch_fdd.unlink()
    proc_del = subprocess.run(
        [_rr(), "fdd", "check", "--ip", NAMED_BLOCKS[0][0], "--strict", "--json"],
        cwd=tree,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc_del.returncode != 0, (
        f"DS-P2.293: deleting {NAMED_BLOCKS[0][1]} was expected to fail rr fdd check --strict, but got rc=0"
    )


# ── EDGE FDD hand-owned prose against the shipped RTL (DS-P2.293 revise) ────
#
# rr fdd check only judges the machine-owned block. The landing refusal of
# 2026-11-26 found the superseded "v2 (pending implementation)" proposal still
# in the hand-owned part of edge_datalogger/FDD.md, contradicting the RTL. Each
# test below pins one of those findings to a fact read from the RTL, so the
# contradiction cannot come back unnoticed.

EDGE_DIR = ROOT / "hw/rtl/datalogger/nonstd/edge_datalogger"
EDGE_FDD = EDGE_DIR / "FDD.md"
EDGE_RTL = EDGE_DIR / "edge_datalogger.vhd"
_GEN_END = "<!-- rr:fdd:generated:end -->"

RED_SECOND_DOC = "DS-P2.293 EDGE FDD carries a second top-level document"
RED_STATUS = "DS-P2.293 EDGE FDD claims the block is not implemented"
RED_WORD = "DS-P2.293 EDGE FDD describes an event word the RTL does not build"
RED_STATUS_WORD = "DS-P2.293 EDGE FDD describes a status word the RTL does not send"
RED_CONFIG = "DS-P2.293 EDGE FDD says ReadEvent is removed but the RTL instantiates it"
RED_ERRORS = "DS-P2.293 EDGE FDD says ED_ERRORS or the F bit is not driven"
RED_IDENT = "DS-P2.293 EDGE FDD names an identifier absent from its cited sources"
RED_FIFO = "DS-P2.293 EDGE FDD states a FIFO shape the RTL does not have"


def _edge_hand_text() -> str:
    text = EDGE_FDD.read_text(encoding="utf-8")
    assert _GEN_END in text, f"PRECONDITION: {EDGE_FDD} has no generated-block end marker"
    return text.split(_GEN_END, 1)[1]


def _edge_rtl() -> str:
    return EDGE_RTL.read_text(encoding="utf-8")


def _rtl_int_constant(name: str) -> int:
    m = re.search(rf"constant\s+{name}\s*:\s*integer\s*:=\s*(\d+)\s*;", _edge_rtl())
    assert m, f"PRECONDITION: {name} not found in {EDGE_RTL}"
    return int(m.group(1))


def _strip_fences(text: str) -> tuple[str, list[str]]:
    """Return (prose outside fenced blocks, list of fenced block bodies)."""
    prose, blocks, cur, inside = [], [], [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            if inside:
                blocks.append("\n".join(cur))
                cur = []
            inside = not inside
            continue
        (cur if inside else prose).append(line)
    return "\n".join(prose), blocks


def test_edge_fdd_is_one_document():
    prose, _ = _strip_fences(EDGE_FDD.read_text(encoding="utf-8"))
    h1 = [ln for ln in prose.splitlines() if re.match(r"# \S", ln)]
    assert len(h1) == 1, f"{RED_SECOND_DOC}: {h1}"


def test_edge_fdd_states_no_unshipped_status():
    hit = re.search(r"(?i)pending implementation|not yet implemented", _edge_hand_text())
    assert not hit, f"{RED_STATUS}: {hit.group(0)!r}"


def test_edge_fdd_event_word_matches_rtl():
    rtl = _edge_rtl()
    # The RTL event word: '0' & S & F & E & TIMESTAMP resized to 24 bits.
    assert "'0' & s_bit & f_bit & e_bit &" in rtl, "PRECONDITION: RTL event word changed"
    assert "resize(unsigned(TIMESTAMP), 24)" in rtl, "PRECONDITION: RTL event word changed"
    hand = _edge_hand_text()
    for pattern in (r"(?i)\bextension\b", r"(?i)sub-(?:µ|u)s", r"0b01[01]",
                    r"`(?:RISING|FALLING|STATUS)`"):
        hit = re.search(pattern, hand)
        assert not hit, f"{RED_WORD}: {hit.group(0)!r} (pattern {pattern})"


def test_edge_fdd_status_word_matches_rtl():
    rtl = _edge_rtl()
    codes = re.findall(r'constant\s+C_ED_EVENT_(ENABLED|DISABLED)\s*:[^:]*:=\s*(x"[0-9A-Fa-f]+")', rtl)
    assert len(codes) == 2, f"PRECONDITION: lifecycle codes not found in RTL: {codes}"
    hand = _edge_hand_text()
    hit = re.search(r"(?i)initial[_ ]state", hand)
    assert not hit, f"{RED_STATUS_WORD}: {hit.group(0)!r}"
    for name, code in codes:
        assert f"`{code}`" in hand, f"{RED_STATUS_WORD}: lifecycle code {name} {code} not stated"


def test_edge_fdd_does_not_remove_read_event():
    assert re.search(r"i_read_event\s*:\s*entity", _edge_rtl()), (
        "PRECONDITION: RTL no longer instantiates i_read_event")
    hand = _edge_hand_text()
    for pattern in (r"(?i)ReadEvent[^\n]{0,80}\bremoved\b", r"(?i)remov\w*\s+ReadEvent",
                    r"(?i)permanently removed", r"(?i)single enable bit"):
        hit = re.search(pattern, hand)
        assert not hit, f"{RED_CONFIG}: {hit.group(0)!r} (pattern {pattern})"


def test_edge_fdd_error_reporting_matches_rtl():
    rtl = _edge_rtl()
    assert re.search(r"ED_ERRORS\s*<=\s*\(0\s*=>", rtl), "PRECONDITION: RTL no longer drives ED_ERRORS(0)"
    assert re.search(r"f_bit\s*<=\s*fifoEdAlmostFull", rtl), "PRECONDITION: RTL F bit source changed"
    hand = _edge_hand_text()
    for pattern in (r"(?i)not driven", r"(?i)\bF\b`?\s*bit[^\n]{0,40}removed"):
        hit = re.search(pattern, hand)
        assert not hit, f"{RED_ERRORS}: {hit.group(0)!r} (pattern {pattern})"


_CITE = re.compile(r"([\w./-]+\.(?:vhdl?|py|ya?ml)):\d")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SHA = re.compile(r"[0-9a-f]{7,40}")  # the provenance stamp's commit
# camelCase or snake_case names: the shape of an RTL signal or a code symbol.
_CODE_NAME = re.compile(r"\b(?:[a-z]+[a-z0-9]*(?:[A-Z][a-z0-9]*)+|[a-z][a-z0-9]*_[a-z0-9_]+)\b")


def test_edge_fdd_identifiers_exist_in_cited_sources():
    hand = _edge_hand_text()
    cited = {EDGE_DIR / "requirements.yml", EDGE_DIR / "edge_datalogger_protocol.yml", EDGE_RTL}
    for rel in _CITE.findall(hand):
        path = (EDGE_DIR / rel).resolve()
        assert path.is_file(), f"{RED_IDENT}: cited file {rel} does not exist"
        cited.add(path)
    corpus = "\n".join(p.read_text(encoding="utf-8") for p in sorted(cited))
    prose, blocks = _strip_fences(hand)
    names = set()
    for tok in re.findall(r"`([^`\n]+)`", prose):
        names.update(part for part in tok.split(".")
                     if _IDENT.fullmatch(part) and not _SHA.fullmatch(part))
    for body in blocks:
        names.update(_CODE_NAME.findall(body))
    missing = sorted(n for n in names if n not in corpus)
    assert not missing, f"{RED_IDENT}: {missing}"


def test_edge_fdd_fifo_shape_matches_rtl():
    width = _rtl_int_constant("C_FIFO_WIDTH")
    words = 2 ** _rtl_int_constant("C_FIFO_DEPTH")
    hand = _edge_hand_text()
    widths = [int(w) for w in re.findall(r"(?i)FIFO word, (\d+) bits", hand)]
    widths += [int(w) for w in re.findall(r"`G_FIFO_WIDTH` = (\d+)", hand)]
    shapes = re.findall(r"(\d+)\s*[×x]\s*(\d+)\s*b\b", hand)
    shapes += [(d, w) for w, d in re.findall(r"\b(\d+)\s*b\s*[×x]\s*(\d+)", hand)]
    for d, w in shapes:
        widths.append(int(w))
        assert int(d) == words, f"{RED_FIFO}: {d}x{w}b, RTL holds {words} words"
    widths += [int(w) for w in re.findall(r"(?i)(\d+)-bit FIFO", hand)]
    assert widths, f"{RED_FIFO}: the FIFO word width is not stated"
    wrong = [w for w in widths if w != width]
    assert not wrong, f"{RED_FIFO}: widths {wrong}, RTL C_FIFO_WIDTH = {width}"
