# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P2.467 / DS-P2.472 — the Zybo synchroniser first stages (EMIO probe, SPI edge): no timing exception,
and a build check per register group that keeps it true.

Measured on the bfb3a208 zybo_datalogger routed checkpoint (Vivado 2024.1): timing.xdc's
``set_false_path -to *emioProbeSync_r_reg[*][0]*`` cut exactly the clk_fpga_0 setup paths into
the 31 first stages and nothing else. The port arrivals (no input delay) and the PS-side arrivals
(unclocked) are untimed with or without it. With the line removed the 30 core-fed first stages are
timed (worst setup +2.708 ns, hold +0.199 ns); emioProbeSync_r_reg[5][0] has no fan-in startpoint.
MC ruling 2026-12-07: remove the cut and keep it removed with a counted post-implementation check
(the DS-P2.466 shape).
DS-P2.472 (measured on the fceb3e56 routed checkpoint): timing.xdc's -to cut on the SPI edge first stages
likewise removed only their 4 clk_fpga_0 setup and 4 hold paths (worst setup +4.528 ns uncut). MC ruling
2026-12-07: one check over register groups, one line per group, the build red if ANY group fails.

The check (hw/vivado/ds_cdc_first_stage_check_impl.tcl) runs on the routed design. These tests run
the real hook file under tclsh with a stand-in for the Vivado commands it uses; the Vivado desk
controls on the real checkpoint are recorded in the DS-P2.467 evidence (old cut: fails, 30 stages
without a core arrival; new XDC: passes; a planted input delay on ja[0]: fails, 2 port paths).
"""
from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path
import re
import shutil
import subprocess

import yaml


ROOT = Path(__file__).resolve().parents[2]
XDC = ROOT / "hw/xdc/timing.xdc"
HOOK = ROOT / "hw/vivado/ds_cdc_first_stage_check_impl.tcl"
INVENTORY = ROOT / "hw/vivado/ds_cdc_first_stage_inventory_zybo_datalogger.tcl"
TARGET = ROOT / "targets/zybo_datalogger.yml"
# The declared constant first stage names the instance path once (the inventory); every other name here derives
# from it, so an instance rename touches the inventory alone.
CONSTANT = re.search(r"\[list EMIO \{\S+\} 31 \[list \{(\S+)\}\]\]", INVENTORY.read_text(encoding="utf-8")).group(1)
PREFIX = CONSTANT[: CONSTANT.index("emioProbeSync_r_reg[")]
REGS = [f"{PREFIX}emioProbeSync_r_reg[{i}][0]" for i in range(31)]
SPI_REGS = [f"{PREFIX}spiEdge{n}Sync_r_reg[0]" for n in ("Miso", "Mosi", "Sclk", "Ss")]

# A Vivado stand-in: collections are Tcl lists of names. ::paths maps "<from> <to> <setup|hold>" to
# {slack exception}; ::input_ports and ::clocks are set by each case.
_STUB = r'''
proc get_cells {args} {
    set f [lindex $args end]
    if {[string match *emioProbe* $f]} { return $::regs }
    if {[string match *spiEdge* $f]} { return $::spi_regs }
    return {}
}
proc get_clocks {args} {
    set a [lindex $args end]
    if {$a eq "" || [string match -* $a]} { return $::clocks }
    if {[lsearch -exact $::clocks $a] >= 0} { return [list $a] }
    return {}
}
proc all_inputs {} { return $::input_ports }
proc get_property {prop objs} {
    set out {}
    foreach o $objs {
        if {[string match "path:*" $o]} {
            lassign [dict get $::pathobj $o] slack ex
            lappend out [expr {$prop eq "SLACK" ? $slack : $ex}]
        } else { lappend out $o }
    }
    return [expr {[llength $objs] == 1 ? [lindex $out 0] : $out}]
}
proc get_timing_paths {args} {
    set from {}; set to {}; set an setup
    for {set i 0} {$i < [llength $args]} {incr i} {
        switch -- [lindex $args $i] {
            -from { incr i; set from [lindex $args $i] }
            -to { incr i; set to [lindex $args $i] }
            -setup { set an setup } -hold { set an hold }
            -max_paths - -nworst { incr i }
        }
    }
    set out {}
    foreach f $from { foreach t $to {
        set k "$f $t $an"
        if {[dict exists $::paths $k]} {
            set id "path:[incr ::pid]"; dict set ::pathobj $id [dict get $::paths $k]; lappend out $id
        }
    } }
    return $out
}
set ::pid 0; set ::pathobj [dict create]
'''


def _tclsh() -> str:
    t = shutil.which("tclsh8.6") or shutil.which("tclsh")
    assert t, "tclsh is required to run the real post-implementation hook (DS-P2.467)"
    return t


def _clean_paths(core_false: bool = False, spi_core_false: bool = False) -> dict[str, tuple[str, str]]:
    """The measured shape: every EMIO first stage but bit 5, and every SPI edge first stage, has a timed
    clk_fpga_0 setup and hold arrival."""
    ex = "False Path" if core_false else ""
    paths: dict[str, tuple[str, str]] = {}
    for r in REGS:
        if r != CONSTANT:
            paths[f"clk_fpga_0 {r} setup"] = ("2.708" if r.endswith("[26][0]") else "5.5", ex)
            paths[f"clk_fpga_0 {r} hold"] = ("0.199", ex)
    sx = "False Path" if spi_core_false else ""
    for r in SPI_REGS:
        paths[f"clk_fpga_0 {r} setup"] = ("4.528" if "sclk" in r else "5.6", sx)
        paths[f"clk_fpga_0 {r} hold"] = ("0.807", sx)
    # the ports and PS-side sources reach the stages but are untimed (no slack)
    paths[f"ja[0] {REGS[16]} setup"] = ("", "")
    return paths


def run_hook(tmp_path: Path, *, regs=REGS, spi_regs=SPI_REGS, paths=None, clocks=("clk_fpga_0", "clk_fpga_1", "clk_fpga_2", "i_rea/u_top/tck_i"),
             inventory: Path | None = INVENTORY) -> subprocess.CompletedProcess[str]:
    paths = _clean_paths() if paths is None else paths
    table = " ".join("{%s} {%s {%s}}" % (k, s or '""', e) for k, (s, e) in paths.items())
    lines = [_STUB, "set ::regs [list " + " ".join("{%s}" % r for r in regs) + "]",
             "set ::spi_regs [list " + " ".join("{%s}" % r for r in spi_regs) + "]",
             "set ::clocks [list " + " ".join("{%s}" % c for c in clocks) + "]",
             "set ::input_ports [list {ja[0]} {ja[1]} {jb[0]}]",
             f"set ::paths [dict create {table}]"]
    if inventory is not None:
        lines.append(f"source {{{inventory}}}")
    lines.append(f"source {{{HOOK}}}")
    drv = tmp_path / "driver.tcl"
    drv.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return subprocess.run([_tclsh(), str(drv)], cwd=tmp_path, capture_output=True, text=True, timeout=60)


def _code(path: Path) -> str:
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text(encoding="utf-8").splitlines())


def _statements(text: str) -> list[str]:
    """XDC commands with Tcl line continuations joined and comments dropped."""
    joined = re.sub(r"\\\n", " ", text)
    out = []
    for line in joined.splitlines():
        line = line.split("#", 1)[0]
        out += [st.strip() for st in line.split(";") if st.strip()]
    return out


def _glob_hits(pattern: str, names: list[str]) -> bool:
    """A get_cells/get_pins NAME glob: '*' and '?' are wildcards, brackets are literal (as in the XDC selectors)."""
    pat = pattern.replace("[", "[[]").replace("]", "[]]").replace("[[[]]", "[[]")
    return any(fnmatchcase(n, pat) for n in names)


def exceptions_into_first_stages(text: str) -> list[str]:
    """Every timing exception whose cell or pin selector matches an EMIO first stage, by name, not by spelling."""
    names = [r for r in REGS + SPI_REGS] + [f"{r}/D" for r in REGS + SPI_REGS]
    hits = []
    for st in _statements(text):
        if not re.match(r"set_(false_path|max_delay|multicycle_path|min_delay)\b", st):
            continue
        globs = re.findall(r"NAME\s*=~\s*\"?([^\s}|&)\"]+)", st)
        for body in re.findall(r"\[get_(?:cells|pins)\s+([^\]]*(?:\][^\]]*)*?)\]\s*(?:\]|$|-|\s)", st):
            globs += [t.strip("{}\"") for t in body.split() if not t.startswith("-") and "=~" not in t and "NAME" not in t]
        if any(_glob_hits(g, names) for g in globs if g):
            hits.append(st)
    return hits


def test_timing_xdc_declares_no_exception_on_the_emio_first_stages() -> None:
    hits = exceptions_into_first_stages(XDC.read_text(encoding="utf-8"))
    assert not hits, f"timing.xdc cuts into the EMIO or SPI edge first stages again: {hits}"
    text = XDC.read_text(encoding="utf-8")
    assert text.count("No timing exception is declared on these") == 1
    assert "No timing exception is\n# declared on these first stages (spiEdge" in text
    assert "untimed by decision" in text


def test_the_selector_match_catches_respelled_cuts() -> None:
    """T1 rv-17a19165a4 (MEDIUM): a respelled selector or a continuation must still be caught; others must not."""
    respelled = [
        "set_false_path -to [get_cells -hier -filter {NAME =~ *emioProbeSync_r_reg[*][0]*}]",
        "set_false_path -to [get_cells -hier -filter {NAME =~ *ProbeSync_r_reg[*][0]*}]",
        "set_false_path \\\n  -to [get_cells -hier -filter {NAME =~ *emioProbe*_r_reg[*][0]*}]",
        "set_max_delay -datapath_only 5 -to [get_pins -hier -filter {NAME =~ *Sync_r_reg[*][0]/D}]",
        f"set_false_path -to [get_cells {{{REGS[3]}}}]",
    ]
    for line in respelled:
        assert exceptions_into_first_stages(line), f"not caught: {line!r}"
    spi = [
        "set_false_path -to [get_cells -hier -filter {NAME =~ *spi_edge_meta_r* || NAME =~ *spiEdge?*Sync_r_reg[0]* || NAME =~ *spiEdge?*Sync_r[0]*}]",
        "set_false_path -to [get_cells -hier -filter {NAME =~ *Edge?*Sync_r_reg[0]*}]",
    ]
    for line in spi:
        assert exceptions_into_first_stages(line), f"not caught: {line!r}"
    untouched = "set_max_delay -datapath_only 10.000 -from [get_pins i_rea/u_bscane2/TCK] -to [get_clocks clk_fpga_0]"
    assert not exceptions_into_first_stages(untouched)
    second_stage = "set_false_path -to [get_cells -hier -filter {NAME =~ *spiEdge?*Sync_r_reg[1]*}]"
    assert not exceptions_into_first_stages(second_stage), "a cut into the SPI second stage is not a first-stage cut"


def test_zybo_target_runs_the_inventory_then_the_check() -> None:
    hooks = yaml.safe_load(TARGET.read_text(encoding="utf-8"))["tcl_hooks"]["post_implementation"]
    inv = "hw/vivado/ds_cdc_first_stage_inventory_zybo_datalogger.tcl"
    chk = "hw/vivado/ds_cdc_first_stage_check_impl.tcl"
    assert inv in hooks and chk in hooks and hooks.index(inv) + 1 == hooks.index(chk), hooks


def test_the_inventory_is_the_measured_one() -> None:
    text = _code(INVENTORY)
    assert re.search(r"^set ::ds_cdc_core_clock clk_fpga_0$", text, re.M)
    assert re.search(r"\[list EMIO \{\*emioProbeSync_r_reg\[\*\]\[0\]\*\} 31 \[list \{i_core/emioProbeSync_r_reg\[5\]\[0\]\}\]\]", text)
    assert re.search(r"\[list \{SPI edge\} \{\*spiEdge\?\*Sync_r_reg\[0\]\*\} 4 \[list\]\]", text)


def test_the_measured_shape_passes(tmp_path: Path) -> None:
    r = run_hook(tmp_path)
    assert r.returncode == 0, r.stderr
    assert "EMIO first-stage check passed for zybo_datalogger (31 registers; 30 with a timed clk_fpga_0 arrival" in r.stdout
    assert "SPI edge first-stage check passed for zybo_datalogger (4 registers; 4 with a timed clk_fpga_0 arrival" in r.stdout
    assert "other clocks checked: clk_fpga_1, clk_fpga_2, i_rea/u_top/tck_i" in r.stdout


def test_a_restored_to_only_cut_fails(tmp_path: Path) -> None:
    r = run_hook(tmp_path, paths=_clean_paths(core_false=True))
    assert r.returncode != 0 and "has no timed clk_fpga_0 arrival (same-clock timing was removed)" in r.stderr, r.stderr


def test_an_inventory_change_fails(tmp_path: Path) -> None:
    r = run_hook(tmp_path, regs=REGS[:-1])
    assert r.returncode != 0 and "EMIO: registers 30, inventory 31" in r.stderr, r.stderr


def test_an_arrival_from_another_clock_fails(tmp_path: Path) -> None:
    paths = _clean_paths()
    paths[f"clk_fpga_1 {REGS[3]} setup"] = ("1.0", "")
    r = run_hook(tmp_path, paths=paths)
    assert r.returncode != 0 and "1 timed path(s) from clock clk_fpga_1" in r.stderr, r.stderr


def test_a_delayed_input_port_fails(tmp_path: Path) -> None:
    paths = _clean_paths()
    paths[f"ja[0] {REGS[16]} setup"] = ("3.1", "")
    paths[f"ja[0] {REGS[16]} hold"] = ("0.4", "")
    r = run_hook(tmp_path, paths=paths)
    assert r.returncode != 0 and "2 timed path(s) from input ports" in r.stderr, r.stderr


def test_a_stale_constant_declaration_fails(tmp_path: Path) -> None:
    paths = _clean_paths()
    paths[f"clk_fpga_0 {CONSTANT} setup"] = ("4.0", "")
    r = run_hook(tmp_path, paths=paths)
    assert r.returncode != 0 and "is declared without a core arrival but has a timed clk_fpga_0 arrival" in r.stderr, r.stderr


def test_the_check_fails_without_an_inventory_or_a_core_clock(tmp_path: Path) -> None:
    r = run_hook(tmp_path, inventory=None)
    assert r.returncode != 0 and ("DS-P2.467: no first-stage inventory; list the target's "
                                  "ds_cdc_first_stage_inventory_<target>.tcl before this hook") in r.stderr, r.stderr
    r = run_hook(tmp_path, clocks=("clk_fpga_1",))
    assert r.returncode != 0 and "core clock clk_fpga_0 not found" in r.stderr, r.stderr


def test_a_restored_spi_edge_cut_fails(tmp_path: Path) -> None:
    r = run_hook(tmp_path, paths=_clean_paths(spi_core_false=True))
    assert r.returncode != 0, r.stdout
    assert "SPI edge: " in r.stderr and "spiEdgeSclkSync_r_reg[0] has no timed clk_fpga_0 arrival" in r.stderr, r.stderr


def test_an_spi_edge_inventory_change_fails(tmp_path: Path) -> None:
    r = run_hook(tmp_path, spi_regs=SPI_REGS[:3])
    assert r.returncode != 0 and "SPI edge: registers 3, inventory 4" in r.stderr, r.stderr


def test_one_group_passing_does_not_hide_another_failing(tmp_path: Path) -> None:
    """MC 2026-12-07: SPI edge fails while EMIO passes -> the build is red, and each group prints its own line."""
    paths = _clean_paths()
    paths[f"clk_fpga_1 {SPI_REGS[0]} setup"] = ("1.0", "")
    r = run_hook(tmp_path, paths=paths)
    assert r.returncode != 0, r.stdout
    assert "EMIO first-stage check passed for zybo_datalogger" in r.stdout
    assert "SPI edge first-stage check FAILED for zybo_datalogger: 1 timed path(s) from clock clk_fpga_1" in r.stdout
    assert "first-stage check failed for zybo_datalogger: SPI edge: 1 timed path(s) from clock clk_fpga_1" in r.stderr
    assert "EMIO:" not in r.stderr


def test_a_hold_only_core_cut_fails(tmp_path: Path) -> None:
    """Setup stays timed, hold is cut: the check reads hold on its own (T1 rv-fae94716f8)."""
    for reg, label in ((REGS[3], "EMIO: "), (SPI_REGS[2], "SPI edge: ")):
        paths = _clean_paths()
        paths[f"clk_fpga_0 {reg} hold"] = ("0.199", "False Path")
        r = run_hook(tmp_path, paths=paths)
        assert r.returncode != 0, r.stdout
        assert label in r.stderr, r.stderr
        assert f"{reg} has no timed clk_fpga_0 arrival (same-clock timing was removed) for hold" in r.stderr, r.stderr
        assert f"{reg} has no timed clk_fpga_0 arrival (same-clock timing was removed) for setup" not in r.stderr


def test_a_declared_constant_with_a_hold_arrival_fails(tmp_path: Path) -> None:
    paths = _clean_paths()
    paths[f"clk_fpga_0 {CONSTANT} hold"] = ("0.300", "")
    r = run_hook(tmp_path, paths=paths)
    assert r.returncode != 0 and f"{CONSTANT} is declared without a core arrival but has a timed clk_fpga_0 arrival (the inventory is stale) for hold" in r.stderr, r.stderr
