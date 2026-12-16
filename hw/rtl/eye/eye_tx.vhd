-- rr unknown-llm (AI-generated)
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
--------------------------------------------------------------------------------
-- File       : eye_tx.vhd
-- Standard   : VHDL-2008
-- Description: Master (TX) side of the cross-board eye pair
-- Project    : deepskopion — eye-scan / BERT instrument (DS-P3.440)
-- Purpose    : Free-running PRBS on the bit clock the master forwards to the slave on its
--              own lane; the slave's eye_rx measures it after the cable and an IDELAY.
--              Same generator as eye_engine (prbs_gen: x^7 + x^6 + 1 for G_ORDER 7,
--              all-ones seed, one registered bit per CLK while EN = '1', TX_O held while
--              EN = '0'), with no measurement window: the slave owns the window.
--------------------------------------------------------------------------------

library ieee;
  use ieee.std_logic_1164.all;
library tich;

entity eye_tx is
  generic (
    G_ORDER : positive := 7               -- PRBS order of the measured link
  );
  port (
    CLK       : in  std_logic;            -- TX bit clock; forwarded to the slave on its own lane
    RST       : in  std_logic;            -- sync, active-high: reloads the all-ones seed
    EN        : in  std_logic;            -- '1': one PRBS bit per CLK; '0': TX_O holds its last bit
    TX_O      : out std_logic;            -- serial PRBS bit to the data lane
    DBG_TX_SR : out std_logic_vector(G_ORDER-1 downto 0)
  );
end entity eye_tx;

architecture rtl of eye_tx is
begin
  i_gen : entity tich.prbs_gen
    generic map ( G_ORDER => G_ORDER )
    port map ( CLK => CLK, RST => RST, EN => EN, DOUT => TX_O, DBG_SR => DBG_TX_SR );
end architecture rtl;
