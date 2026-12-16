#------------------------------------------------------------------------------
# classic_xb_slave.xdc — cross-board eye pair, slave image (DS-P3.441).
# Pin LOCATIONS come from routertl/boards/zybo/pinout.yml via hardware.pins in
# bench/targets/classic_xb_slave.yml.
#------------------------------------------------------------------------------

# Data lane Y14 (jc[6]) and forwarded clock U14 (jd[2], SRCC into a BUFG): LVCMOS33 inputs.
set_property IOSTANDARD LVCMOS33 [get_ports {{jc[6]} {jd[2]}}]

# The forwarded bit clock: 100 MHz at the master's base profile (EYE_CONTROL freq_sel 0).
create_clock -name xb_rx_clk -period 10.000 [get_ports {jd[2]}]

# The data lane is measured by the IDELAY sweep, not timed: no input delay on jc[6].
# clk_sys (clk_fpga_0) and xb_rx_clk come from different boards and are asynchronous.
# Every crossing is 2-FF synchronised in RTL (ASYNC_REG); false-path the first-stage D pins.
set_false_path -to [get_pins -hier -filter {NAME =~ *rst_rx_meta_r_reg/D}]       -quiet
set_false_path -to [get_pins -hier -filter {NAME =~ *eye_start_meta_r_reg/D}]    -quiet
set_false_path -to [get_pins -hier -filter {NAME =~ *sel_meta_r_reg/D}]          -quiet
set_false_path -to [get_pins -hier -filter {NAME =~ *tap_meta_r_reg[*]/D}]       -quiet
set_false_path -to [get_pins -hier -filter {NAME =~ *busy_meta_r_reg/D}]         -quiet
set_false_path -to [get_pins -hier -filter {NAME =~ *done_meta_r_reg/D}]         -quiet
set_false_path -to [get_pins -hier -filter {NAME =~ *lock_meta_r_reg/D}]         -quiet
set_false_path -to [get_pins -hier -filter {NAME =~ *rxhb_meta_r_reg/D}]         -quiet
set_false_path -to [get_pins -hier -filter {NAME =~ *pb_meta_r_reg[*]/D}]        -quiet
set_false_path -to [get_pins -hier -filter {NAME =~ *apptap_meta_r_reg[*]/D}]    -quiet
# 48-bit counters, quasi-static (read after DONE): bound the bus skew to one clk_sys period.
set_max_delay -datapath_only 10.000 -to [get_pins -hier -filter {NAME =~ *err_cnt_s1_r_reg[*]/D}] -quiet
set_max_delay -datapath_only 10.000 -to [get_pins -hier -filter {NAME =~ *bit_cnt_s1_r_reg[*]/D}] -quiet
# BIT_TARGET (clk_sys register) feeds eye_rx in xb_rx_clk: quasi-static, written before START.
set_false_path -from [get_clocks clk_fpga_0] -to [get_clocks xb_rx_clk] -quiet
