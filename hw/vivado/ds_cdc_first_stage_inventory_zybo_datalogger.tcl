# rr unknown-llm (AI-generated)
# First-stage inventory of the zybo_datalogger target, read by ds_cdc_first_stage_check_impl.tcl
# (listed after it in tcl_hooks.post_implementation). One group per synchroniser family:
# {label selector count no_core_arrival}.
# EMIO (DS-P2.467, measured on the bfb3a208 routed build, 2026-12-07): 31 first-stage registers
# (*emioProbeSync_r_reg[*][0]); 30 have clk_fpga_0 fan-in and a timed setup arrival once the old
# -to cut is gone (worst +2.708 ns). emioProbeSync_r_reg[5][0] has no fan-in startpoint at all
# (its probe bit is a constant on this target).
# SPI edge (DS-P2.472, measured on the fceb3e56 routed build, 2026-12-07): 4 first-stage registers
# (spiEdge{Miso,Mosi,Sclk,Ss}Sync_r_reg[0]), each with clk_fpga_0 fan-in; once the old -to cut is
# gone their 4 setup and 4 hold paths are timed (worst setup +4.528 ns, hold +0.807 ns).
set ::ds_cdc_target zybo_datalogger
set ::ds_cdc_core_clock clk_fpga_0
set ::ds_cdc_groups [list \
	[list EMIO {*emioProbeSync_r_reg[*][0]*} 31 [list {i_core/emioProbeSync_r_reg[5][0]}]] \
	[list {SPI edge} {*spiEdge?*Sync_r_reg[0]*} 4 [list]] \
]
