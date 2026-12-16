# rr unknown-llm (AI-generated)
"""DS-P3.203 / DS-P3.204: a JTAG datalogger reads the REA tap, not header pins.

board_pins.yml routes JTAG.TCK/TMS/TDI/TDO to the internal REA_* capture
sources (general: false) on every board, and deepskopion_core feeds those
from rea_tap_*_i. So the first JTAG datalogger takes no header pin; the pin
budget is checked on the generator's own allocation. Where a board's top ties
rea_tap_*_i to constants (DE25, PolarFire SoC), the configurator warns that a
JTAG datalogger there records no live traffic.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import configurator as cfg  # noqa: E402

ROOT = HERE.parents[2]
BUILT_PFSOC_MIX = {"uart": 2, "i2c": 2, "spi": 1, "jtag": 1, "edge": 4}


def test_a_jtag_datalogger_takes_no_header_pin_on_any_board():
    for board_id in ("zybo-z7-20", "de25-standard", "polarfire-soc-discovery"):
        header, unwired = cfg.header_pin_demand(cfg.BOARDS[board_id], {"jtag": 1})
        assert (header, unwired) == (0, []), board_id


def test_a_second_jtag_datalogger_takes_four_header_pins():
    header, unwired = cfg.header_pin_demand(cfg.BOARDS["zybo-z7-20"], {"jtag": 2})
    assert (header, unwired) == (4, [])


def test_the_mix_built_for_pfsoc_passes_its_own_pin_check():
    ok, errors, _warnings = cfg.validate_config(cfg.BOARDS["polarfire-soc-discovery"],
                                                BUILT_PFSOC_MIX)
    assert ok, errors
    assert cfg.header_pin_demand(cfg.BOARDS["polarfire-soc-discovery"], BUILT_PFSOC_MIX)[0] == 14


def test_the_report_counts_header_pins(tmp_path, capsys):
    assert cfg.main(["--board", "polarfire-soc-discovery", "--uart", "2", "--i2c", "2",
                     "--spi", "1", "--jtag", "1", "--edge", "4",
                     "-o", str(tmp_path / "pfsoc.yml")]) == 0
    assert "Pin Budget Usage          : 14 / 14 (100.0%)" in capsys.readouterr().out


TIE_OFFS = {"tck": "'0'", "tms": "'1'", "tdi": "'1'", "tdo": "'1'"}


def _code(text: str) -> str:
    """The VHDL with `--` comments blanked (line numbers kept): a commented-out association is not a tie-off."""
    return re.sub(r"--[^\n]*", "", text)


def _core_port_map(code: str) -> list:
    """[(formal, actual, 1-based line)] of the top-level associations in `i_core : entity ...deepskopion_core` port map."""
    inst = re.search(r"\bi_core\s*:\s*entity\s+[\w.]*deepskopion_core\b", code, re.I)
    assert inst, "no i_core : entity deepskopion_core instance"
    pm = re.compile(r"\bport\s+map\s*\(", re.I).search(code, inst.end())
    assert pm, "i_core has no port map"
    depth, pos, start = 1, pm.end(), pm.end()
    items = []
    while depth:
        assert pos < len(code), "i_core port map is not closed"
        ch = code[pos]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if (ch == "," and depth == 1) or depth == 0:
            items.append((start, pos))
            start = pos + 1
        pos += 1
    out = []
    for s, e in items:
        raw = code[s:e]
        m = re.match(r"\s*(\w+)\s*=>\s*(.*?)\s*$", raw, re.S)
        if m:
            first = s + len(raw) - len(raw.lstrip())
            out.append((m.group(1).lower(), re.sub(r"\s+", " ", m.group(2)), code.count("\n", 0, first) + 1))
    return out


def tie_off_lines(text: str) -> dict:
    """{pin: 1-based line} of each `rea_tap_<pin>_i => <constant>` association in the i_core port map.

    A lookup, not a pinned number: an edit above the instance, or a port-order reformat that puts the
    associations on separate lines, must not break this test. Each formal is found once, in the i_core port
    map only, and its whole actual must be the constant (a prefix, a comment or a report string elsewhere
    in the file does not count). AssertionError otherwise.
    """
    found = {}
    assoc = _core_port_map(_code(text))
    for pin, const in TIE_OFFS.items():
        formal = f"rea_tap_{pin}_i"
        hits = [(act, line) for f, act, line in assoc if f == formal]
        assert len(hits) == 1, f"expected exactly one {formal} association in i_core, found {len(hits)}"
        assert hits[0][0] == const, f"{formal} => {const} expected in i_core, the actual is {hits[0][0]!r}"
        found[pin] = hits[0][1]
    return found


@pytest.mark.parametrize("board_id,top", [
    ("de25-standard", "hw/rtl/de25/deepskopion_de25_top.vhd"),
    ("polarfire-soc-discovery", "hw/rtl/pfsoc/deepskopion_pfsoc_fabric.vhd"),
])
def test_a_jtag_datalogger_on_a_tied_tap_is_flagged(board_id, top):
    board = cfg.BOARDS[board_id]
    assert board.rea_tap_tied == top
    assert ":" not in top.rsplit("/", 1)[1], "the tied-tap citation is a file, not a pinned line"
    text = (ROOT / top).read_text(encoding="utf-8")
    assert set(tie_off_lines(text)) == set(TIE_OFFS)
    ok, _errors, warnings = cfg.validate_config(board, {"jtag": 1})
    assert ok
    assert any(top in w and "no live JTAG traffic" in w for w in warnings), warnings


def test_the_documentation_names_the_tied_tops_without_a_line_number():
    readme = (HERE.parent / "README.md").read_text(encoding="utf-8")
    for top in ("hw/rtl/de25/deepskopion_de25_top.vhd", "hw/rtl/pfsoc/deepskopion_pfsoc_fabric.vhd"):
        assert top in readme
        assert not re.search(re.escape(top) + r":\d", readme), top


def test_the_lookup_fails_when_a_tie_off_is_absent_commented_out_or_duplicated():
    """Negative control: the lookup has to be able to fail, or the flag above could rest on a stale file."""
    de25 = (ROOT / "hw/rtl/de25/deepskopion_de25_top.vhd").read_text(encoding="utf-8")
    live = (ROOT / "hw/rtl/deepskopion_top.vhd").read_text(encoding="utf-8")
    with pytest.raises(AssertionError, match="rea_tap_tck_i => '0' expected.*reaTapTck"):
        tie_off_lines(live)                                       # a live tap is not a tie-off
    with pytest.raises(AssertionError, match="no i_core"):
        tie_off_lines("entity x is end entity;")                  # no core instance at all
    live_tck = re.sub(r"(rea_tap_tck_i\s*=>\s*)'0'", r"\1clkSys", de25, flags=re.I)
    with pytest.raises(AssertionError, match="rea_tap_tck_i => '0' expected.*clkSys"):
        tie_off_lines(live_tck)                                   # TCK now live, the others still tied
    gpio = re.sub(r"(rea_tap_tck_i\s*=>\s*)'0'", r"\1GPIO_D(0)", de25, flags=re.I)
    with pytest.raises(AssertionError, match="rea_tap_tck_i => '0' expected.*GPIO_D"):
        tie_off_lines(gpio)                                       # a literal prefix of the actual is not the actual
    noted = gpio.replace("GPIO_D(0),", "GPIO_D(0),\n      -- was rea_tap_tck_i => '0',\n")
    with pytest.raises(AssertionError, match="rea_tap_tck_i => '0' expected"):
        tie_off_lines(noted)                                      # the old text in a comment does not rescue it
    reported = gpio + "\n  assert false report \"rea_tap_tck_i => '0',\" severity note;\n"
    with pytest.raises(AssertionError, match="rea_tap_tck_i => '0' expected"):
        tie_off_lines(reported)                                   # nor does the same text elsewhere in the file
    with pytest.raises(AssertionError, match="exactly one rea_tap_tdo_i association in i_core, found 2"):
        tie_off_lines(re.sub(r"(rea_tap_tdo_i\s*=>\s*'1')\)", r"\1, rea_tap_tdo_i => '1')", de25, count=1, flags=re.I))
    base = tie_off_lines(de25)
    assert tie_off_lines("-- one more line\n" + de25) == {k: v + 1 for k, v in base.items()}
    split = re.sub(r"(rea_tap_tck_i\s*=>\s*'0',)\s*(rea_tap_tms_i)", r"\1\n      \2", de25, flags=re.I)
    assert set(tie_off_lines(split)) == set(TIE_OFFS)             # associations on separate lines still found


def test_a_live_tap_is_not_flagged():
    board = cfg.BOARDS["zybo-z7-20"]
    assert board.rea_tap_tied is None
    top = (ROOT / "hw/rtl/deepskopion_top.vhd").read_text(encoding="utf-8")
    assert "rea_tap_tck_i => reataptck" in top.lower()   # VHDL is case-insensitive: the port may be spelled REA_TAP_TCK_I
    _ok, _errors, warnings = cfg.validate_config(board, {"jtag": 1})
    assert not any("REA tap" in w for w in warnings), warnings
