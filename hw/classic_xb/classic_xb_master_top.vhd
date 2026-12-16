-- rr unknown-llm (AI-generated)
--------------------------------------------------------------------------------
-- File       : classic_xb_master_top.vhd
-- Project    : deepskopion, cross-board eye pair on the Zybo Classic (DS-P3.441)
-- Status     : master image: eye_tx PRBS7 (or a held constant) on Y14, forwarded clock on U14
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

entity classic_xb_master_top is
  generic (
    G_PRBS_ORDER : positive := 7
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
end entity classic_xb_master_top;

architecture rtl of classic_xb_master_top is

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

  signal eye_clk          : std_logic;
  signal eye_mmcm_locked  : std_logic;
  signal eye_mmcm_busy    : std_logic;
  signal eye_freq_sel     : std_logic_vector(3 downto 0);   -- EYE_CONTROL[15:12]
  signal freq_sel_prev_r    : std_logic_vector(3 downto 0) := (others => '0');
  signal eye_reconfig     : std_logic;
  -- EYE_CONTROL[11:10] = TX_MODE: 0x/01 PRBS7, 10 constant 0, 11 constant 1 (PREREG-XB image contract)
  signal tx_mode          : std_logic_vector(1 downto 0);
  -- EYE_CONTROL[3] = forwarded-clock polarity: 0 rises with the data launch, 1 inverted (mid-bit)
  signal fwd_inv          : std_logic;
  signal tx_mode_meta_r, tx_mode_sync_r : std_logic_vector(1 downto 0) := (others => '0');
  signal fwd_inv_meta_r, fwd_inv_sync_r : std_logic := '0';
  signal mmlk_meta_r, mmlk_sync_r       : std_logic := '0';
  signal tx_en            : std_logic;
  signal tx_prbs_bit      : std_logic;
  signal tx_out_r         : std_logic := '0';
  signal eye_tx_sr        : std_logic_vector(G_PRBS_ORDER-1 downto 0);
  signal fwd_d1, fwd_d2   : std_logic;
  signal fwd_clk_o        : std_logic;

  attribute ASYNC_REG : string;
  attribute ASYNC_REG of tx_mode_meta_r, tx_mode_sync_r : signal is "TRUE";
  attribute ASYNC_REG of fwd_inv_meta_r, fwd_inv_sync_r : signal is "TRUE";
  attribute ASYNC_REG of mmlk_meta_r, mmlk_sync_r       : signal is "TRUE";
  attribute IOB : string;
  attribute IOB of tx_out_r : signal is "TRUE";             -- data FF in the IOB, beside the clock ODDR

begin

  eth_rst_int  <= '1' when gpio_t_w(0) = '1' else gpio_o_w(0);  -- boot-high, else PS-driven
  gpio_i_w(0)  <= eth_rst_int;
  rst_sys      <= not aresetn(0);
  eth_rst_b    <= eth_rst_int;
  eye_control_w <= regs_out_local(C_INDEX_EYE_CONTROL / 4).data;

  tx_mode      <= eye_control_w(11 downto 10);
  fwd_inv      <= eye_control_w(3);
  eye_freq_sel <= eye_control_w(15 downto 12);

  u_eye_mmcm : entity tich.clk_mmcm_xilinx
    generic map (
      G_LOCK_CYCLES     => 8,
      G_CLKIN_PERIOD_NS => 10.0,        -- clk_sys = 100 MHz
      G_CLKFBOUT_MULT   => 10.0,
      G_CLKOUT0_DIVIDE  => 10.0         -- base profile = 100 MHz bit clock
    )
    port map (
      CLK_IN         => clk_sys,
      DCLK           => clk_sys,
      RST            => rst_sys,
      FREQ_SEL       => eye_freq_sel,
      RECONFIG       => eye_reconfig,
      CLK_OUT        => eye_clk,
      SAMPLE_CLK_OUT => open,
      LOCKED         => eye_mmcm_locked,
      BUSY           => eye_mmcm_busy,
      PS_EN          => '0',
      PS_INCDEC      => '0',
      PS_DONE        => open
    );

  p_freq : process(clk_sys)
  begin
    if rising_edge(clk_sys) then
      if rst_sys = '1' then
        freq_sel_prev_r <= (others => '0');
      else
        freq_sel_prev_r <= eye_freq_sel;
      end if;
    end if;
  end process;
  eye_reconfig <= '1' when eye_freq_sel /= freq_sel_prev_r else '0';

  -- CDC clk_sys -> eye_clk: quasi-static control levels, 2-FF each bit
  p_ctrl_cdc : process(eye_clk)
  begin
    if rising_edge(eye_clk) then
      tx_mode_meta_r <= tx_mode;  tx_mode_sync_r <= tx_mode_meta_r;
      fwd_inv_meta_r <= fwd_inv;  fwd_inv_sync_r <= fwd_inv_meta_r;
    end if;
  end process;

  tx_en <= not tx_mode_sync_r(1);

  u_tx : entity tich.eye_tx
    generic map (
      G_ORDER => G_PRBS_ORDER
    )
    port map (
      CLK       => eye_clk,
      RST       => rst_sys,
      EN        => tx_en,
      TX_O      => tx_prbs_bit,
      DBG_TX_SR => eye_tx_sr
    );

  p_tx_out : process(eye_clk)
  begin
    if rising_edge(eye_clk) then
      case tx_mode_sync_r is
        when "10"   => tx_out_r <= '0';
        when "11"   => tx_out_r <= '1';
        when others => tx_out_r <= tx_prbs_bit;
      end case;
    end if;
  end process;

  -- Forwarded bit clock: ODDR of eye_clk, polarity from EYE_CONTROL[3]
  fwd_d1 <= not fwd_inv_sync_r;
  fwd_d2 <= fwd_inv_sync_r;
  u_fwd_oddr : ODDR
    generic map (
      DDR_CLK_EDGE => "OPPOSITE_EDGE",
      INIT         => '0',
      SRTYPE       => "SYNC"
    )
    port map (
      Q  => fwd_clk_o,
      C  => eye_clk,
      CE => '1',
      D1 => fwd_d1,
      D2 => fwd_d2,
      R  => '0',
      S  => '0'
    );

  jc(6) <= tx_out_r;          -- Y14 data lane
  jd(2) <= fwd_clk_o;         -- U14 forwarded clock
  jc(0) <= 'Z'; jc(1) <= 'Z'; jc(2) <= 'Z'; jc(3) <= 'Z'; jc(4) <= 'Z'; jc(5) <= 'Z'; jc(7) <= 'Z';
  jd(0) <= 'Z'; jd(1) <= 'Z'; jd(3) <= 'Z'; jd(4) <= 'Z'; jd(5) <= 'Z'; jd(6) <= 'Z'; jd(7) <= 'Z';

  p_status_cdc : process(clk_sys)
  begin
    if rising_edge(clk_sys) then
      mmlk_meta_r <= eye_mmcm_locked; mmlk_sync_r <= mmlk_meta_r;
    end if;
  end process;

  -- EYE_STATUS on the master: [0] MMCM locked, [2:1] TX_MODE as written, [3] clock polarity as written
  telemetry_in(C_INDEX_EYE_STATUS / 4).data  <= (31 downto 4 => '0') & fwd_inv & tx_mode & mmlk_sync_r;
  telemetry_in(C_INDEX_EYE_STATUS / 4).valid <= '1';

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
  led(1) <= eye_mmcm_locked;
  led(2) <= tx_mode(0);
  led(3) <= tx_mode(1);

end architecture rtl;
