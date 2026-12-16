#------------------------------------------------------------------------------
# classic_xb_master.xdc — cross-board eye pair, master image (DS-P3.441).
# Pin LOCATIONS come from routertl/boards/zybo/pinout.yml via hardware.pins in
# bench/targets/classic_xb_master.yml. This file sets the lane IO standard and
# drive (the pin facts of the cable the Classics carry) and the control CDC.
#------------------------------------------------------------------------------

# Data lane Y14 (jc[6]) and forwarded bit clock U14 (jd[2]): LVCMOS33, DRIVE 16, SLEW FAST.
set_property -dict {IOSTANDARD LVCMOS33 DRIVE 16 SLEW FAST} [get_ports {{jc[6]} {jd[2]}}]

# Control CDC clk_sys (clk_fpga_0) -> eye_clk: quasi-static levels (TX_MODE, clock polarity),
# 2-FF synchronised in RTL (ASYNC_REG); false-path the first-stage D pins.
set_false_path -to [get_pins -hier -filter {NAME =~ *tx_mode_meta_r_reg[*]/D}] -quiet
set_false_path -to [get_pins -hier -filter {NAME =~ *fwd_inv_meta_r_reg/D}]    -quiet
# Status CDC eye_clk -> clk_sys: MMCM lock, 2-FF synchronised.
set_false_path -to [get_pins -hier -filter {NAME =~ *mmlk_meta_r_reg/D}]       -quiet
