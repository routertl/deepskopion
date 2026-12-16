# rr unknown-llm (AI-generated)
#------------------------------------------------------------------------------
# ds_cdc_first_stage_check_impl.tcl — first-stage timing check, per register group
# (DS-P2.467 EMIO probe, DS-P2.472 SPI edge; tcl_hooks.post_implementation,
# Vivado, routed design open)
#------------------------------------------------------------------------------
# The synchroniser first stages listed in the target's inventory carry no timing
# exception; hw/xdc/timing.xdc states the measured contract. This hook keeps it
# true on every build. For EACH group it fails the build when:
#   - a timed setup or hold path reaches a first stage from a clock other than
#     the core clock (a new asynchronous arrival that needs its own constraint);
#   - a timed setup or hold path reaches a first stage from an input port (a
#     port that gained an input delay);
#   - the number of registers the group's selector matches differs from the
#     group's inventory (a selector that no longer matches, or a width change);
#   - a first stage has no timed setup path from the core clock (same-clock
#     timing was removed, e.g. by a restored -to cut), unless the group declares
#     it as having no core arrival (a constant input); a declared one that gains
#     a timed core arrival fails too, so the inventory stays exact.
# Every group prints its own line; the build fails if ANY group fails, so one
# group passing never hides another's failure.
# The target's inventory hook, listed just before this one, sets ::ds_cdc_target,
# ::ds_cdc_core_clock and ::ds_cdc_groups, a list of groups, each
# {label selector count no_core_arrival}: selector is a NAME glob for
# get_cells -hier, no_core_arrival a list of register names (possibly empty).
# Known gap (RTL-P2.2898): rr skips tcl_hooks.post_implementation when it reuses
# a surviving fit, so this check does not run on that path.
#------------------------------------------------------------------------------

if {![info exists ::ds_cdc_target] || ![info exists ::ds_cdc_core_clock] || ![info exists ::ds_cdc_groups] || [llength $::ds_cdc_groups] == 0} {
	error "DS-P2.467: no first-stage inventory; list the target's ds_cdc_first_stage_inventory_<target>.tcl before this hook"
}

proc _ds_timed {paths} {
	# Paths STA times: a slack is reported and no false-path exception applies.
	set n 0
	foreach p $paths {
		set ex [get_property EXCEPTION $p]
		set sl [get_property SLACK $p]
		if {$sl ne "" && ![string match -nocase *false* $ex]} { incr n }
	}
	return $n
}

set _ds_core [get_clocks -quiet $::ds_cdc_core_clock]
if {[llength $_ds_core] != 1} {
	error "DS-P2.467: core clock $::ds_cdc_core_clock not found; launch sources cannot be classified"
}
set _ds_others [list]
foreach _c [get_clocks] {
	if {[get_property NAME $_c] ne $::ds_cdc_core_clock} { lappend _ds_others $_c }
}
puts "DS-P2.467: $::ds_cdc_target first-stage groups [llength $::ds_cdc_groups]; core clock $::ds_cdc_core_clock; other clocks checked: [join [get_property NAME $_ds_others] {, }]"

set _ds_failed [list]
foreach _g $::ds_cdc_groups {
	if {[llength $_g] != 4} { error "DS-P2.467: inventory group '$_g' is not {label selector count no_core_arrival}" }
	lassign $_g _ds_label _ds_sel _ds_inv _ds_nocore
	set _ds_regs [get_cells -quiet -hier -filter "NAME =~ $_ds_sel"]
	set _ds_n [llength $_ds_regs]
	set _ds_bad [list]
	if {$_ds_n != $_ds_inv} {
		lappend _ds_bad "registers $_ds_n, inventory $_ds_inv (the selector no longer matches or the width changed)"
	}
	set _ds_worst ""
	if {$_ds_n > 0} {
		foreach _c $_ds_others {
			set _t 0
			foreach _a {-setup -hold} {
				incr _t [_ds_timed [get_timing_paths -quiet -from $_c -to $_ds_regs $_a -max_paths 100000 -nworst 1]]
			}
			if {$_t > 0} { lappend _ds_bad "$_t timed path(s) from clock [get_property NAME $_c]" }
		}
		set _t 0
		foreach _a {-setup -hold} {
			incr _t [_ds_timed [get_timing_paths -quiet -from [all_inputs] -to $_ds_regs $_a -max_paths 100000 -nworst 1]]
		}
		if {$_t > 0} { lappend _ds_bad "$_t timed path(s) from input ports" }
		set _ds_names [get_property NAME $_ds_regs]
		foreach _x $_ds_nocore {
			if {[lsearch -exact $_ds_names $_x] < 0} { lappend _ds_bad "declared no-core-arrival register $_x is not in the group" }
		}
		foreach _r $_ds_regs {
			set _nm [get_property NAME $_r]
			set _declared [expr {[lsearch -exact $_ds_nocore $_nm] >= 0}]
			# Setup and hold are checked apart: a hold-only (or setup-only) cut leaves the other timed.
			foreach _a {setup hold} {
				set _p [get_timing_paths -quiet -from $_ds_core -to $_r -$_a -max_paths 1 -nworst 1]
				if {[_ds_timed $_p] == 0} {
					if {!$_declared} { lappend _ds_bad "$_nm has no timed $::ds_cdc_core_clock arrival (same-clock timing was removed) for $_a" }
				} else {
					if {$_declared} { lappend _ds_bad "$_nm is declared without a core arrival but has a timed $::ds_cdc_core_clock arrival (the inventory is stale) for $_a" }
					if {$_a eq "setup"} {
						set _s [get_property SLACK $_p]
						if {$_ds_worst eq "" || $_s < $_ds_worst} { set _ds_worst $_s }
					}
				}
			}
		}
	}
	if {[llength $_ds_bad] > 0} {
		puts "DS-P2.467: $_ds_label first-stage check FAILED for $::ds_cdc_target: [join $_ds_bad {; }]"
		lappend _ds_failed "$_ds_label: [join $_ds_bad {; }]"
	} else {
		puts "DS-P2.467: $_ds_label first-stage check passed for $::ds_cdc_target ($_ds_n registers; [expr {$_ds_n - [llength $_ds_nocore]}] with a timed $::ds_cdc_core_clock arrival, [llength $_ds_nocore] declared constant; worst timed setup slack $_ds_worst ns; no timed arrival from another clock or an input port)"
	}
}
if {[llength $_ds_failed] > 0} {
	error "DS-P2.467: first-stage check failed for $::ds_cdc_target: [join $_ds_failed { | }]. These first stages carry no timing exception by design; a change here needs its own constraint and a review."
}
