# rr unknown-llm (AI-generated)
# DS-P2.466: timing analyzer report script (TIMING_ANALYZER_REPORT_SCRIPT, set by
# de25_project_options.tcl with the default analysis kept). It runs inside the
# build's own timing analysis, with the timing netlist and every SDC already
# applied, and counts the timed setup and hold paths that reach the CDC first stages of
# the portable core, by launch source:
#   from_other_clocks  setup + hold paths launched by a clock outside the
#                      u_fabric_pll family (clk_sys, its CLOCK2_50 reference and
#                      the PLL counters)
#   from_input_ports   setup + hold paths launched at an input port with a delay
#   from_clk_sys       setup paths launched by clk_sys (expected; these stay timed)
# and, per first-stage register, its timed clk_sys setup arrivals ("reg" lines),
# so a cut on a single endpoint is visible. The header records the revision and
# the directory the analysis ran in, which the check matches to the build.
# It writes ds_cdc_first_stage.rpt beside the other reports and never fails by
# itself: ds_cdc_first_stage_check.tcl (post-implementation hook) judges it.

set _ds_rpt_file "ds_cdc_first_stage.rpt"
set _ds_families [list \
    spi        {i_core|spiEdge?*Sync_r[0] *|i_core|spiEdge?*Sync_r[0]} \
    i2c        {i_core|i2cEdge?*Sync_r[0] *|i_core|i2cEdge?*Sync_r[0]} \
    uart       {i_core|uartEdgeMeta_r *|i_core|uartEdgeMeta_r} \
    can        {i_core|canEdge?*Sync_r[0] *|i_core|canEdge?*Sync_r[0]} \
    emio_probe {i_core|emioProbeSync_r[*][0] *|i_core|emioProbeSync_r[*][0]}]
set _ds_max_paths 100000

set _ds_sync_clks [get_clocks -nowarn {u_fabric_pll|*}]
set _ds_sys_clk [get_clocks -nowarn {u_fabric_pll|de25_fabric_pll_outclk0}]
set _ds_other_clks [remove_from_collection [all_clocks] $_ds_sync_clks]
set _ds_other_names {}
foreach_in_collection _c $_ds_other_clks { lappend _ds_other_names [get_clock_info -name $_c] }

proc _ds_count {from_kind from regs {analyses {setup hold}}} {
    global _ds_max_paths
    if {[get_collection_size $regs] == 0 || [get_collection_size $from] == 0} { return 0 }
    set n 0
    foreach a $analyses {
        if {$from_kind eq "clock"} {
            set p [get_timing_paths -from_clock $from -to $regs -$a -npaths $_ds_max_paths]
        } else {
            set p [get_timing_paths -from $from -to $regs -$a -npaths $_ds_max_paths]
        }
        incr n [get_collection_size $p]
    }
    return $n
}
proc _ds_short {name} { regsub {^.*?i_core\|} $name {} name; return $name }

set _ds_fp [open $_ds_rpt_file w]
puts $_ds_fp "DS-P2.466 CDC first-stage report"
puts $_ds_fp "revision [get_current_revision] dir [file normalize [pwd]]"
puts $_ds_fp "u_fabric_pll_clocks [get_collection_size $_ds_sync_clks] clk_sys [get_collection_size $_ds_sys_clk]"
puts $_ds_fp "other_clocks [llength $_ds_other_names]: [join $_ds_other_names {, }]"
foreach {_name _pats} $_ds_families {
    set _regs [get_registers -nowarn $_pats]
    set _n_other [_ds_count clock $_ds_other_clks $_regs]
    set _n_ports [_ds_count node [all_inputs] $_regs]
    set _n_sys [_ds_count clock $_ds_sys_clk $_regs setup]
    set _line "family $_name regs [get_collection_size $_regs] from_other_clocks $_n_other from_input_ports $_n_ports from_clk_sys $_n_sys"
    puts $_ds_fp $_line
    post_message -type info "DS-P2.466: $_line"
    foreach_in_collection _r $_regs {
        set _one [get_registers -nowarn [get_register_info -name $_r]]
        puts $_ds_fp "reg $_name [_ds_short [get_register_info -name $_r]] from_clk_sys [_ds_count clock $_ds_sys_clk $_one setup]"
    }
}
puts $_ds_fp "END"
close $_ds_fp
