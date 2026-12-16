-- rr unknown-llm (AI-generated)
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-- Two-board testbench wrapper for the cross-board eye pair (DS-P3.440). Two INDEPENDENT halves, as on the bench:
--   master: eye_tx on CLK_TX drives TX_O (the data lane leaves the master here);
--   slave : RX_PIN (the data lane as it arrives at the slave) -> idelay_scan -> eye_rx, all on CLK_RX (the forwarded
--           clock as it arrives at the slave).
-- Nothing connects TX_O to RX_PIN inside this file: the cable (lane delays, the invalid window around each data edge,
-- a stuck lane) is modelled by the cocotb test, so the slave can only see what the cable delivers.
library ieee;
  use ieee.std_logic_1164.all;
library tich;

entity tb_eye_xb is
  generic (
    G_ORDER   : positive := 7;
    G_LOCK_OK : positive := 32;
    G_CNT_W   : positive := 48;
    G_TAP_W   : positive := 5
  );
  port (
    -- master side
    CLK_TX     : in  std_logic;
    RST_TX     : in  std_logic;
    TX_EN      : in  std_logic;
    TX_O       : out std_logic;
    -- slave side
    CLK_RX     : in  std_logic;
    RST_RX     : in  std_logic;
    REFCLK     : in  std_logic;           -- 200 MHz IDELAYCTRL reference
    RX_PIN     : in  std_logic;
    TAP        : in  std_logic_vector(G_TAP_W-1 downto 0);
    LD         : in  std_logic;
    RDY        : out std_logic;
    START      : in  std_logic;
    BIT_TARGET : in  std_logic_vector(31 downto 0);
    BUSY       : out std_logic;
    DONE       : out std_logic;
    LOCKED     : out std_logic;
    ERR_COUNT  : out std_logic_vector(G_CNT_W-1 downto 0);
    BIT_COUNT  : out std_logic_vector(G_CNT_W-1 downto 0)
  );
end entity tb_eye_xb;

architecture sim of tb_eye_xb is
  signal rx_delayed : std_logic;
begin
  u_master : entity tich.eye_tx
    generic map ( G_ORDER => G_ORDER )
    port map ( CLK => CLK_TX, RST => RST_TX, EN => TX_EN, TX_O => TX_O, DBG_TX_SR => open );

  u_idelay : entity tich.idelay_scan
    generic map ( G_TAP_W => G_TAP_W )
    port map ( CLK => CLK_RX, RST => RST_RX, REFCLK => REFCLK, TAP => TAP, LD => LD, DIN => RX_PIN,
               DOUT => rx_delayed, RDY => RDY );

  u_slave : entity tich.eye_rx
    generic map ( G_ORDER => G_ORDER, G_LOCK_OK => G_LOCK_OK, G_CNT_W => G_CNT_W )
    port map ( CLK => CLK_RX, RST => RST_RX, START => START, BIT_TARGET => BIT_TARGET, RX_I => rx_delayed,
               BUSY => BUSY, DONE => DONE, LOCKED => LOCKED, ERR_COUNT => ERR_COUNT, BIT_COUNT => BIT_COUNT,
               DBG_RX_SR => open );
end architecture sim;
