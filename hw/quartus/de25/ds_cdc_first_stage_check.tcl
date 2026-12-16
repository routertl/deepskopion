# rr unknown-llm (AI-generated)
# DS-P2.466: post-implementation hook (tcl_hooks.post_implementation). Judges
# ds_cdc_first_stage.rpt, which ds_cdc_first_stage_report.tcl writes during the
# build's timing analysis. The CDC first stages of the portable core carry no
# timing exception (de25_timing.sdc states the measured contract). The build
# fails when:
#   - any timed setup path reaches them from a clock outside the u_fabric_pll
#     family or from an input port with a delay (a new asynchronous arrival);
#   - a family has fewer first-stage registers than the target's inventory
#     declares (a selector that no longer matches);
#   - a family has fewer timed clk_sys arrivals than the inventory's floor (a
#     cut that removed the same-clock timing);
#   - a first-stage register of such a family has no timed clk_sys arrival (a
#     cut on a single endpoint);
#   - the report is missing, incomplete, older than the current fit, or written
#     for another revision or directory (a report left by an earlier run, or
#     lying elsewhere, never stands in for this one). Only
#     $g_project_dir/ds_cdc_first_stage.rpt is read.
# The target's inventory hook (listed just before this one) sets
# ::ds_cdc_inventory. The report is consumed after judging.
# Known gap (RTL-P2.2898): rr skips tcl_hooks.post_implementation when it reuses
# a surviving fit, so this check does not run on that path.

set _ds_rpt_name "ds_cdc_first_stage.rpt"
set _ds_families {spi i2c uart can emio_probe}

if {![info exists ::ds_cdc_inventory] || ![info exists ::ds_cdc_inventory_target]} {
    error "DS-P2.466: no CDC first-stage inventory; list the target's ds_cdc_first_stage_inventory_<target>.tcl before this hook"
}
if {![info exists g_project_dir] || ![info exists g_project_name]} {
    error "DS-P2.466: g_project_dir / g_project_name are not set; the check cannot locate this build's timing report"
}
if {![info exists g_reports_dir]} { set g_reports_dir "reports" }
# The report is read from the active Quartus project directory only (rr opens
# the project at $g_project_dir/$g_project_name), never from another location.
set _ds_dir [file normalize $g_project_dir]
set _ds_rpt [file join $_ds_dir $_ds_rpt_name]
if {![file exists $_ds_rpt]} {
    error "DS-P2.466: $_ds_rpt not found; the CDC first-stage check did not run"
}
# Freshness: the report must not be older than the fit it describes.
set _ds_fit [file join $_ds_dir "${g_project_name}.fit.finalize.rpt"]
if {![file exists $_ds_fit]} {
    error "DS-P2.466: $_ds_fit not found; the report cannot be tied to the current fit"
}
if {[file mtime $_ds_rpt] < [file mtime $_ds_fit]} {
    error "DS-P2.466: $_ds_rpt is older than [file tail $_ds_fit]; it was left by an earlier run, not written by this timing analysis"
}

set _ds_fp [open $_ds_rpt r]
set _ds_text [read $_ds_fp]
close $_ds_fp
catch { file mkdir $g_reports_dir; file copy -force $_ds_rpt [file join $g_reports_dir $_ds_rpt_name] }
file rename -force $_ds_rpt "$_ds_rpt.judged"

if {![regexp -line {^END$} $_ds_text]} { error "DS-P2.466: $_ds_rpt is incomplete (no END line)" }
if {![regexp -line {^revision (\S+) dir (.+)$} $_ds_text -> _ds_rev _ds_rdir] || $_ds_rev ne $g_project_name || [file normalize $_ds_rdir] ne $_ds_dir} {
    error "DS-P2.466: $_ds_rpt was not written by this project's timing analysis (expected revision $g_project_name in $_ds_dir)"
}
if {![regexp -line {^u_fabric_pll_clocks (\d+) clk_sys (\d+)$} $_ds_text -> _ds_nsync _ds_nsys] || $_ds_nsync == 0 || $_ds_nsys == 0} {
    error "DS-P2.466: $_ds_rpt does not show the u_fabric_pll clocks and clk_sys; launch sources cannot be classified"
}
set _ds_bad [list]
foreach _f $_ds_families {
    if {![dict exists $::ds_cdc_inventory $_f]} {
        error "DS-P2.466: the $::ds_cdc_inventory_target inventory has no entry for first-stage family '$_f'"
    }
    lassign [dict get $::ds_cdc_inventory $_f] _min_regs _min_sys
    set _re "^family $_f regs (\\d+) from_other_clocks (\\d+) from_input_ports (\\d+) from_clk_sys (\\d+)\$"
    if {![regexp -line $_re $_ds_text -> _regs _other _ports _sys]} {
        error "DS-P2.466: $_ds_rpt has no line for first-stage family '$_f'"
    }
    puts "DS-P2.466: family $_f regs $_regs (min $_min_regs) from_other_clocks $_other from_input_ports $_ports from_clk_sys $_sys (min $_min_sys)"
    if {$_other > 0 || $_ports > 0} {
        lappend _ds_bad "$_f (from_other_clocks $_other, from_input_ports $_ports)"
    }
    if {$_regs < $_min_regs} {
        lappend _ds_bad "$_f (regs $_regs below the inventory's $_min_regs: the selector no longer matches)"
    }
    if {$_sys < $_min_sys} {
        lappend _ds_bad "$_f (from_clk_sys $_sys below the inventory's $_min_sys: same-clock timing was removed)"
    }
    # Per endpoint: every first-stage register of a family with a clk_sys floor
    # keeps at least one timed clk_sys arrival (a cut on one endpoint shows here).
    set _reglines [regexp -all -inline -line "^reg $_f (\\S+) from_clk_sys (\\d+)\$" $_ds_text]
    if {[llength $_reglines] / 3 != $_regs} {
        lappend _ds_bad "$_f ([expr {[llength $_reglines] / 3}] reg lines for $_regs registers: the report is inconsistent)"
    }
    if {$_min_sys > 0} {
        foreach {_m _rname _rsys} $_reglines {
            if {$_rsys == 0} { lappend _ds_bad "$_f ($_rname has no timed clk_sys arrival: same-clock timing was removed at this endpoint)" }
        }
    }
}
if {[llength $_ds_bad] > 0} {
    error "DS-P2.466: CDC first-stage check failed for $::ds_cdc_inventory_target: [join $_ds_bad {; }]. These first stages carry no timing exception by design; a change here needs its own constraint and a review."
}
puts "DS-P2.466: CDC first-stage check passed for $::ds_cdc_inventory_target (no timed arrival from a clock outside u_fabric_pll or a delayed input port; inventory and clk_sys floors met)"
