# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P3.441: the eye checker in hw/classic_xb/classic_xb_slave_top.vhd reads the data lane through the IDELAY.

The cross-board eye (DS-P3.442) reads one lock/no-lock result per IDELAY tap. That sweep is an eye only when the
checker's input is the IDELAY output: wired to the raw pin, every tap samples the same phase and the sweep is flat
(all taps clean or all errored) whatever the cable does. tb_eye_xb proves the idelay_scan -> eye_rx pair is
tap-dependent; these tests prove the slave top wires that pair to the pin:

  jc(6) -> rx_bit_w -> u_idelay DIN ; u_idelay DOUT -> rx_delayed_w -> rx_to_engine (when sel_sync_r = '0') -> u_rx RX_I

and that nothing else reaches the checker. The negative controls apply named mutations (the raw pin into the checker,
an IDELAY bypass, a second driver of rx_delayed_w) to the source text and require the checker to reject each, so a
green here is not the parser failing to see the wiring.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOP = ROOT / "hw" / "classic_xb" / "classic_xb_slave_top.vhd"


def _strip(text: str) -> str:
    """Comments removed and the text lower-cased: VHDL identifiers and keywords are case-insensitive."""
    return "\n".join(ln.split("--", 1)[0] for ln in text.splitlines()).lower()


def _port_map(code: str, label: str) -> dict[str, str]:
    """Formal -> actual of instance `label`'s port map (balanced parentheses, whitespace-normalised actuals)."""
    m = re.search(rf"\b{label.lower()}\s*:\s*entity\b", code)
    assert m, f"instance {label} not found"
    pm = re.compile(r"\bport\s+map\s*\(", re.I).search(code, m.end())
    assert pm, f"port map of {label} not found"
    depth, i = 1, pm.end()
    while depth:
        depth += {"(": 1, ")": -1}.get(code[i], 0)
        i += 1
    body = code[pm.end():i - 1]
    out: dict[str, str] = {}
    for assoc in body.split(","):
        if "=>" in assoc:
            f, a = assoc.split("=>", 1)
            out[f.strip().upper()] = re.sub(r"\s+", "", a)
    return out


def _assignments(code: str, sig: str) -> list[str]:
    """Right-hand sides (whitespace-normalised) of every concurrent `sig <= ...;`."""
    return [re.sub(r"\s+", " ", r).strip() for r in re.findall(rf"(?<![\w.]){re.escape(sig)}\s*<=\s*([^;]+);", code)]


def _actual_uses(code: str, sig: str) -> list[str]:
    """`formal => sig` associations naming sig exactly, across every port map."""
    return re.findall(rf"(\w+)\s*=>\s*{re.escape(sig)}\s*[,)]", code)


#: The only references the RX-path nets may have (lower-case source, comments removed).
CENSUS = {
    "rx_bit_w": [r"\bsignal\s+rx_bit_w\s*:", r"\bdin\s*=>\s*rx_bit_w\b", r"\brx_bit_w\s*<=\s*jc\s*\(\s*6\s*\)\s*;"],
    "rx_delayed_w": [r"\bsignal\s+rx_delayed_w\s*:", r"\bdout\s*=>\s*rx_delayed_w\b",
                     r"\belse\s+rx_delayed_w\s*;", r"\bpb_raw\s*<=\s*rx_to_engine\s*&\s*rx_delayed_w\b"],
    "rx_to_engine": [r"\bsignal\s+rx_to_engine\s*:", r"\brx_to_engine\s*<=\s*int_tx_bit\b",
                     r"\brx_i\s*=>\s*rx_to_engine\b", r"\bpb_raw\s*<=\s*rx_to_engine\b"],
}


def rx_path_violations(text: str) -> list[str]:
    code = _strip(text)
    bad: list[str] = []
    idl, rx = _port_map(code, "u_idelay"), _port_map(code, "u_rx")
    if idl.get("DIN") != "rx_bit_w":
        bad.append(f"u_idelay DIN => {idl.get('DIN')}, expected rx_bit_w")
    if idl.get("DOUT") != "rx_delayed_w":
        bad.append(f"u_idelay DOUT => {idl.get('DOUT')}, expected rx_delayed_w")
    if rx.get("RX_I") != "rx_to_engine":
        bad.append(f"u_rx RX_I => {rx.get('RX_I')}, expected rx_to_engine")
    if _assignments(code, "rx_bit_w") != ["jc(6)"]:
        bad.append(f"rx_bit_w drivers {_assignments(code, 'rx_bit_w')}, expected exactly ['jc(6)']")
    if _assignments(code, "rx_delayed_w"):
        bad.append(f"rx_delayed_w has a concurrent driver {_assignments(code, 'rx_delayed_w')} besides u_idelay DOUT")
    if [u.upper() for u in _actual_uses(code, "rx_delayed_w")] != ["DOUT"]:
        bad.append(f"rx_delayed_w is a port actual of {_actual_uses(code, 'rx_delayed_w')}, expected only DOUT")
    if [u.upper() for u in _actual_uses(code, "rx_to_engine")] != ["RX_I"]:
        bad.append(f"rx_to_engine is a port actual of {_actual_uses(code, 'rx_to_engine')}, expected only u_rx RX_I")
    want = "int_tx_bit when sel_sync_r = '1' else rx_delayed_w"
    if _assignments(code, "rx_to_engine") != [want]:
        bad.append(f"rx_to_engine drivers {_assignments(code, 'rx_to_engine')}, expected exactly [{want!r}]")
    # Occurrence census (T2 rv-c7c345d464 finding 6): every reference to the RX-path nets is one of the known ones, so
    # an extra reference in any form (a positional port association, a second driver, a new reader) is a violation.
    for sig, ctx in CENSUS.items():
        found = len(re.findall(rf"\b{re.escape(sig)}\b", code))
        missing = [c for c in ctx if not re.search(c, code)]
        if found != len(ctx) or missing:
            bad.append(f"{sig}: {found} references, expected exactly the {len(ctx)} known ones; missing {missing}")
    # T2 rv-9f9efe217c finding 6: the IDELAY is the silicon one (idelay_scan's xilinx architecture, IDELAYE2), and the
    # pin is input-only (its one drive is high impedance).
    if not re.search(r"\bu_idelay\s*:\s*entity\s+tich\.idelay_scan\s*\(\s*xilinx\s*\)", code):
        bad.append("u_idelay is not bound to tich.idelay_scan(xilinx): the delay may not be the IDELAYE2")
    if not re.search(r"\bjc\s*\(\s*6\s*\)\s*<=\s*'z'\s*;", code):
        bad.append("jc(6) is not driven 'Z': the data pin is not input-only")
    # T2 rv-d293388cc1 finding 3: the PMOD pins are passive. Every drive of jc or jd is one of the 16 single-bit 'Z'
    # assignments (no slice, aggregate or other value), and the only other references are the two reads: jc(6) into
    # rx_bit_w and jd(2) into the BUFG (U14 forwarded clock). W14 (jc(2)) is wired to the master's ground.
    drives = re.findall(r"\b(jc|jd)\b\s*(\([^;]*?\))?\s*<=\s*([^;]+);", code)
    want = {(v, str(i)) for v in ("jc", "jd") for i in range(8)}
    got = set()
    for v, idx, rhs in drives:
        m = re.fullmatch(r"\(\s*(\d)\s*\)", idx or "")
        if not m or rhs.strip() != "'z'":
            bad.append(f"{v}{idx or ''} <= {rhs.strip()}: a PMOD pin driven other than one bit to 'Z'")
        else:
            got.add((v, m.group(1)))
    if got != want or len(drives) != 16:
        bad.append(f"PMOD drives: {len(drives)} assignments, single-bit 'Z' set {sorted(got)} (want each of jc(0..7), jd(0..7) once)")
    for v, n_ok in (("jc", 1 + 8 + 1), ("jd", 1 + 8 + 1)):
        n = len(re.findall(rf"\b{v}\b", code))
        if n != n_ok:
            bad.append(f"{v}: {n} references, expected {n_ok} (declaration, 8 'Z' drives, one read)")
    if len(re.findall(r"\bi\s*=>\s*jd\s*\(\s*2\s*\)", code)) != 1 or re.search(r"=>\s*jc\b", code):
        bad.append("PMOD port actuals: expected exactly the BUFG input I => jd(2) and no jc actual")
    pins = len(re.findall(r"\bjc\s*\(\s*6\s*\)", code))
    if pins != 2:
        bad.append(f"jc(6): {pins} references, expected 2 (rx_bit_w <= jc(6) and the tristate jc(6) <= 'z')")
    pin_reads = re.findall(r"<=[^;]*\bjc\s*\(\s*6\s*\)[^;]*;", code)
    if len(pin_reads) != 1:
        bad.append(f"jc(6) is read by {len(pin_reads)} assignment(s), expected 1 (rx_bit_w)")
    if re.search(r"=>\s*jc\s*\(\s*6\s*\)", code):
        bad.append("jc(6) is a port actual: the raw pin reaches an instance directly")
    # T2 rv-193f01e425 finding 5: the jd(2) read is the input of the Xilinx BUFG primitive from unisim, not a local
    # look-alike: the unisim library and vcomponents are used, the instance is exactly u_rx_bufg : BUFG with I => jd(2)
    # and O => rx_clk, and nothing in the file declares an entity, component or block of its own (a block or a local
    # component named BUFG could declare I as an output and drive the pin).
    if not (re.search(r"\blibrary\s+unisim\s*;", code) and re.search(r"\buse\s+unisim\.vcomponents\.all\s*;", code)):
        bad.append("unisim.vcomponents is not used: BUFG is not the Xilinx primitive")
    if len(re.findall(r"\bu_rx_bufg\s*:\s*bufg\s+port\s+map\s*\(\s*i\s*=>\s*jd\s*\(\s*2\s*\)\s*,\s*o\s*=>\s*rx_clk\s*\)\s*;", code)) != 1:
        bad.append("u_rx_bufg is not exactly 'u_rx_bufg : BUFG port map (I => jd(2), O => rx_clk);'")
    if re.search(r"\bcomponent\s+bufg\b|\bentity\s+bufg\b|\bentity\s+\w+\.bufg\b|:\s*block\b|\bend\s+block\b", code):
        bad.append("a local BUFG component or entity, or a block statement, is present: the pin's direction is not the primitive's")
    if [u.upper() for u in _actual_uses(code, "rx_bit_w")] != ["DIN"]:
        bad.append(f"rx_bit_w is a port actual of {_actual_uses(code, 'rx_bit_w')}, expected only DIN")
    return bad


def test_the_checker_reads_the_data_lane_through_the_idelay():
    bad = rx_path_violations(TOP.read_text(encoding="utf-8"))
    assert bad == [], "classic_xb_slave_top RX path:\n  " + "\n  ".join(bad)


MUTANTS = {
    "raw_pin_into_the_checker_mux": ("else rx_delayed_w;", "else rx_bit_w;"),
    "checker_rx_i_on_the_raw_lane": ("RX_I       => rx_to_engine", "RX_I       => rx_bit_w"),
    "checker_rx_i_on_the_pin": ("RX_I       => rx_to_engine", "RX_I       => jc(6)"),
    "idelay_bypassed_in_the_mux": ("else rx_delayed_w;", "else jc(6);"),
    "idelay_input_not_the_pin": ("DIN    => rx_bit_w", "DIN    => int_tx_bit"),
    "idelay_output_left_open": ("DOUT   => rx_delayed_w", "DOUT   => open"),
    "idelay_bound_to_the_model_architecture": ("entity tich.idelay_scan(xilinx)", "entity tich.idelay_scan(model)"),
    "data_pin_actively_driven": ("jc(6) <= 'Z';", "jc(6) <= '1';"),
    "ground_return_w14_driven_low": ("jc(2) <= 'Z';", "jc(2) <= '0';"),
    "clock_pin_u14_driven": ("jd(2) <= 'Z';", "jd(2) <= '1';"),
}

#: Extra drivers added next to the intended wiring (which stays connected), one per mutant.
EXTRA = {
    "second_driver_of_the_delayed_lane": "rx_delayed_w <= rx_bit_w;",
    "second_driver_of_the_delayed_lane_in_upper_case": "RX_DELAYED_W <= rx_bit_w;",
    "second_driver_of_the_checker_input": "rx_to_engine <= rx_bit_w;",
    "second_driver_of_the_checker_input_in_mixed_case": "Rx_To_Engine <= jc(6);",
    "instance_output_drives_the_checker_input": "u_extra : entity tich.prbs_gen port map (CLK => rx_clk, Q => rx_to_engine);",
    "instance_output_drives_the_delayed_lane": "u_extra : entity tich.prbs_gen port map (CLK => rx_clk, Q => RX_DELAYED_W);",
    "positional_prbs_gen_output_on_the_delayed_lane": "u_extra : entity tich.prbs_gen port map (rx_clk, rst_rx_r, '1', rx_delayed_w, open);",
    "positional_prbs_gen_output_on_the_checker_input": "u_extra : entity tich.prbs_gen port map (rx_clk, rst_rx_r, '1', RX_TO_ENGINE, open);",
    "vector_slice_drive_beside_the_z_drives": "jc(7 downto 6) <= \"Z1\";",
    "whole_vector_drive": "jd <= (others => '0');",
    "instance_output_on_the_ground_return": "u_obuf : OBUF port map (I => rx_bit_w, O => jc(2));",
}

#: T2 rv-193f01e425 finding 5: the BUFG read replaced by look-alikes that keep the spelling I => jd(2).
BUFG_FORGERIES = {
    "block_with_i_as_an_output": "u_rx_bufg : block port (I : out std_logic; O : out std_logic); port map (I => jd(2), O => rx_clk); begin I <= '1'; O <= '0'; end block u_rx_bufg;",
    "local_component_named_bufg": "u_rx_bufg : BUFG port map (I => jd(2), O => rx_clk);\n  -- with a local declaration\n",
    "entity_work_bufg": "u_rx_bufg : entity work.BUFG port map (I => jd(2), O => rx_clk);",
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rewiring_of_the_rx_path_is_rejected(name):
    src = TOP.read_text(encoding="utf-8")
    old, new = MUTANTS[name]
    assert src.count(old) == 1, f"mutant {name}: anchor {old!r} found {src.count(old)} times, the mutant is stale"
    mut = src.replace(old, new)
    assert rx_path_violations(mut), f"mutant {name} wires the checker off the IDELAY and is not rejected"


@pytest.mark.parametrize("name", sorted(BUFG_FORGERIES))
def test_each_bufg_look_alike_is_rejected(name):
    src = TOP.read_text(encoding="utf-8")
    line = "u_rx_bufg : BUFG port map (I => jd(2), O => rx_clk);"
    assert src.count(line) == 1, "anchor for the BUFG read is stale"
    mut = src.replace(line, BUFG_FORGERIES[name])
    if name == "local_component_named_bufg":       # the instance stays; a local component BUFG with I as an output appears
        decl = "  signal rx_clk "
        assert mut.count(decl) == 1
        mut = mut.replace(decl, "  component BUFG port (I : out std_logic; O : out std_logic); end component;\n" + decl)
    assert rx_path_violations(src) == [], "positive control: the unmutated top must pass"
    assert rx_path_violations(mut), f"BUFG look-alike {name} keeps I => jd(2) and is not rejected"


@pytest.mark.parametrize("name", sorted(EXTRA))
def test_each_extra_driver_is_rejected_on_its_own(name):
    """The intended wiring stays in place; one extra driver of the delayed lane or of the checker input is added."""
    src = TOP.read_text(encoding="utf-8")
    anchor = "rx_bit_w     <= jc(6);"
    assert src.count(anchor) == 1, "anchor for the extra driver is stale"
    mut = src.replace(anchor, anchor + "\n  " + EXTRA[name])
    assert rx_path_violations(src) == [], "positive control: the unmutated top must pass"
    assert rx_path_violations(mut), f"extra driver {name} ({EXTRA[name]}) is not rejected"
