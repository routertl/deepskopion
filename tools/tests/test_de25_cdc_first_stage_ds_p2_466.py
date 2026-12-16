# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P2.466 — the DE25 CDC first stages: no timing exception, and a build check that keeps it true.

Measured on a built DE25 database (quartus_sta): the five first-stage false paths in
de25_timing.sdc matched 0 registers (their ``*|`` prefix cannot match a core instance
that sits directly under the top). With no cut applied, no timed path reaches these
first stages from a clock outside u_fabric_pll or from an input port (de25_datalogger:
spi 0/0/11, i2c 0/0/7, uart 0/0/3, can 0/0/0, emio_probe 0/0/256 as other clocks /
ports / clk_sys). Every timed arrival is a real clk_sys path, so a ``-to`` cut would
remove timing and a cut from the other clocks would cover nothing (MC ruling
2026-12-07 ~10:05 CET).

The SDC therefore declares no exception on these first stages, and the build keeps
that true: ds_cdc_first_stage_report.tcl (the timing analyzer report script, set by
de25_project_options.tcl) counts the timed arrivals per family by launch source, and
the post-implementation hook ds_cdc_first_stage_check.tcl, after the target's
inventory hook, fails the build on a timed arrival from outside clk_sys, a family
below its register inventory, a clk_sys count below its floor, or a missing, partial
or stale report. The hooks are plain Tcl, so these tests run the real files under
tclsh. Known gap: RTL-P2.2898 (rr skips post_implementation hooks on a reused fit).
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess

import yaml


ROOT = Path(__file__).resolve().parents[2]
SDC = ROOT / "hw/sdc/de25/de25_timing.sdc"
OPTIONS = ROOT / "hw/quartus/de25/de25_project_options.tcl"
REPORT_SCRIPT = ROOT / "hw/quartus/de25/ds_cdc_first_stage_report.tcl"
HOOK = ROOT / "hw/quartus/de25/ds_cdc_first_stage_check.tcl"
INVENTORY = ROOT / "hw/quartus/de25/ds_cdc_first_stage_inventory_de25_datalogger.tcl"
TARGET = ROOT / "targets/de25_datalogger.yml"
FAMILIES = ["spi", "i2c", "uart", "can", "emio_probe"]

# The counts measured on the bfb3a208 de25_datalogger build — the passing shape.
CLEAN = {"spi": (4, 0, 0, 11), "i2c": (2, 0, 0, 7), "uart": (1, 0, 0, 3), "can": (1, 0, 0, 0), "emio_probe": (28, 0, 0, 256)}


def _code(path: Path) -> str:
    """Return file text stripped of comments and trailing whitespace."""
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text(encoding="utf-8").splitlines())


def report_text(rows: dict, *, header: str = "u_fabric_pll_clocks 5 clk_sys 1", end: bool = True,
                revision: str = "deepskopion", rdir: str = ".", zero_regs: tuple = ()) -> str:
    """A report in the shape ds_cdc_first_stage_report.tcl writes; each register gets 1 clk_sys arrival
    (0 when its family has none, or when named in zero_regs)."""
    lines = ["DS-P2.466 CDC first-stage report", f"revision {revision} dir {rdir}", header,
             "other_clocks 2: internal_clk, altera_reserved_tck"]
    for name, (regs, other, ports, sys_) in rows.items():
        lines.append(f"family {name} regs {regs} from_other_clocks {other} from_input_ports {ports} from_clk_sys {sys_}")
        for i in range(regs):
            reg = f"{name}_first_stage_r[{i}]"
            lines.append(f"reg {name} {reg} from_clk_sys {0 if (sys_ == 0 or reg in zero_regs) else 1}")
    if end:
        lines.append("END")
    return "\n".join(lines) + "\n"


def run_check(tmp_path: Path, report: str | None, *, inventory: Path | None = INVENTORY, stale: bool = False) -> subprocess.CompletedProcess[str]:
    """Run the inventory hook (if any) and the real check hook under tclsh, as rr sources them. A report's
    ``dir .`` stands for this run's project directory (tmp_path)."""
    tclsh = shutil.which("tclsh8.6") or shutil.which("tclsh")
    assert tclsh, "tclsh is required to run the real post-implementation hooks (DS-P2.466)"
    fit = tmp_path / "deepskopion.fit.finalize.rpt"
    fit.write_text("fit\n", encoding="utf-8")
    rpt = tmp_path / "ds_cdc_first_stage.rpt"
    for leftover in (rpt, tmp_path / "ds_cdc_first_stage.rpt.judged"):
        leftover.unlink(missing_ok=True)
    if report is not None:
        rpt.write_text(report.replace(" dir .\n", f" dir {tmp_path.resolve()}\n"), encoding="utf-8")
        t = fit.stat().st_mtime
        os.utime(rpt, (t - 600, t - 600) if stale else (t + 60, t + 60))
    lines = ["set g_project_dir .", "set g_project_name deepskopion", "set g_reports_dir reports"]
    if inventory is not None:
        lines.append(f"source {{{inventory}}}")
    lines.append(f"source {{{HOOK}}}")
    driver = tmp_path / "driver.tcl"
    driver.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return subprocess.run([tclsh, str(driver)], cwd=tmp_path, capture_output=True, text=True, timeout=60)


def test_the_sdc_declares_no_exception_on_the_first_stages() -> None:
    sdc = _code(SDC)
    # DS-P3.479: the legacy snake_case stems stay in the list next to the camelCase ones, so a cut spelled either way is caught
    for name in ("spi_edge_", "i2c_edge_", "uart_edge_meta_r", "can_edge_", "emio_probe", "emioProbe",
                 "spiEdge", "i2cEdge", "uartEdgeMeta_r", "canEdge", "_ds_cdc_first_stage"):
        assert name not in sdc, f"de25_timing.sdc still names {name!r} in a command; the first stages carry no exception"
    assert "No timing exception is declared on these" in SDC.read_text(encoding="utf-8"), (
        "the SDC does not state the measured first-stage contract"
    )


def test_the_build_runs_the_report_script_and_keeps_the_default_analysis() -> None:
    opts = _code(OPTIONS)
    assert re.search(r"file join \[file dirname \[info script\]\] ds_cdc_first_stage_report\.tcl", opts)
    assert re.search(r"set_global_assignment\s+-name\s+TIMING_ANALYZER_REPORT_SCRIPT\s+\$_ds_cdc_report_script", opts)
    assert re.search(r"set_global_assignment\s+-name\s+TIMING_ANALYZER_REPORT_SCRIPT_INCLUDE_DEFAULT_ANALYSIS\s+ON", opts), (
        "without INCLUDE_DEFAULT_ANALYSIS ON a custom report script replaces the default timing analysis"
    )
    script = _code(REPORT_SCRIPT)
    # Arrivals from other clocks and from ports are counted for setup AND hold (a setup-only false path on a
    # delayed pin leaves a timed hold arrival); the per-register lines make a single-endpoint cut visible.
    assert re.search(r"proc\s+_ds_count\s+\{from_kind from regs \{analyses \{setup hold\}\}\}", script), (
        "the report script does not count setup and hold arrivals by default"
    )
    assert re.search(r"_ds_count clock \$_ds_other_clks \$_regs\]", script) and re.search(r"_ds_count node \[all_inputs\] \$_regs\]", script), (
        "the other-clock and port counts do not use the setup+hold default"
    )
    assert re.search(r'puts \$_ds_fp "reg \$_name ', script), "the report script does not list per-register clk_sys arrivals"
    assert re.search(r'puts \$_ds_fp "revision \[get_current_revision\] dir \[file normalize \[pwd\]\]"', script)
    for name in FAMILIES:
        assert re.search(rf"^\s*{name}\s+\{{i_core\|\S+ \*\|i_core\|\S+\}}", script, re.M), (
            f"the report script does not count family {name} in both i_core forms"
        )


def test_the_target_runs_its_inventory_then_the_check() -> None:
    hooks = yaml.safe_load(TARGET.read_text(encoding="utf-8"))["tcl_hooks"]["post_implementation"]
    inv = "hw/quartus/de25/ds_cdc_first_stage_inventory_de25_datalogger.tcl"
    chk = "hw/quartus/de25/ds_cdc_first_stage_check.tcl"
    assert inv in hooks and chk in hooks, f"de25_datalogger post_implementation hooks {hooks} lack the inventory or the check"
    assert hooks.index(inv) < hooks.index(chk), "the inventory must be sourced before the check"


def test_the_measured_clean_report_passes_and_is_consumed(tmp_path: Path) -> None:
    r = run_check(tmp_path, report_text(CLEAN))
    assert r.returncode == 0, f"the check rejected the clean report: {r.stdout}{r.stderr}"
    assert "CDC first-stage check passed for de25_datalogger" in r.stdout
    assert not (tmp_path / "ds_cdc_first_stage.rpt").exists() and (tmp_path / "ds_cdc_first_stage.rpt.judged").exists(), (
        "the judged report was left in place, so a later run could reuse it"
    )


def test_a_stub_pruned_can_stage_is_declared_acceptable_on_this_target(tmp_path: Path) -> None:
    r = run_check(tmp_path, report_text(dict(CLEAN, can=(0, 0, 0, 0))))
    assert r.returncode == 0, f"the declared optional CAN stage failed: {r.stderr}"


def test_a_delayed_input_port_arrival_fails(tmp_path: Path) -> None:
    r = run_check(tmp_path, report_text(dict(CLEAN, uart=(1, 0, 1, 4))))   # the planted set_input_delay on GPIO_D[8]
    assert r.returncode != 0 and "uart (from_other_clocks 0, from_input_ports 1)" in r.stderr, r.stderr


def test_an_arrival_from_another_clock_fails(tmp_path: Path) -> None:
    r = run_check(tmp_path, report_text(dict(CLEAN, spi=(4, 3, 0, 11))))
    assert r.returncode != 0 and "spi (from_other_clocks 3, from_input_ports 0)" in r.stderr, r.stderr


def test_a_selector_that_no_longer_matches_fails(tmp_path: Path) -> None:
    r = run_check(tmp_path, report_text(dict(CLEAN, emio_probe=(0, 0, 0, 0))))
    assert r.returncode != 0 and "emio_probe (regs 0 below the inventory's 28" in r.stderr, r.stderr


def test_a_cut_that_removes_the_clk_sys_timing_fails(tmp_path: Path) -> None:
    # A wildcard destination cut keeps the registers but removes every same-clock arrival.
    r = run_check(tmp_path, report_text(dict(CLEAN, emio_probe=(28, 0, 0, 0))))
    assert r.returncode != 0 and "emio_probe (from_clk_sys 0 below the inventory's 1" in r.stderr, r.stderr


def test_a_report_left_by_an_earlier_run_fails(tmp_path: Path) -> None:
    r = run_check(tmp_path, report_text(CLEAN), stale=True)
    assert r.returncode != 0 and "older than deepskopion.fit.finalize.rpt" in r.stderr, r.stderr


def test_the_check_fails_when_it_cannot_judge(tmp_path: Path) -> None:
    cases = {
        "missing report": (None, INVENTORY, "not found"),
        "no END": (report_text(CLEAN, end=False), INVENTORY, "incomplete"),
        "missing family": (report_text({k: v for k, v in CLEAN.items() if k != "can"}), INVENTORY, "family 'can'"),
        "no clocks": (report_text(CLEAN, header="u_fabric_pll_clocks 0 clk_sys 0"), INVENTORY, "cannot be classified"),
        "no inventory": (report_text(CLEAN), None, "no CDC first-stage inventory"),
    }
    for label, (rep, inv, needle) in cases.items():
        r = run_check(tmp_path, rep, inventory=inv)
        assert r.returncode != 0 and needle in r.stderr, f"{label}: rc {r.returncode}, stderr {r.stderr!r}"


def test_a_cut_on_a_single_endpoint_fails(tmp_path: Path) -> None:
    # One EMIO bit loses its clk_sys timing; the family count stays above its floor of 1.
    r = run_check(tmp_path, report_text(CLEAN, zero_regs=("emio_probe_first_stage_r[7]",)))
    assert r.returncode != 0 and "emio_probe (emio_probe_first_stage_r[7] has no timed clk_sys arrival" in r.stderr, r.stderr


def test_a_report_for_another_revision_or_directory_fails(tmp_path: Path) -> None:
    other_rev = run_check(tmp_path, report_text(CLEAN, revision="other_revision"))
    assert other_rev.returncode != 0 and "was not written by this project's timing analysis" in other_rev.stderr, other_rev.stderr
    other_dir = run_check(tmp_path, report_text(CLEAN, rdir="/elsewhere/build/de25_datalogger/project"))
    assert other_dir.returncode != 0 and "was not written by this project's timing analysis" in other_dir.stderr, other_dir.stderr


# A minimal stand-in for the Quartus timing commands the report script uses: collections are Tcl lists, and
# get_timing_paths returns one element per timed path from the table below (keyed launch/register/analysis).
_STA_STUB = r'''
set ::regs {
    {i_core|spiEdge?*Sync_r[0] *|i_core|spiEdge?*Sync_r[0]} {i_core|spiEdgeSclkSync_r[0] i_core|spiEdgeSsSync_r[0]}
    {i_core|i2cEdge?*Sync_r[0] *|i_core|i2cEdge?*Sync_r[0]} {i_core|i2cEdgeSclSync_r[0]}
    {i_core|uartEdgeMeta_r *|i_core|uartEdgeMeta_r} {i_core|uartEdgeMeta_r}
    {i_core|canEdge?*Sync_r[0] *|i_core|canEdge?*Sync_r[0]} {}
    {i_core|emioProbeSync_r[*][0] *|i_core|emioProbeSync_r[*][0]} {i_core|emioProbeSync_r[2][0] i_core|emioProbeSync_r[7][0]}
}
proc get_clocks {args} { set p [lindex $args end]; if {$p eq {u_fabric_pll|*}} { return {clk_sys pll_ref} } else { return {clk_sys} } }
proc all_clocks {} { return {clk_sys pll_ref emif_clk tck} }
proc remove_from_collection {a b} { set o {}; foreach x $a { if {[lsearch -exact $b $x] < 0} { lappend o $x } }; return $o }
proc get_collection_size {c} { return [llength $c] }
proc get_clock_info {args} { return [lindex $args end] }
proc get_current_revision {} { return deepskopion }
proc all_inputs {} { return {GPIO_D[8]} }
proc post_message {args} {}
proc get_register_info {args} { return [lindex $args end] }
proc get_registers {args} {
    set p [lindex $args end]
    if {[dict exists $::regs $p]} { return [dict get $::regs $p] }
    return [list $p]
}
proc foreach_in_collection {var coll body} { upvar 1 $var v; foreach v $coll { uplevel 1 $body } }
proc get_timing_paths {args} {
    set from {}; set to {}; set an setup
    for {set i 0} {$i < [llength $args]} {incr i} {
        switch -- [lindex $args $i] {
            -from_clock - -from { incr i; set from [lindex $args $i] }
            -to { incr i; set to [lindex $args $i] }
            -setup { set an setup } -hold { set an hold }
        }
    }
    set n 0
    foreach f $from { foreach r $to { if {[dict exists $::paths "$f $r $an"]} { incr n [dict get $::paths "$f $r $an"] } } }
    return [lrepeat $n p]
}
'''


def _run_report_script(tmp_path: Path, paths: dict[str, int]) -> str:
    tclsh = shutil.which("tclsh8.6") or shutil.which("tclsh")
    assert tclsh, "tclsh is required to run the real report script (DS-P2.466)"
    table = " ".join("{%s} %d" % (k, v) for k, v in paths.items())
    driver = tmp_path / "sta_driver.tcl"
    driver.write_text(_STA_STUB + f"set ::paths [dict create {table}]\nsource {{{REPORT_SCRIPT}}}\n", encoding="utf-8")
    r = subprocess.run([tclsh, str(driver)], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, f"the report script failed under the stand-in: {r.stderr}"
    return (tmp_path / "ds_cdc_first_stage.rpt").read_text(encoding="utf-8")


def test_the_report_script_writes_per_register_lines_and_counts_hold(tmp_path: Path) -> None:
    rpt = _run_report_script(tmp_path, {
        "clk_sys i_core|spiEdgeSclkSync_r[0] setup": 2,
        "clk_sys i_core|spiEdgeSsSync_r[0] setup": 1,
        "clk_sys i_core|uartEdgeMeta_r setup": 3,
        "GPIO_D[8] i_core|uartEdgeMeta_r hold": 1,          # a setup-only false path leaves this hold arrival
        "clk_sys i_core|emioProbeSync_r[2][0] setup": 5,
        "emif_clk i_core|emioProbeSync_r[7][0] hold": 2,
    })
    assert re.search(r"^revision deepskopion dir \S+$", rpt, re.M), rpt
    assert "family spi regs 2 from_other_clocks 0 from_input_ports 0 from_clk_sys 3" in rpt, rpt
    assert "family uart regs 1 from_other_clocks 0 from_input_ports 1 from_clk_sys 3" in rpt, rpt
    assert "family emio_probe regs 2 from_other_clocks 2 from_input_ports 0 from_clk_sys 5" in rpt, rpt
    assert "reg spi spiEdgeSclkSync_r[0] from_clk_sys 2" in rpt and "reg spi spiEdgeSsSync_r[0] from_clk_sys 1" in rpt, rpt
    assert "reg emio_probe emioProbeSync_r[7][0] from_clk_sys 0" in rpt, rpt
    assert "family can regs 0 from_other_clocks 0 from_input_ports 0 from_clk_sys 0" in rpt and rpt.endswith("END\n"), rpt
