# rr unknown-llm (AI-generated)
# DS-P2.466: expected CDC first-stage inventory of the de25_datalogger target,
# read by ds_cdc_first_stage_check.tcl (listed before it in
# tcl_hooks.post_implementation). Per family: {minimum first-stage registers,
# minimum timed clk_sys arrivals}. Measured on the bfb3a208 build (2026-12-07):
# spi 4 regs / 11 clk_sys paths, i2c 2/7, uart 1/3, can 1/0, emio_probe 28/256.
# can: this target builds the CTU CAN FD stub, whose CAN_tx is tied high, so both
# CAN first-stage inputs are constant and Quartus may optimise the stage away;
# 0 registers and 0 clk_sys arrivals are declared acceptable here.
set ::ds_cdc_inventory_target de25_datalogger
set ::ds_cdc_inventory {
    spi        {4 1}
    i2c        {2 1}
    uart       {1 1}
    can        {0 0}
    emio_probe {28 1}
}
