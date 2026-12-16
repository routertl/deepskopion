-- rr unknown-llm (AI-generated)
-------------------------------------------------------------------------------
-- File       : de25_reset_ctrl.vhd
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-- Description: DE25 fabric reset: synchronises the SDM init-done and IOPLL-lock sources into CLK_I and holds RST_O
--              high until both are ready.
-- DE25 fabric reset (DS-P1.80).
--
-- Two asynchronous sources hold the fabric in reset:
--   NINIT_DONE_I  SDM Reset Release IP output, HIGH while the SDM configures.
--   PLL_LOCKED_I  fabric IOPLL lock, LOW until outclk0 is stable.
-- Each is synchronised into CLK_I by its own chain, and the two chain outputs
-- are combined and registered after the chains. No logic sits in front of a
-- first synchronizer stage, so each chain has one source domain (Quartus
-- Design Assistant CDC-50012).
--
-- RST_O is HIGH from configuration until both sources report ready, then
-- falls G_STAGES + 1 CLK_I edges after the later of the two. It rises again
-- G_STAGES + 1 edges after either source reports not ready.
--
-- CLK_I is the IOPLL product. Before lock it does not toggle, so every
-- register holds its power-up value: both chains hold "not ready" and RST_O
-- holds '1'.

library ieee;
use ieee.std_logic_1164.all;

entity de25_reset_ctrl is
  generic (
    G_STAGES : positive range 2 to 16 := 3
  );
  port (
    CLK_I        : in  std_logic;
    RST_O        : out std_logic;
    NINIT_DONE_I : in  std_logic;
    PLL_LOCKED_I : in  std_logic
  );
end entity de25_reset_ctrl;

architecture rtl of de25_reset_ctrl is
  -- '1' = SDM still configuring.
  signal initSync_r : std_logic_vector(G_STAGES - 1 downto 0) := (others => '1');
  -- '1' = PLL locked.
  signal lockSync_r : std_logic_vector(G_STAGES - 1 downto 0) := (others => '0');
  signal rst_r       : std_logic := '1';

  attribute async_reg : string;
  attribute altera_attribute : string;
  attribute async_reg of initSync_r : signal is "TRUE";
  attribute altera_attribute of initSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of lockSync_r : signal is "TRUE";
  attribute altera_attribute of lockSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
begin
  pr_reset_sync : process (CLK_I)
  begin
    if rising_edge(CLK_I) then
      initSync_r <= initSync_r(G_STAGES - 2 downto 0) & NINIT_DONE_I;
      lockSync_r <= lockSync_r(G_STAGES - 2 downto 0) & PLL_LOCKED_I;
      rst_r       <= initSync_r(G_STAGES - 1) or not lockSync_r(G_STAGES - 1);
    end if;
  end process pr_reset_sync;

  RST_O <= rst_r;
end architecture rtl;
