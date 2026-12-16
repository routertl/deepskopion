-- rr unknown-llm (AI-generated)
--------------------------------------------------------------------------------
-- File       : classic_xb_slave_top.vhd
-- Project    : deepskopion, cross-board eye pair on the Zybo Classic (DS-P3.441)
-- Status     : slave image: eye_rx on the forwarded clock, IDELAY sweep on Y14, REA u_xb_rea
--
-- Lanes (the cable the Classics carry): master zybo-classic-2 drives data on Y14
-- (jc[6]) and its forwarded bit clock on U14 (jd[2], SRCC); the slave
-- zybo-classic-1 receives both on the same pins. W14 (jc[2]) on the slave is wired
-- to master ground (Rule 2) and is never driven. Pin locations come from the board
-- pinout (rr board pins-for-target); IO standards and drive in hw/xdc.
--
-- PS side: the LEAN classic_eye_bd and the shared system_regbank, as in
-- classic_eye_top; only the EYE_* slots are wired.
--
-- Standard   : VHDL-2019 (IEEE 1076-2019)
-- Licence    : CERN-OHL-W-2.0
--------------------------------------------------------------------------------

library ieee;
  use ieee.std_logic_1164.all;
  use ieee.numeric_std.all;

library tich;
library rr_rea;
  use tich.system_regbank_pkg.all;   -- t_memArrayReg, C_INDEX_EYE_*

library unisim;
  use unisim.vcomponents.all;

entity classic_xb_slave_top is
  generic (
    G_PRBS_ORDER : positive := 7;
    G_LOCK_OK    : positive := 32;
    G_CNT_W      : positive := 48
  );
  port (
    -- ── PS DDR (dedicated bank) ──────────────────────────────────────────
    DDR_addr          : inout std_logic_vector(14 downto 0);
    DDR_ba            : inout std_logic_vector(2 downto 0);
    DDR_cas_n         : inout std_logic;
    DDR_ck_n          : inout std_logic;
    DDR_ck_p          : inout std_logic;
    DDR_cke           : inout std_logic;
    DDR_cs_n          : inout std_logic;
    DDR_dm            : inout std_logic_vector(3 downto 0);
    DDR_dq            : inout std_logic_vector(31 downto 0);
    DDR_dqs_n         : inout std_logic_vector(3 downto 0);
    DDR_dqs_p         : inout std_logic_vector(3 downto 0);
    DDR_odt           : inout std_logic;
    DDR_ras_n         : inout std_logic;
    DDR_reset_n       : inout std_logic;
    DDR_we_n          : inout std_logic;

    -- ── PS dedicated FIXED_IO ────────────────────────────────────────────
    FIXED_IO_ddr_vrn  : inout std_logic;
    FIXED_IO_ddr_vrp  : inout std_logic;
    FIXED_IO_mio      : inout std_logic_vector(53 downto 0);
    FIXED_IO_ps_clk   : inout std_logic;
    FIXED_IO_ps_porb  : inout std_logic;
    FIXED_IO_ps_srstb : inout std_logic;

    led       : out std_logic_vector(3 downto 0);
    jc        : inout std_logic_vector(7 downto 0);   -- jc[6] = Y14 data lane
    jd        : inout std_logic_vector(7 downto 0);   -- jd[2] = U14 forwarded clock (SRCC)
    eth_rst_b : out std_logic
  );
end entity classic_xb_slave_top;

architecture rtl of classic_xb_slave_top is

  component classic_eye_bd is
    port (
      DDR_addr          : inout std_logic_vector(14 downto 0);
      DDR_ba            : inout std_logic_vector(2 downto 0);
      DDR_cas_n         : inout std_logic;
      DDR_ck_n          : inout std_logic;
      DDR_ck_p          : inout std_logic;
      DDR_cke           : inout std_logic;
      DDR_cs_n          : inout std_logic;
      DDR_dm            : inout std_logic_vector(3 downto 0);
      DDR_dq            : inout std_logic_vector(31 downto 0);
      DDR_dqs_n         : inout std_logic_vector(3 downto 0);
      DDR_dqs_p         : inout std_logic_vector(3 downto 0);
      DDR_odt           : inout std_logic;
      DDR_ras_n         : inout std_logic;
      DDR_reset_n       : inout std_logic;
      DDR_we_n          : inout std_logic;
      FIXED_IO_ddr_vrn  : inout std_logic;
      FIXED_IO_ddr_vrp  : inout std_logic;
      FIXED_IO_mio      : inout std_logic_vector(53 downto 0);
      FIXED_IO_ps_clk   : inout std_logic;
      FIXED_IO_ps_porb  : inout std_logic;
      FIXED_IO_ps_srstb : inout std_logic;
      M_AXI_GP0_araddr  : out   std_logic_vector(31 downto 0);
      M_AXI_GP0_arprot  : out   std_logic_vector(2 downto 0);
      M_AXI_GP0_arready : in    std_logic;
      M_AXI_GP0_arvalid : out   std_logic;
      M_AXI_GP0_awaddr  : out   std_logic_vector(31 downto 0);
      M_AXI_GP0_awprot  : out   std_logic_vector(2 downto 0);
      M_AXI_GP0_awready : in    std_logic;
      M_AXI_GP0_awvalid : out   std_logic;
      M_AXI_GP0_bready  : out   std_logic;
      M_AXI_GP0_bresp   : in    std_logic_vector(1 downto 0);
      M_AXI_GP0_bvalid  : in    std_logic;
      M_AXI_GP0_rdata   : in    std_logic_vector(31 downto 0);
      M_AXI_GP0_rready  : out   std_logic;
      M_AXI_GP0_rresp   : in    std_logic_vector(1 downto 0);
      M_AXI_GP0_rvalid  : in    std_logic;
      M_AXI_GP0_wdata   : out   std_logic_vector(31 downto 0);
      M_AXI_GP0_wready  : in    std_logic;
      M_AXI_GP0_wstrb   : out   std_logic_vector(3 downto 0);
      M_AXI_GP0_wvalid  : out   std_logic;
      -- EMIO GPIO (width 1): GPIO_O(0) is the Linux-driven RTL8211E reset
      -- (PS GPIO line 54 = EMIO bit 0). GPIO_I tied off, GPIO_T ignored.
      GPIO_O            : out   std_logic_vector(0 downto 0);
      GPIO_I            : in    std_logic_vector(0 downto 0);
      GPIO_T            : out   std_logic_vector(0 downto 0);
      fclk_clk0         : out   std_logic;
      fclk_aresetn      : out   std_logic_vector(0 to 0)
    );
  end component classic_eye_bd;

  signal clk_sys      : std_logic;                 -- 100 MHz fclk_clk0
  signal rst_sys      : std_logic;
  signal aresetn      : std_logic_vector(0 to 0);
  signal gp0_awaddr  : std_logic_vector(31 downto 0);
  signal gp0_awprot  : std_logic_vector(2 downto 0);
  signal gp0_awvalid : std_logic;
  signal gp0_awready : std_logic;
  signal gp0_wdata   : std_logic_vector(31 downto 0);
  signal gp0_wstrb   : std_logic_vector(3 downto 0);
  signal gp0_wvalid  : std_logic;
  signal gp0_wready  : std_logic;
  signal gp0_bresp   : std_logic_vector(1 downto 0);
  signal gp0_bvalid  : std_logic;
  signal gp0_bready  : std_logic;
  signal gp0_araddr  : std_logic_vector(31 downto 0);
  signal gp0_arprot  : std_logic_vector(2 downto 0);
  signal gp0_arvalid : std_logic;
  signal gp0_arready : std_logic;
  signal gp0_rdata   : std_logic_vector(31 downto 0);
  signal gp0_rresp   : std_logic_vector(1 downto 0);
  signal gp0_rvalid  : std_logic;
  signal gp0_rready  : std_logic;
  signal regs_out_local : t_memArrayReg;
  signal telemetry_in   : t_memArrayReg := (others => (data => (others => '0'), valid => '0'));
  signal eye_control_w  : std_logic_vector(31 downto 0);
  signal hb_div_r       : unsigned(26 downto 0) := (others => '0');
  signal gpio_o_w     : std_logic_vector(0 downto 0);
  signal gpio_i_w     : std_logic_vector(0 downto 0);
  signal gpio_t_w     : std_logic_vector(0 downto 0);
  signal eth_rst_int  : std_logic;

  signal refclk200      : std_logic;
  signal refclk200_unbuf: std_logic;
  signal ref_clkfb      : std_logic;
  signal ref_clkfb_buf  : std_logic;
  signal ref_locked     : std_logic;
  signal idelay_rdy     : std_logic;
  signal app_tap        : std_logic_vector(4 downto 0);   -- applied IDELAY tap (CNTVALUEOUT), rx_clk domain
  signal apptap_meta_r, apptap_sync_r : std_logic_vector(4 downto 0) := (others => '0');
  signal rx_clk         : std_logic;                    -- forwarded clock from U14, BUFG
  signal eye_bit_target : std_logic_vector(31 downto 0);
  signal eye_start      : std_logic;                    -- EYE_CONTROL[0]
  signal selftest_en    : std_logic;                    -- EYE_CONTROL[2]: slave-internal PRBS7 into eye_rx
  signal idelay_tap     : std_logic_vector(4 downto 0); -- EYE_CONTROL[8:4]
  signal rst_rx_meta_r, rst_rx_r : std_logic := '1';
  signal eye_start_meta_r, eye_start_sync_r, start_d_r : std_logic := '0';
  signal sel_meta_r, sel_sync_r : std_logic := '0';
  signal tap_meta_r, tap_sync_r : std_logic_vector(4 downto 0) := (others => '0');
  signal eye_ld_pulse   : std_logic;
  signal rx_bit_w       : std_logic;
  signal rx_delayed_w   : std_logic;
  signal int_tx_bit     : std_logic;
  signal rx_to_engine   : std_logic;
  signal eye_tx_sr      : std_logic_vector(G_PRBS_ORDER-1 downto 0);  -- slave-internal PRBS7 LFSR
  signal eye_rx_sr      : std_logic_vector(G_PRBS_ORDER-1 downto 0);  -- recovered RX LFSR
  signal eye_busy       : std_logic;
  signal eye_done       : std_logic;
  signal eye_locked     : std_logic;
  signal eye_err_count  : std_logic_vector(G_CNT_W-1 downto 0);
  signal eye_bit_count  : std_logic_vector(G_CNT_W-1 downto 0);
  signal rx_hb_r          : unsigned(23 downto 0) := (others => '0');   -- rx_clk heartbeat
  signal busy_meta_r, busy_sync_r : std_logic := '0';
  signal done_meta_r, done_sync_r : std_logic := '0';
  signal lock_meta_r, lock_sync_r : std_logic := '0';
  signal rxhb_meta_r, rxhb_sync_r : std_logic := '0';
  signal err_cnt_s1_r, err_cnt_s2_r : std_logic_vector(G_CNT_W-1 downto 0) := (others => '0');
  signal bit_cnt_s1_r, bit_cnt_s2_r : std_logic_vector(G_CNT_W-1 downto 0) := (others => '0');
  constant C_PBW : natural := 2*G_PRBS_ORDER + 3;
  signal pb_raw  : std_logic_vector(C_PBW-1 downto 0);
  signal pb_meta_r : std_logic_vector(C_PBW-1 downto 0) := (others => '0');
  signal pb_sync_r : std_logic_vector(C_PBW-1 downto 0) := (others => '0');
  signal rea_probe : std_logic_vector(31 downto 0);

  attribute ASYNC_REG : string;
  attribute ASYNC_REG of rst_rx_meta_r, rst_rx_r         : signal is "TRUE";
  attribute ASYNC_REG of eye_start_meta_r, eye_start_sync_r : signal is "TRUE";
  attribute ASYNC_REG of sel_meta_r, sel_sync_r          : signal is "TRUE";
  attribute ASYNC_REG of tap_meta_r, tap_sync_r          : signal is "TRUE";
  attribute ASYNC_REG of busy_meta_r, busy_sync_r        : signal is "TRUE";
  attribute ASYNC_REG of done_meta_r, done_sync_r        : signal is "TRUE";
  attribute ASYNC_REG of lock_meta_r, lock_sync_r        : signal is "TRUE";
  attribute ASYNC_REG of rxhb_meta_r, rxhb_sync_r        : signal is "TRUE";
  attribute ASYNC_REG of pb_meta_r, pb_sync_r            : signal is "TRUE";
  attribute ASYNC_REG of apptap_meta_r, apptap_sync_r    : signal is "TRUE";

begin

  eth_rst_int  <= '1' when gpio_t_w(0) = '1' else gpio_o_w(0);  -- boot-high, else PS-driven
  gpio_i_w(0)  <= eth_rst_int;
  rst_sys      <= not aresetn(0);
  eth_rst_b    <= eth_rst_int;
  eye_control_w <= regs_out_local(C_INDEX_EYE_CONTROL / 4).data;

  eye_bit_target <= regs_out_local(C_INDEX_EYE_BIT_TARGET / 4).data;
  eye_start      <= eye_control_w(0);
  selftest_en    <= eye_control_w(2);
  idelay_tap     <= eye_control_w(8 downto 4);

  -- 200 MHz IDELAYCTRL reference, as in classic_eye_top
  u_refclk_mmcm : MMCME2_ADV
    generic map (
      BANDWIDTH         => "OPTIMIZED",
      CLKIN1_PERIOD     => 10.0,        -- 100 MHz in
      CLKFBOUT_MULT_F   => 10.0,        -- VCO = 1000 MHz
      DIVCLK_DIVIDE     => 1,
      CLKOUT0_DIVIDE_F  => 5.0          -- 200 MHz out
    )
    port map (
      CLKIN1        => clk_sys,
      CLKIN2        => '0',
      CLKINSEL      => '1',
      CLKFBOUT      => ref_clkfb,
      CLKFBIN       => ref_clkfb_buf,
      CLKOUT0       => refclk200_unbuf,
      CLKOUT1       => open,
      CLKOUT2       => open,
      CLKOUT3       => open,
      CLKOUT4       => open,
      CLKOUT5       => open,
      CLKOUT6       => open,
      CLKOUT0B      => open,
      CLKOUT1B      => open,
      CLKOUT2B      => open,
      CLKOUT3B      => open,
      CLKFBOUTB     => open,
      LOCKED        => ref_locked,
      RST           => rst_sys,
      PWRDWN        => '0',
      DADDR         => (others => '0'),
      DCLK          => '0',
      DEN           => '0',
      DWE           => '0',
      DI            => (others => '0'),
      DO            => open,
      DRDY          => open,
      PSCLK         => '0',
      PSEN          => '0',
      PSINCDEC      => '0',
      PSDONE        => open,
      CLKINSTOPPED  => open,
      CLKFBSTOPPED  => open
    );

  u_refclk_fb_bufg  : BUFG port map (I => ref_clkfb,        O => ref_clkfb_buf);
  u_refclk_out_bufg : BUFG port map (I => refclk200_unbuf,  O => refclk200);

  u_rx_bufg : BUFG port map (I => jd(2), O => rx_clk);   -- U14 is an SRCC pin

  -- CDC clk_sys -> rx_clk: reset, START, SELFTEST and the tap (quasi-static levels)
  p_ctrl_cdc : process(rx_clk)
  begin
    if rising_edge(rx_clk) then
      rst_rx_meta_r    <= rst_sys;     rst_rx_r         <= rst_rx_meta_r;
      eye_start_meta_r <= eye_start;   eye_start_sync_r <= eye_start_meta_r;
      sel_meta_r       <= selftest_en; sel_sync_r       <= sel_meta_r;
      tap_meta_r       <= idelay_tap;  tap_sync_r       <= tap_meta_r;
      start_d_r      <= eye_start_sync_r;
    end if;
  end process;
  -- the tap loads on the first rx_clk edge that sees START high; eye_rx sees START one edge later
  eye_ld_pulse <= eye_start_sync_r and not start_d_r;

  u_int_tx : entity tich.eye_tx
    generic map (
      G_ORDER => G_PRBS_ORDER
    )
    port map (
      CLK       => rx_clk,
      RST       => rst_rx_r,
      EN        => '1',
      TX_O      => int_tx_bit,
      DBG_TX_SR => eye_tx_sr
    );

  u_idelay : entity tich.idelay_scan(xilinx)
    generic map (
      G_TAP_W  => 5,
      G_TAP_PS => 78
    )
    port map (
      CLK    => rx_clk,
      RST    => rst_rx_r,
      REFCLK => refclk200,
      TAP    => tap_sync_r,
      LD     => eye_ld_pulse,
      DIN    => rx_bit_w,
      DOUT   => rx_delayed_w,
      RDY    => idelay_rdy,
      TAP_OUT => app_tap
    );

  rx_bit_w     <= jc(6);                                          -- Y14 data lane
  rx_to_engine <= int_tx_bit when sel_sync_r = '1' else rx_delayed_w;

  u_rx : entity tich.eye_rx
    generic map (
      G_ORDER   => G_PRBS_ORDER,
      G_LOCK_OK => G_LOCK_OK,
      G_CNT_W   => G_CNT_W
    )
    port map (
      CLK        => rx_clk,
      RST        => rst_rx_r,
      START      => start_d_r,
      BIT_TARGET => eye_bit_target,   -- quasi-static: stable before START rises
      RX_I       => rx_to_engine,
      BUSY       => eye_busy,
      DONE       => eye_done,
      LOCKED     => eye_locked,
      ERR_COUNT  => eye_err_count,
      BIT_COUNT  => eye_bit_count,
      DBG_RX_SR  => eye_rx_sr
    );

  p_rx_hb : process(rx_clk)
  begin
    if rising_edge(rx_clk) then
      rx_hb_r <= rx_hb_r + 1;
    end if;
  end process;

  -- CDC rx_clk -> clk_sys: single status bits 2-FF; 48-bit counters quasi-static (read after DONE)
  p_status_cdc : process(clk_sys)
  begin
    if rising_edge(clk_sys) then
      busy_meta_r <= eye_busy;   busy_sync_r <= busy_meta_r;
      done_meta_r <= eye_done;   done_sync_r <= done_meta_r;
      lock_meta_r <= eye_locked; lock_sync_r <= lock_meta_r;
      rxhb_meta_r <= rx_hb_r(rx_hb_r'high); rxhb_sync_r <= rxhb_meta_r;
      -- the applied tap changes only on the LD pulse of a START and is read after DONE: quasi-static bus
      apptap_meta_r <= app_tap; apptap_sync_r <= apptap_meta_r;
      err_cnt_s1_r <= eye_err_count; err_cnt_s2_r <= err_cnt_s1_r;
      bit_cnt_s1_r <= eye_bit_count; bit_cnt_s2_r <= bit_cnt_s1_r;
    end if;
  end process;

  pb_raw <= rx_to_engine & rx_delayed_w & int_tx_bit & eye_rx_sr & eye_tx_sr;
  p_probe_cdc : process(clk_sys)
  begin
    if rising_edge(clk_sys) then
      pb_meta_r <= pb_raw;
      pb_sync_r <= pb_meta_r;
    end if;
  end process;

  rea_probe(2*G_PRBS_ORDER-1 downto 0) <= pb_sync_r(2*G_PRBS_ORDER-1 downto 0);
  rea_probe(14)           <= pb_sync_r(2*G_PRBS_ORDER);     -- slave-internal PRBS7 bit
  rea_probe(15)           <= pb_sync_r(2*G_PRBS_ORDER+1);   -- post-IDELAY Y14
  rea_probe(16)           <= pb_sync_r(2*G_PRBS_ORDER+2);   -- bit the checker sees
  rea_probe(17)           <= busy_sync_r;
  rea_probe(18)           <= done_sync_r;
  rea_probe(19)           <= lock_sync_r;
  rea_probe(20)           <= selftest_en;
  rea_probe(21)           <= eye_start;
  rea_probe(22)           <= idelay_rdy;
  rea_probe(23)           <= rxhb_sync_r;
  rea_probe(31 downto 24) <= (others => '0');

  u_xb_rea : entity rr_rea.rr_rea_xilinx7
    generic map (
      G_SAMPLE_W    => 32,
      G_DEPTH       => 4096,
      G_TIMESTAMP_W => 32,
      G_NUM_CHAN    => 1,
      G_CTRL_CHAIN  => 1
    )
    port map (
      sample_clk_i   => clk_sys,
      sample_rst_i   => rst_sys,
      probe_i        => rea_probe,
      ext_trigger_i  => '0',
      trigger_o      => open,
      tap_tck        => open,
      tap_tms        => open,
      tap_tdi        => open,
      tap_tdo        => open
    );

  jc(0) <= 'Z'; jc(1) <= 'Z'; jc(2) <= 'Z'; jc(3) <= 'Z'; jc(4) <= 'Z'; jc(5) <= 'Z'; jc(6) <= 'Z'; jc(7) <= 'Z';
  jd(0) <= 'Z'; jd(1) <= 'Z'; jd(2) <= 'Z'; jd(3) <= 'Z'; jd(4) <= 'Z'; jd(5) <= 'Z'; jd(6) <= 'Z'; jd(7) <= 'Z';

  -- EYE_STATUS: [0] busy [1] done [2] locked (as classic_eye) [3] rx_clk heartbeat [4] IDELAYCTRL ready
  -- [9:5] applied IDELAY tap (IDELAYE2 CNTVALUEOUT, 2-FF synchronised)
  telemetry_in(C_INDEX_EYE_STATUS / 4).data  <=
      (31 downto 10 => '0') & apptap_sync_r & idelay_rdy & rxhb_sync_r & lock_sync_r & done_sync_r & busy_sync_r;
  telemetry_in(C_INDEX_EYE_STATUS / 4).valid <= '1';
  telemetry_in(C_INDEX_EYE_ERR_COUNT_LO / 4).data  <= err_cnt_s2_r(31 downto 0);
  telemetry_in(C_INDEX_EYE_ERR_COUNT_LO / 4).valid <= '1';
  telemetry_in(C_INDEX_EYE_ERR_COUNT_HI / 4).data  <=
      std_logic_vector(resize(unsigned(err_cnt_s2_r(G_CNT_W-1 downto 32)), 32));
  telemetry_in(C_INDEX_EYE_ERR_COUNT_HI / 4).valid <= '1';
  telemetry_in(C_INDEX_EYE_BIT_COUNT_LO / 4).data  <= bit_cnt_s2_r(31 downto 0);
  telemetry_in(C_INDEX_EYE_BIT_COUNT_LO / 4).valid <= '1';
  telemetry_in(C_INDEX_EYE_BIT_COUNT_HI / 4).data  <=
      std_logic_vector(resize(unsigned(bit_cnt_s2_r(G_CNT_W-1 downto 32)), 32));
  telemetry_in(C_INDEX_EYE_BIT_COUNT_HI / 4).valid <= '1';

  u_regbank : entity tich.system_regbank_wrapper
    port map (
      CLK            => clk_sys,
      RST            => rst_sys,
      S_AXI_AWADDR   => gp0_awaddr(10 downto 0),
      S_AXI_AWPROT   => gp0_awprot,
      S_AXI_AWVALID  => gp0_awvalid,
      S_AXI_AWREADY  => gp0_awready,
      S_AXI_WDATA    => gp0_wdata,
      S_AXI_WSTRB    => gp0_wstrb,
      S_AXI_WVALID   => gp0_wvalid,
      S_AXI_WREADY   => gp0_wready,
      S_AXI_BRESP    => gp0_bresp,
      S_AXI_BVALID   => gp0_bvalid,
      S_AXI_BREADY   => gp0_bready,
      S_AXI_ARADDR   => gp0_araddr(10 downto 0),
      S_AXI_ARPROT   => gp0_arprot,
      S_AXI_ARVALID  => gp0_arvalid,
      S_AXI_ARREADY  => gp0_arready,
      S_AXI_RDATA    => gp0_rdata,
      S_AXI_RRESP    => gp0_rresp,
      S_AXI_RVALID   => gp0_rvalid,
      S_AXI_RREADY   => gp0_rready,
      DATALOGGER_CONFIG => open,
      TELEMETRY_IN   => telemetry_in,
      REGS_OUT       => regs_out_local
    );

  u_bd : component classic_eye_bd
    port map (
      DDR_addr          => DDR_addr,
      DDR_ba            => DDR_ba,
      DDR_cas_n         => DDR_cas_n,
      DDR_ck_n          => DDR_ck_n,
      DDR_ck_p          => DDR_ck_p,
      DDR_cke           => DDR_cke,
      DDR_cs_n          => DDR_cs_n,
      DDR_dm            => DDR_dm,
      DDR_dq            => DDR_dq,
      DDR_dqs_n         => DDR_dqs_n,
      DDR_dqs_p         => DDR_dqs_p,
      DDR_odt           => DDR_odt,
      DDR_ras_n         => DDR_ras_n,
      DDR_reset_n       => DDR_reset_n,
      DDR_we_n          => DDR_we_n,
      FIXED_IO_ddr_vrn  => FIXED_IO_ddr_vrn,
      FIXED_IO_ddr_vrp  => FIXED_IO_ddr_vrp,
      FIXED_IO_mio      => FIXED_IO_mio,
      FIXED_IO_ps_clk   => FIXED_IO_ps_clk,
      FIXED_IO_ps_porb  => FIXED_IO_ps_porb,
      FIXED_IO_ps_srstb => FIXED_IO_ps_srstb,
      M_AXI_GP0_araddr  => gp0_araddr,
      M_AXI_GP0_arprot  => gp0_arprot,
      M_AXI_GP0_arready => gp0_arready,
      M_AXI_GP0_arvalid => gp0_arvalid,
      M_AXI_GP0_awaddr  => gp0_awaddr,
      M_AXI_GP0_awprot  => gp0_awprot,
      M_AXI_GP0_awready => gp0_awready,
      M_AXI_GP0_awvalid => gp0_awvalid,
      M_AXI_GP0_bready  => gp0_bready,
      M_AXI_GP0_bresp   => gp0_bresp,
      M_AXI_GP0_bvalid  => gp0_bvalid,
      M_AXI_GP0_rdata   => gp0_rdata,
      M_AXI_GP0_rready  => gp0_rready,
      M_AXI_GP0_rresp   => gp0_rresp,
      M_AXI_GP0_rvalid  => gp0_rvalid,
      M_AXI_GP0_wdata   => gp0_wdata,
      M_AXI_GP0_wready  => gp0_wready,
      M_AXI_GP0_wstrb   => gp0_wstrb,
      M_AXI_GP0_wvalid  => gp0_wvalid,
      GPIO_O            => gpio_o_w,
      GPIO_I            => gpio_i_w,
      GPIO_T            => gpio_t_w,
      fclk_clk0         => clk_sys,
      fclk_aresetn      => aresetn
    );

  p_hb : process(clk_sys)
  begin
    if rising_edge(clk_sys) then
      if rst_sys = '1' then
        hb_div_r <= (others => '0');
      else
        hb_div_r <= hb_div_r + 1;
      end if;
    end if;
  end process;

  led(0) <= hb_div_r(hb_div_r'high);
  led(1) <= ref_locked;
  led(2) <= idelay_rdy;
  led(3) <= rxhb_sync_r;

end architecture rtl;
