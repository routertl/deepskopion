-- rr unknown-llm (AI-generated)
-------------------------------------------------------------------------------
-- File       : axil_demux3.vhd
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-- Description: DE-H0 lwh2f decoder: CPU offsets 0x00000, 0x10000 and 0x20000 select regbank, CTU-A and CTU-B;
--              selector 3 returns DECERR.
-- DE-H0 lwh2f decoder. CPU offsets 0x00000, 0x10000 and 0x20000 select
-- regbank, CTU-A and CTU-B respectively. Selector 3 returns DECERR.
--
-- DS-T1.15 AXI completion watchdog (G_WD_CYCLES): this demux sits directly
-- below the lwh2f HPS->fabric AXI-Lite master, so a selected slave that never
-- returns its response wedges the demux in RD_RESP/WR_RESP, s_r/bvalid never
-- rise, and the whole HPS master (hence the single-threaded U-Boot CPU / the
-- Linux ctucanfd probe) hangs until a cold power cycle. That is the on-silicon
-- read-after-MODE.RST CTU-aperture wedge measured bare-metal + Linux on the DE25
-- (2026-09-06): a `md.l 0x20010000` read after the driver's MODE.RST soft-reset
-- write never returns its AXI RRESP. It is INVISIBLE to RTL sim because the CTU
-- apb_ifc ties pready<='1' (apb_ifc.vhd:156), so the shim always completes and
-- m_rvalid is never held low in any prior model. When G_WD_CYCLES /= 0, the
-- watchdog bounds the wait: if the selected slave's rvalid/bvalid does not
-- arrive within G_WD_CYCLES clk cycles, the demux force-completes the AXI
-- transaction back to the master with an OKAY response (reads return all-ones,
-- a non-CTU-signature value; no DECERR/SLVERR, so the kernel takes no external
-- abort) and drops m_rready/m_bready so a late slave response is discarded. This
-- releases the HPS master; ctucan_reset's poll then reads 0xFFFFFFFF != 0xCAFD,
-- retries, returns -ETIMEDOUT, and boot reaches the daemon instead of hanging.
-- G_WD_CYCLES = 0 (the default) disables the watchdog entirely, so the DS-T1.7
-- tb_axil_demux3 regression and every other instance are byte-identical to the
-- pre-watchdog demux. SCOPE: the watchdog interrupts a stall anywhere in the
-- fabric response subtree (demux mux fabric, shim, CTU); a wedge INSIDE the
-- lwh2f hard bridge or the HPS CCU is above this demux and cannot be reached
-- from fabric RTL.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity axil_demux3 is
  generic (
    -- DS-T1.15: AXI response watchdog bound in clk cycles. 0 = disabled (default;
    -- keeps the DS-T1.7 regression and all other instances byte-identical). A
    -- normal CTU aperture access completes in a handful of cycles, so any non-zero
    -- bound far above that (de25_top uses 4096) never trips in normal operation.
    G_WD_CYCLES : natural := 0
  );
  port (
    CLK_I       : in std_logic;
    RST_I       : in std_logic;
    S_AWADDR_I  : in std_logic_vector(17 downto 0);
    S_AWPROT_I  : in std_logic_vector(2 downto 0);
    S_AWVALID_I : in std_logic;
    S_AWREADY_O : out std_logic;
    S_WDATA_I   : in std_logic_vector(31 downto 0);
    S_WSTRB_I   : in std_logic_vector(3 downto 0);
    S_WVALID_I  : in std_logic;
    S_WREADY_O  : out std_logic;
    S_BRESP_O   : out std_logic_vector(1 downto 0);
    S_BVALID_O  : out std_logic;
    S_BREADY_I  : in std_logic;
    S_ARADDR_I  : in std_logic_vector(17 downto 0);
    S_ARPROT_I  : in std_logic_vector(2 downto 0);
    S_ARVALID_I : in std_logic;
    S_ARREADY_O : out std_logic;
    S_RDATA_O   : out std_logic_vector(31 downto 0);
    S_RRESP_O   : out std_logic_vector(1 downto 0);
    S_RVALID_O  : out std_logic;
    S_RREADY_I  : in std_logic;
    M_AWADDR_O  : out std_logic_vector(47 downto 0);
    M_AWPROT_O  : out std_logic_vector(8 downto 0);
    M_AWVALID_O : out std_logic_vector(2 downto 0);
    M_AWREADY_I : in std_logic_vector(2 downto 0);
    M_WDATA_O   : out std_logic_vector(95 downto 0);
    M_WSTRB_O   : out std_logic_vector(11 downto 0);
    M_WVALID_O  : out std_logic_vector(2 downto 0);
    M_WREADY_I  : in std_logic_vector(2 downto 0);
    M_BRESP_I   : in std_logic_vector(5 downto 0);
    M_BVALID_I  : in std_logic_vector(2 downto 0);
    M_BREADY_O  : out std_logic_vector(2 downto 0);
    M_ARADDR_O  : out std_logic_vector(47 downto 0);
    M_ARPROT_O  : out std_logic_vector(8 downto 0);
    M_ARVALID_O : out std_logic_vector(2 downto 0);
    M_ARREADY_I : in std_logic_vector(2 downto 0);
    M_RDATA_I   : in std_logic_vector(95 downto 0);
    M_RRESP_I   : in std_logic_vector(5 downto 0);
    M_RVALID_I  : in std_logic_vector(2 downto 0);
    M_RREADY_O  : out std_logic_vector(2 downto 0)
  );
end entity axil_demux3;

architecture rtl of axil_demux3 is
  -- DS-T1.15: WR_FORCE / RD_FORCE are the watchdog force-complete states.
  type t_wr_state is (WR_COLLECT, WR_SEND, WR_RESP, WR_FORCE, WR_DECERR);
  type t_rd_state is (RD_IDLE, RD_SEND, RD_RESP, RD_FORCE, RD_DECERR);
  signal wrState_r : t_wr_state := WR_COLLECT;
  signal rdState_r : t_rd_state := RD_IDLE;
  signal awHold_r, wHold_r, awSent_r, wSent_r : std_logic := '0';
  signal awaddr_r, araddr_r : std_logic_vector(17 downto 0) := (others => '0');
  signal awprot_r, arprot_r : std_logic_vector(2 downto 0) := (others => '0');
  signal wdata_r : std_logic_vector(31 downto 0) := (others => '0');
  signal wstrb_r : std_logic_vector(3 downto 0) := (others => '0');
  signal wrSel_r, rdSel_r : integer range 0 to 3 := 0;
  -- DS-T1.15 watchdog cycle counters (only advance while waiting for a response).
  signal wrWd_r, rdWd_r : natural range 0 to G_WD_CYCLES := 0;
begin
  gen_bus : for n in 0 to 2 generate
    M_AWADDR_O(16*n+15 downto 16*n) <= awaddr_r(15 downto 0);
    M_AWPROT_O(3*n+2 downto 3*n) <= awprot_r;
    M_WDATA_O(32*n+31 downto 32*n) <= wdata_r;
    M_WSTRB_O(4*n+3 downto 4*n) <= wstrb_r;
    M_ARADDR_O(16*n+15 downto 16*n) <= araddr_r(15 downto 0);
    M_ARPROT_O(3*n+2 downto 3*n) <= arprot_r;
  end generate;

  S_AWREADY_O <= '1' when wrState_r = WR_COLLECT and awHold_r = '0' else '0';
  S_WREADY_O <= '1' when wrState_r = WR_COLLECT and wHold_r = '0' else '0';
  -- DS-T1.15: WR_FORCE force-completes with OKAY; the ungated-BVALID property the
  -- DS-T1.7 gate proves is untouched (WR_RESP still tracks M_BVALID_I(sel)).
  S_BVALID_O <= '1' when wrState_r = WR_DECERR or wrState_r = WR_FORCE else
                M_BVALID_I(wrSel_r) when wrState_r = WR_RESP and wrSel_r < 3 else '0';
  S_BRESP_O <= "11" when wrState_r = WR_DECERR else
               "00" when wrState_r = WR_FORCE else
               M_BRESP_I(2*wrSel_r+1 downto 2*wrSel_r) when wrSel_r < 3 else "11";
  S_ARREADY_O <= '1' when rdState_r = RD_IDLE else '0';
  S_RVALID_O <= '1' when rdState_r = RD_DECERR or rdState_r = RD_FORCE else
                M_RVALID_I(rdSel_r) when rdState_r = RD_RESP and rdSel_r < 3 else '0';
  S_RDATA_O <= (others => '1') when rdState_r = RD_FORCE else
               M_RDATA_I(32*rdSel_r+31 downto 32*rdSel_r) when rdSel_r < 3 else (others => '0');
  S_RRESP_O <= "11" when rdState_r = RD_DECERR else
               "00" when rdState_r = RD_FORCE else
               M_RRESP_I(2*rdSel_r+1 downto 2*rdSel_r) when rdSel_r < 3 else "11";

  pr_master_valid : process(all)
  begin
    M_AWVALID_O <= (others => '0'); M_WVALID_O <= (others => '0');
    M_BREADY_O <= (others => '0'); M_ARVALID_O <= (others => '0');
    M_RREADY_O <= (others => '0');
    if wrSel_r < 3 then
      if wrState_r = WR_SEND then
        if awSent_r = '0' then M_AWVALID_O(wrSel_r) <= '1'; end if;
        if wSent_r = '0' then M_WVALID_O(wrSel_r) <= '1'; end if;
      elsif wrState_r = WR_RESP then M_BREADY_O(wrSel_r) <= S_BREADY_I;
      end if;
    end if;
    if rdSel_r < 3 then
      if rdState_r = RD_SEND then M_ARVALID_O(rdSel_r) <= '1';
      elsif rdState_r = RD_RESP then M_RREADY_O(rdSel_r) <= S_RREADY_I;
      end if;
    end if;
  end process pr_master_valid;

  pr_demux : process(CLK_I)
  begin
    if rising_edge(CLK_I) then
      if RST_I = '1' then
        wrState_r <= WR_COLLECT; rdState_r <= RD_IDLE;
        awHold_r <= '0'; wHold_r <= '0'; awSent_r <= '0'; wSent_r <= '0';
        wrWd_r <= 0; rdWd_r <= 0;
      else
        case wrState_r is
          when WR_COLLECT =>
            if S_AWVALID_I = '1' and awHold_r = '0' then
              awaddr_r <= S_AWADDR_I; awprot_r <= S_AWPROT_I; awHold_r <= '1';
            end if;
            if S_WVALID_I = '1' and wHold_r = '0' then
              wdata_r <= S_WDATA_I; wstrb_r <= S_WSTRB_I; wHold_r <= '1';
            end if;
            if awHold_r = '1' and wHold_r = '1' then
              wrSel_r <= to_integer(unsigned(awaddr_r(17 downto 16)));
              awHold_r <= '0'; wHold_r <= '0'; awSent_r <= '0'; wSent_r <= '0';
              if awaddr_r(17 downto 16) = "11" then wrState_r <= WR_DECERR;
              else wrState_r <= WR_SEND; end if;
            end if;
          when WR_SEND =>
            if awSent_r = '0' and M_AWREADY_I(wrSel_r) = '1' then awSent_r <= '1'; end if;
            if wSent_r = '0' and M_WREADY_I(wrSel_r) = '1' then wSent_r <= '1'; end if;
            if (awSent_r = '1' or M_AWREADY_I(wrSel_r) = '1') and
               (wSent_r = '1' or M_WREADY_I(wrSel_r) = '1') then
              wrState_r <= WR_RESP; wrWd_r <= 0;
            end if;
          when WR_RESP =>
            if M_BVALID_I(wrSel_r) = '1' and S_BREADY_I = '1' then wrState_r <= WR_COLLECT;
            elsif G_WD_CYCLES /= 0 and wrWd_r = G_WD_CYCLES then wrState_r <= WR_FORCE;
            elsif wrWd_r < G_WD_CYCLES then wrWd_r <= wrWd_r + 1;
            end if;
          when WR_FORCE => if S_BREADY_I = '1' then wrState_r <= WR_COLLECT; end if;
          when WR_DECERR => if S_BREADY_I = '1' then wrState_r <= WR_COLLECT; end if;
        end case;
        case rdState_r is
          when RD_IDLE =>
            if S_ARVALID_I = '1' then
              araddr_r <= S_ARADDR_I; arprot_r <= S_ARPROT_I;
              rdSel_r <= to_integer(unsigned(S_ARADDR_I(17 downto 16)));
              if S_ARADDR_I(17 downto 16) = "11" then rdState_r <= RD_DECERR;
              else rdState_r <= RD_SEND; end if;
            end if;
          when RD_SEND =>
            if M_ARREADY_I(rdSel_r) = '1' then rdState_r <= RD_RESP; rdWd_r <= 0; end if;
          when RD_RESP =>
            if M_RVALID_I(rdSel_r) = '1' and S_RREADY_I = '1' then rdState_r <= RD_IDLE;
            elsif G_WD_CYCLES /= 0 and rdWd_r = G_WD_CYCLES then rdState_r <= RD_FORCE;
            elsif rdWd_r < G_WD_CYCLES then rdWd_r <= rdWd_r + 1;
            end if;
          when RD_FORCE => if S_RREADY_I = '1' then rdState_r <= RD_IDLE; end if;
          when RD_DECERR => if S_RREADY_I = '1' then rdState_r <= RD_IDLE; end if;
        end case;
      end if;
    end if;
  end process pr_demux;
end architecture rtl;
