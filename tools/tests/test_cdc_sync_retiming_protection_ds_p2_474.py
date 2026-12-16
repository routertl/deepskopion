# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P2.474: no first-stage synchroniser of the DE25 flow may be retimed.

On Quartus nothing protects a synchroniser from the Hyper-Retimer: `async_reg` is a Xilinx attribute
and Quartus reports it as an invalid assignment. A retimed first stage appears in the post-fit netlist
as `~ERTM` and the CDC first-stage check then counts one register too few. The protection is the
Quartus `altera_attribute` "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON" on every
signal that carries `async_reg`. Other tools ignore the attribute.

The source test needs no Quartus: it reads the VHDL, lists every `async_reg` signal and requires the
attribute on each. The negative controls show it goes red when one is removed or a new one is added.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RTL = ROOT / "hw" / "rtl"
VALUE = re.compile(r'"([^"]*)"')
ASYNC = re.compile(r"^\s*attribute\s+async_reg\s+of\s+([\w\s,]+?)\s*:\s*signal\s+is\s", re.I | re.M)
# The first-stage registers of the DE25 CDC inventories (spi, i2c, uart, can, emio_probe families).
INVENTORIED = {
    "hw/rtl/deepskopion_core.vhd": {
        "spiEdgeSclkSync_r", "spiEdgeMosiSync_r", "spiEdgeMisoSync_r", "spiEdgeSsSync_r",
        "i2cEdgeSclSync_r", "i2cEdgeSdaSync_r", "uartEdgeMeta_r", "uartEdgeSync_r",
        "canEdgeRxSync_r", "canEdgeTxSync_r", "emioProbeSync_r",
    },
    "hw/rtl/datalogger/i2c/i2c_slave.vhd": {"sclSync_r", "sdaSync_r"},
}


WANT = frozenset({"-name ALLOW_REGISTER_RETIMING OFF", "-name DONT_MERGE_REGISTER ON"})
_PRAGMA = re.compile(r"--\s*(?:synthesis|synopsys|pragma|rtl_synthesis)\s+(translate_off|translate_on|off|on)\b", re.I)


_BLOCK_OFF = re.compile(r"/\*\s*(?:synthesis|synopsys|pragma|rtl_synthesis)\s+(?:translate_off|off)\s*\*/", re.I)
_BLOCK_ON = re.compile(r"/\*\s*(?:synthesis|synopsys|pragma|rtl_synthesis)\s+(?:translate_on|on)\s*\*/", re.I)


def _code(text: str) -> str:
    """The VHDL the synthesis tool sees: regions between a translate_off and the next translate_on (line or block
    form) are dropped, then /* */ and `--` comments are removed. An unclosed translate_off runs to the end."""
    out, rest = [], text
    while True:
        m = _BLOCK_OFF.search(rest)
        if not m:
            out.append(rest)
            break
        out.append(rest[:m.start()])
        e = _BLOCK_ON.search(rest, m.end())
        if not e:
            break
        rest = rest[e.end():]
    text = "".join(out)
    lines, off = [], False
    for line in text.split("\n"):
        m = _PRAGMA.search(line)
        if m:
            off = m.group(1).lower() in ("translate_off", "off")
            continue
        if not off:
            lines.append(line)
    text = re.sub(r"/\*.*?\*/", "", "\n".join(lines), flags=re.S)
    return re.sub(r"--[^\n]*", "", text)


def _assignments(value: str) -> frozenset:
    """The assignments of an altera_attribute string, whitespace-normalised and upper-cased, as exact items."""
    return frozenset(re.sub(r"\s+", " ", a.strip()).upper() for a in value.strip('"').split(";") if a.strip())


def protections(text: str) -> dict:
    """{signal: set of assignments} for every `attribute altera_attribute of <names> : signal is "<value>";`."""
    code = _code(text)
    out = {}
    if not re.search(r"^\s*attribute\s+altera_attribute\s*:\s*string\s*;", code, re.I | re.M):
        return out
    for names, value in re.findall(r"attribute\s+altera_attribute\s+of\s+([\w\s,]+?)\s*:\s*signal\s+is\s+(\"[^\"]*\")\s*;",
                                   code, re.I):
        for n in re.split(r"\s*,\s*", names.strip()):
            out[n] = _assignments(value)
    return out


def unprotected(text: str) -> list[str]:
    """Signals with an async_reg attribute and no altera_attribute of exactly the required assignments."""
    code = _code(text)
    have = protections(text)
    names = [n for group in ASYNC.findall(code) for n in re.split(r"\s*,\s*", group.strip())]
    return [n for n in names if have.get(n) != {a.upper() for a in WANT}]


def selector_names() -> list[str]:
    """The register names the production first-stage report selects (hw/quartus/de25/ds_cdc_first_stage_report.tcl)."""
    tcl = (ROOT / "hw/quartus/de25/ds_cdc_first_stage_report.tcl").read_text(encoding="utf-8", errors="replace")
    return sorted(set(re.findall(r"\{i_core\|([\w?*]+)", tcl)))


def inventory_problems(text: str) -> list[str]:
    """Every core signal the production selectors can select must carry exactly the required assignments; the
    explicit INVENTORIED names must still be declared. [] when all hold. Independent of async_reg."""
    code = _code(text)
    have = protections(text)
    declared = {n for grp in re.findall(r"^\s*signal\s+([\w\s,]+?)\s*:", code, re.I | re.M)
                for n in re.split(r"\s*,\s*", grp.strip())}
    regexes = [re.compile("^" + s.replace("?", r"\w").replace("*", r"\w*") + "$") for s in selector_names()]
    selected = sorted(n for n in declared if any(r.match(n) for r in regexes))
    bad = [f"{n}: {sorted(have.get(n, []))}" for n in selected if have.get(n) != {a.upper() for a in WANT}]
    bad += [f"{n}: inventoried name not declared" for n in sorted(INVENTORIED["hw/rtl/deepskopion_core.vhd"] - declared)]
    return bad


def rtl_files() -> list[Path]:
    return [p for p in sorted(RTL.rglob("*.vhd")) if ASYNC.search(_code(p.read_text(encoding="utf-8", errors="replace")))]


def test_the_rtl_has_async_reg_signals_to_protect():
    files = {p.relative_to(ROOT).as_posix() for p in rtl_files()}
    assert "hw/rtl/deepskopion_core.vhd" in files
    assert len(files) >= 3, files   # a scan that finds nothing would pass vacuously


@pytest.mark.parametrize("path", [p.relative_to(ROOT).as_posix() for p in rtl_files()])
def test_every_async_reg_signal_carries_the_retiming_protection(path):
    assert unprotected((ROOT / path).read_text(encoding="utf-8", errors="replace")) == []


@pytest.mark.parametrize("path,names", sorted(INVENTORIED.items()))
def test_the_inventoried_first_stage_registers_are_protected_by_name(path, names):
    text = (ROOT / path).read_text(encoding="utf-8", errors="replace")
    code = _code(text)
    have = protections(text)
    for name in sorted(names):   # each inventoried name on its own, whether or not it also carries async_reg
        assert re.search(rf"signal\s+{name}\b", code, re.I), f"{name} is no longer declared in {path}"
        assert have.get(name) == {a.upper() for a in WANT}, (name, have.get(name))


def test_removing_one_attribute_is_caught():
    path = ROOT / "hw/rtl/deepskopion_core.vhd"
    text = path.read_text(encoding="utf-8", errors="replace")
    mutated = re.sub(r"\n\s*attribute altera_attribute of canEdgeTxSync_r[^;]*;", "", text, count=1, flags=re.I)
    assert mutated != text
    assert unprotected(mutated) == ["canEdgeTxSync_r"]


def test_a_half_attribute_is_caught():
    path = ROOT / "hw/rtl/deepskopion_core.vhd"
    text = path.read_text(encoding="utf-8", errors="replace")
    mutated = text.replace("-name ALLOW_REGISTER_RETIMING OFF; ", "", 1)
    assert mutated != text and len(unprotected(mutated)) == 1


def test_a_new_async_reg_signal_without_the_attribute_is_caught():
    path = ROOT / "hw/rtl/deepskopion_core.vhd"
    text = path.read_text(encoding="utf-8", errors="replace")
    anchor = "  attribute async_reg : string;\n"
    assert anchor in text
    mutated = text.replace(anchor, anchor + '  attribute async_reg of newSync_r : signal is "TRUE";\n', 1)
    assert unprotected(mutated) == ["newSync_r"]


def test_a_commented_out_attribute_does_not_protect():
    path = ROOT / "hw/rtl/deepskopion_core.vhd"
    text = path.read_text(encoding="utf-8", errors="replace")
    mutated = re.sub(r"\n(\s*)(attribute altera_attribute of uartEdgeMeta_r)", r"\n\1-- \2", text, count=1)
    assert mutated != text
    assert unprotected(mutated) == ["uartEdgeMeta_r"]


def test_a_missing_attribute_in_a_file_with_separate_attributes_is_caught():
    path = ROOT / "hw/rtl/datalogger/i2c/i2c_slave.vhd"
    text = path.read_text(encoding="utf-8", errors="replace")
    mutated = re.sub(r"\n\s*attribute altera_attribute of sdaSync_r[^;]*;", "", text, count=1, flags=re.I)
    assert mutated != text
    assert unprotected(mutated) == ["sdaSync_r"]


def test_the_production_selectors_are_read_and_select_the_explicit_names():
    names = selector_names()
    assert len(names) >= 5, names   # spi, i2c, uart, can, emio_probe: a parse that finds nothing would pass vacuously
    text = (ROOT / "hw/rtl/deepskopion_core.vhd").read_text(encoding="utf-8", errors="replace")
    assert inventory_problems(text) == []


def test_a_new_signal_the_production_selector_would_select_is_caught():
    text = (ROOT / "hw/rtl/deepskopion_core.vhd").read_text(encoding="utf-8", errors="replace")
    mutated = text.replace("  attribute async_reg : string;\n",
                           "  attribute async_reg : string;\n  signal spiEdgeExtraSync_r : std_logic_vector(1 downto 0);\n", 1)
    assert mutated != text
    assert any(p.startswith("spiEdgeExtraSync_r") for p in inventory_problems(mutated)), inventory_problems(mutated)


@pytest.mark.parametrize("wrap", [("/* ", " */"), ("/* synthesis translate_off */ ", " /* synthesis translate_on */")])
def test_a_block_comment_or_block_translate_off_does_not_protect(wrap):
    text = (ROOT / "hw/rtl/deepskopion_core.vhd").read_text(encoding="utf-8", errors="replace")
    mutated = re.sub(r"(attribute altera_attribute of canEdgeTxSync_r\s*:\s*signal is\s*\"[^\"]*\";)",
                     lambda m: wrap[0] + m.group(1) + wrap[1], text, count=1, flags=re.I)
    assert mutated != text
    assert unprotected(mutated) == ["canEdgeTxSync_r"]
    assert any(p.startswith("canEdgeTxSync_r") for p in inventory_problems(mutated))


def test_the_inventory_check_does_not_depend_on_async_reg():
    """Review probe: async_reg removed and the assignments flipped on an inventoried name must not pass."""
    path = "hw/rtl/deepskopion_core.vhd"
    text = (ROOT / path).read_text(encoding="utf-8", errors="replace")
    mutated = re.sub(r"\n\s*attribute async_reg of emioProbeSync_r[^;]*;", "", text, count=1, flags=re.I)
    mutated = re.sub(r"(attribute altera_attribute of emioProbeSync_r\s*:\s*signal is\s*)\"[^\"]*\"",
                     r'\1"-name ALLOW_REGISTER_RETIMING ON; -name DONT_MERGE_REGISTER OFF"', mutated, count=1, flags=re.I)
    assert mutated != text
    problems = inventory_problems(mutated)   # the same validation that passes on the unmodified source
    assert any(p.startswith("emioProbeSync_r") for p in problems), problems


@pytest.mark.parametrize("bad", ["-name ALLOW_REGISTER_RETIMING OFFLINE; -name DONT_MERGE_REGISTER ON",
                                 "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ONLY",
                                 "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON; -name EXTRA ON"])
def test_only_the_exact_option_values_count(bad):
    text = (ROOT / "hw/rtl/deepskopion_core.vhd").read_text(encoding="utf-8", errors="replace")
    mutated = re.sub(r'(attribute altera_attribute of canEdgeTxSync_r\s*:\s*signal is\s*)"[^"]*"', rf'\1"{bad}"',
                     text, count=1, flags=re.I)
    assert mutated != text
    assert unprotected(mutated) == ["canEdgeTxSync_r"]


def test_an_attribute_inside_a_translate_off_region_does_not_protect():
    text = (ROOT / "hw/rtl/deepskopion_core.vhd").read_text(encoding="utf-8", errors="replace")
    mutated = re.sub(r"(\n\s*attribute altera_attribute of uartEdgeSync_r[^;]*;)", r"\n-- synthesis translate_off\1\n-- synthesis translate_on",
                     text, count=1, flags=re.I)
    assert mutated != text
    assert unprotected(mutated) == ["uartEdgeSync_r"]
