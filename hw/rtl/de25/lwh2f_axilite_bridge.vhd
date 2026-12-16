-- rr unknown-llm (AI-generated)
-------------------------------------------------------------------------------
-- File       : lwh2f_axilite_bridge.vhd
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-- Description: AXI4 full (lwh2f master) to AXI4-Lite (CSR) bridge: passes AW/W/B/AR/R through, echoes the request id
--              on bid/rid, ties rlast to 1.
-- =============================================================================
-- Title      : lwh2f_axilite_bridge — AXI4-full (lwh2f master) → AXI4-Lite (CSR)
-- Project    : rr-ddr-stream / de25_agilex5_ddr_validator
-- -----------------------------------------------------------------------------
-- Description:
--   Reusable extraction of the hand-written lwhps2fpga → ddr_validator_csr glue
--   that lives inline in top_de25_ddr_validator.vhd. The Agilex5 HPS lwh2f port
--   is a FULL AXI4 master (carries awid/arid, awlen/awsize/awburst, wlast, rlast);
--   the CSR is a single-beat AXI4-Lite slave (no IDs). This bridge:
--     • passes AW/W/B/AR/R straight through (address truncated to the CSR window),
--     • ECHOES the request id on bid/rid (latched on the address handshake),
--     • ties rlast = '1' (single-beat CSR).
--   Behaviourally identical to the inline glue (p_id_echo + lw_rlast_tie) — this
--   entity exists so the glue can be ATTACKED in sim by a full-AXI4 master BFM,
--   which the standalone ddr_validator_csr test (AXI-Lite BFM straight on the CSR)
--   never does. (DDR-T2.4 / RTL-P3.739 — on-silicon lwh2f CSR external abort.)
--
--   NOTE: burst inputs (awlen/awsize/awburst/awcache/wlast/arlen/…) are accepted
--   but IGNORED, exactly as the inline glue leaves them `open`. A real CSR access
--   from the HPS is always single-beat (awlen=0), so this is faithful; the test
--   drives single-beat only.
-- =============================================================================
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity lwh2f_axilite_bridge is
  generic (
    G_ID_WIDTH   : positive := 4;    -- lwh2f awid/arid width
    G_ADDR_WIDTH : positive := 29;   -- lwh2f address width
    G_LITE_ADDR  : positive := 12    -- CSR window (low bits decoded)
  );
  port (
    CLK_I     : in std_logic;
    RST_I     : in std_logic;
    S_AWID    : in std_logic_vector(G_ID_WIDTH-1 downto 0);
    S_AWADDR  : in std_logic_vector(G_ADDR_WIDTH-1 downto 0);
    S_AWPROT  : in std_logic_vector(2 downto 0);
    S_AWVALID : in std_logic;
    S_WDATA   : in std_logic_vector(31 downto 0);
    S_WSTRB   : in std_logic_vector(3 downto 0);
    S_WVALID  : in std_logic;
    S_BREADY  : in std_logic;
    S_ARID    : in std_logic_vector(G_ID_WIDTH-1 downto 0);
    S_ARADDR  : in std_logic_vector(G_ADDR_WIDTH-1 downto 0);
    S_ARPROT  : in std_logic_vector(2 downto 0);
    S_ARVALID : in std_logic;
    S_RREADY  : in std_logic;
    M_AWREADY : in std_logic;
    M_WREADY  : in std_logic;
    M_BRESP   : in std_logic_vector(1 downto 0);
    M_BVALID  : in std_logic;
    M_ARREADY : in std_logic;
    M_RDATA   : in std_logic_vector(31 downto 0);
    M_RRESP   : in std_logic_vector(1 downto 0);
    M_RVALID  : in std_logic;
    S_AWREADY : out std_logic;
    S_WREADY  : out std_logic;
    S_BID     : out std_logic_vector(G_ID_WIDTH-1 downto 0);
    S_BRESP   : out std_logic_vector(1 downto 0);
    S_BVALID  : out std_logic;
    S_ARREADY : out std_logic;
    S_RID     : out std_logic_vector(G_ID_WIDTH-1 downto 0);
    S_RDATA   : out std_logic_vector(31 downto 0);
    S_RRESP   : out std_logic_vector(1 downto 0);
    S_RLAST   : out std_logic;
    S_RVALID  : out std_logic;
    M_AWADDR  : out std_logic_vector(G_LITE_ADDR-1 downto 0);
    M_AWPROT  : out std_logic_vector(2 downto 0);
    M_AWVALID : out std_logic;
    M_WDATA   : out std_logic_vector(31 downto 0);
    M_WSTRB   : out std_logic_vector(3 downto 0);
    M_WVALID  : out std_logic;
    M_BREADY  : out std_logic;
    M_ARADDR  : out std_logic_vector(G_LITE_ADDR-1 downto 0);
    M_ARPROT  : out std_logic_vector(2 downto 0);
    M_ARVALID : out std_logic;
    M_RREADY  : out std_logic
  );
end entity lwh2f_axilite_bridge;

architecture rtl of lwh2f_axilite_bridge is
  signal bid_r : std_logic_vector(G_ID_WIDTH-1 downto 0) := (others => '0');
  signal rid_r : std_logic_vector(G_ID_WIDTH-1 downto 0) := (others => '0');
begin
  -- ── AW / W passthrough (address truncated to the CSR window) ────────────
  M_AWADDR  <= S_AWADDR(G_LITE_ADDR-1 downto 0);
  M_AWPROT  <= S_AWPROT;
  M_AWVALID <= S_AWVALID;
  S_AWREADY <= M_AWREADY;

  M_WDATA   <= S_WDATA;
  M_WSTRB   <= S_WSTRB;
  M_WVALID  <= S_WVALID;
  S_WREADY  <= M_WREADY;

  -- ── B (echo bid) ────────────────────────────────────────────────────────
  S_BRESP   <= M_BRESP;
  S_BVALID  <= M_BVALID;
  M_BREADY  <= S_BREADY;
  S_BID     <= bid_r;

  -- ── AR passthrough ──────────────────────────────────────────────────────
  M_ARADDR  <= S_ARADDR(G_LITE_ADDR-1 downto 0);
  M_ARPROT  <= S_ARPROT;
  M_ARVALID <= S_ARVALID;
  S_ARREADY <= M_ARREADY;

  -- ── R (echo rid, single-beat rlast) ─────────────────────────────────────
  S_RDATA   <= M_RDATA;
  S_RRESP   <= M_RRESP;
  S_RVALID  <= M_RVALID;
  M_RREADY  <= S_RREADY;
  S_RID     <= rid_r;
  S_RLAST   <= '1';

  -- ── ID echo: latch awid/arid on their address handshake ─────────────────
  pr_id_echo : process (CLK_I)
  begin
    if rising_edge(CLK_I) then
      if RST_I = '1' then
        bid_r <= (others => '0');
        rid_r <= (others => '0');
      else
        if S_AWVALID = '1' and M_AWREADY = '1' then
          bid_r <= S_AWID;
        end if;
        if S_ARVALID = '1' and M_ARREADY = '1' then
          rid_r <= S_ARID;
        end if;
      end if;
    end if;
  end process pr_id_echo;
end architecture rtl;
