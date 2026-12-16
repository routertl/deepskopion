-- rr unknown-llm (AI-generated)
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-------------------------------------------------------------------------------
-- Title      : tb_ddr_stream_version_ds_p2_498
-- Project    : deepskopion / DS-P2.498 DDR_STREAM_VERSION read-back
-------------------------------------------------------------------------------
-- deepskopion_core with the DDR backend as a generic and its AXI-lite read
-- channel exposed, so a test reads DDR_STREAM_VERSION (0x0178) through the
-- real regbank for each backend: "axi" (Zynq/DE25 body), "fic" (PolarFire
-- body) and "none" (no DDR body). The AXI master side of the DDR body is tied
-- idle: nothing is written to DDR, only the regbank is read.
-------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

library tich;
use tich.datalogger_config_pkg.all;

library rr;

entity tb_ddr_stream_version_ds_p2_498 is
  generic (
    G_DDR_BACKEND : string := "axi"
  );
  port (
    CLK_DDR        : in  std_logic;
    RST_DDR        : in  std_logic;
    CLK_SYS        : in  std_logic;
    RST_SYS        : in  std_logic;
    S_AXIL_ARADDR  : in  std_logic_vector(31 downto 0);
    S_AXIL_ARVALID : in  std_logic;
    S_AXIL_ARREADY : out std_logic;
    S_AXIL_RDATA   : out std_logic_vector(31 downto 0);
    S_AXIL_RRESP   : out std_logic_vector(1 downto 0);
    S_AXIL_RVALID  : out std_logic;
    S_AXIL_RREADY  : in  std_logic
  );
end entity tb_ddr_stream_version_ds_p2_498;

architecture str of tb_ddr_stream_version_ds_p2_498 is
  signal dummy_axi_h2c : rr.ddr_stream_pkg.axi4_h2c_bus_t;
  signal dummy_axi_c2h : rr.ddr_stream_pkg.axi4_c2h_bus_t := (
    AWREADY => '0', WREADY => '0',
    BID => (others => '0'), BRESP => (others => '0'), BVALID => '0',
    ARREADY => '0',
    RID => (others => '0'), RDATA => (others => '0'), RRESP => (others => '0'),
    RLAST => '0', RVALID => '0'
  );
begin
  u_core : entity tich.deepskopion_core
    generic map (
      G_DDR_BACKEND => G_DDR_BACKEND
    )
    port map (
      clk_sys_i            => CLK_SYS,
      rst_sys_i            => RST_SYS,
      clk_ddr_i            => CLK_DDR,
      rst_ddr_i            => RST_DDR,
      led                  => open,
      ja                   => (others => '0'),
      jb                   => (others => '0'),
      s_axil_awaddr_i      => (others => '0'),
      s_axil_awprot_i      => (others => '0'),
      s_axil_awvalid_i     => '0',
      s_axil_awready_o     => open,
      s_axil_wdata_i       => (others => '0'),
      s_axil_wstrb_i       => (others => '0'),
      s_axil_wvalid_i      => '0',
      s_axil_wready_o      => open,
      s_axil_bresp_o       => open,
      s_axil_bvalid_o      => open,
      s_axil_bready_i      => '1',
      s_axil_araddr_i      => S_AXIL_ARADDR,
      s_axil_arprot_i      => (others => '0'),
      s_axil_arvalid_i     => S_AXIL_ARVALID,
      s_axil_arready_o     => S_AXIL_ARREADY,
      s_axil_rdata_o       => S_AXIL_RDATA,
      s_axil_rresp_o       => S_AXIL_RRESP,
      s_axil_rvalid_o      => S_AXIL_RVALID,
      s_axil_rready_i      => S_AXIL_RREADY,
      canfd0_apb_paddr_i   => (others => '0'),
      canfd0_apb_penable_i => '0',
      canfd0_apb_psel_i    => '0',
      canfd0_apb_pwrite_i  => '0',
      canfd0_apb_pwdata_i  => (others => '0'),
      canfd0_apb_prdata_o  => open,
      canfd0_apb_pready_o  => open,
      canfd0_apb_pslverr_o => open,
      canfd1_apb_paddr_i   => (others => '0'),
      canfd1_apb_penable_i => '0',
      canfd1_apb_psel_i    => '0',
      canfd1_apb_pwrite_i  => '0',
      canfd1_apb_pwdata_i  => (others => '0'),
      canfd1_apb_prdata_o  => open,
      canfd1_apb_pready_o  => open,
      canfd1_apb_pslverr_o => open,
      m_axi_h2c_o          => dummy_axi_h2c,
      m_axi_c2h_i          => dummy_axi_c2h,
      irq_o                => open,
      emio_uart_tx_i       => '1',
      emio_uart_rx_o       => open,
      emio_i2c_scl_o_i     => '1',
      emio_i2c_scl_t_i     => '1',
      emio_i2c_sda_o_i     => '1',
      emio_i2c_sda_t_i     => '1',
      emio_i2c_scl_i_o     => open,
      emio_i2c_sda_i_o     => open,
      emio_spi_sclk_o_i    => '0',
      emio_spi_sclk_t_i    => '1',
      emio_spi_mosi_o_i    => '0',
      emio_spi_mosi_t_i    => '1',
      emio_spi_miso_o_i    => '0',
      emio_spi_miso_t_i    => '1',
      emio_spi_ss_o_i      => '1',
      emio_spi_ss_t_i      => '1',
      emio_spi_sclk_i_o    => open,
      emio_spi_mosi_i_o    => open,
      emio_spi_miso_i_o    => open,
      emio_spi_ss_i_o      => open,
      emio_gpio_o_i        => '0',
      emio_gpio_t_i        => '1',
      emio_gpio_i_o        => open,
      emio_can0_tx_i       => '1',
      emio_can1_tx_i       => '1',
      emio_can_rx_o        => open,
      stim_uart_tx_o       => open,
      stim_i2c_scl_o_o     => open,
      stim_i2c_scl_t_o     => open,
      stim_i2c_sda_o_o     => open,
      stim_i2c_sda_t_o     => open,
      stim_spi_sclk_o_o    => open,
      stim_spi_mosi_o_o    => open,
      stim_spi_ss_o_o      => open,
      mss_uart_tx_i        => '1',
      mss_uart_rx_o        => open,
      mss_i2c_scl_oe_i     => '0',
      mss_i2c_sda_oe_i     => '0',
      mss_i2c_scl_o        => open,
      mss_i2c_sda_o        => open,
      mss_spi_clk_i        => '0',
      mss_spi_clk_oe_i     => '0',
      mss_spi_do_i         => '0',
      mss_spi_do_oe_i      => '0',
      mss_spi_ss_i         => '1',
      mss_spi_ss_oe_i      => '0',
      mss_spi_di_o         => open,
      mss_can_tx_i         => '1',
      mss_can_rx_o         => open,
      rea_probe_o          => open,
      rea_trigger_i        => '0',
      rea_tap_tck_i        => '0',
      rea_tap_tms_i        => '0',
      rea_tap_tdi_i        => '0',
      rea_tap_tdo_i        => '0'
    );
end architecture;
