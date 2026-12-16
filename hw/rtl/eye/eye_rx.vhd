-- rr unknown-llm (AI-generated)
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
--------------------------------------------------------------------------------
-- File       : eye_rx.vhd
-- Standard   : VHDL-2008
-- Description: Slave (RX) side of the cross-board eye pair
-- Project    : deepskopion — eye-scan / BERT instrument (DS-P3.440)
-- Purpose    : One measurement per START rising edge on the forwarded bit clock: S_ARM
--              holds the checker in reset for C_ARM_CYCLES, S_RUN enables it for
--              BIT_TARGET cycles, S_DONE freezes the counters until the next START.
--              eye_engine's FSM without the TX generator and without its clock split: the
--              FSM and the checker share CLK (the forwarded clock), so no CDC sits inside
--              the entity. A START while S_ARM/S_RUN is ignored. BIT_TARGET = 0 is a
--              defined no-op (straight to DONE).
--------------------------------------------------------------------------------

library ieee;
  use ieee.std_logic_1164.all;
  use ieee.numeric_std.all;
library tich;

entity eye_rx is
  generic (
    G_ORDER   : positive := 7;            -- must match the master's eye_tx
    G_LOCK_OK : positive := 32;           -- checker consecutive-match lock threshold
    G_CNT_W   : positive := 48            -- error/bit counter width
  );
  port (
    CLK        : in  std_logic;           -- the forwarded bit clock (one clock domain for FSM and checker)
    RST        : in  std_logic;           -- sync, active-high
    START      : in  std_logic;           -- rising edge launches one measurement (synchronous to CLK)
    BIT_TARGET : in  std_logic_vector(31 downto 0);  -- bits to check, quasi-static before START rises
    RX_I       : in  std_logic;           -- post-IDELAY data bit
    BUSY       : out std_logic;
    DONE       : out std_logic;
    LOCKED     : out std_logic;
    ERR_COUNT  : out std_logic_vector(G_CNT_W-1 downto 0);
    BIT_COUNT  : out std_logic_vector(G_CNT_W-1 downto 0);
    DBG_RX_SR  : out std_logic_vector(G_ORDER-1 downto 0)
  );
end entity eye_rx;

architecture rtl of eye_rx is
  type t_state is (S_IDLE, S_ARM, S_RUN, S_DONE);
  constant C_ARM_CYCLES : positive := 8;

  signal state_r   : t_state := S_IDLE;
  signal startD_r  : std_logic := '0';
  signal startPls  : std_logic;
  signal runCnt_r  : unsigned(31 downto 0) := (others => '0');
  signal armCnt_r  : integer range 0 to C_ARM_CYCLES := 0;
  signal chkRst_r  : std_logic := '1';
  signal done_r    : std_logic := '0';
  signal runEn     : std_logic;
  signal chkRst    : std_logic;
begin
  startPls <= START and not startD_r;
  runEn    <= '1' when state_r = S_RUN else '0';
  chkRst   <= RST or chkRst_r;
  BUSY     <= '1' when (state_r = S_ARM or state_r = S_RUN) else '0';
  DONE     <= done_r;

  pr_fsm : process (CLK)
  begin
    if rising_edge(CLK) then
      startD_r <= START;
      if RST = '1' then
        state_r  <= S_IDLE;
        runCnt_r <= (others => '0');
        armCnt_r <= 0;
        chkRst_r <= '1';
        done_r   <= '0';
      else
        case state_r is
          when S_IDLE | S_DONE =>
            chkRst_r <= '0';
            if startPls = '1' then
              runCnt_r <= unsigned(BIT_TARGET);
              armCnt_r <= 0;
              chkRst_r <= '1';            -- restart the checker: counters and lock cleared
              done_r   <= '0';
              state_r  <= S_ARM;
            end if;
          when S_ARM =>
            chkRst_r <= '1';
            if armCnt_r = C_ARM_CYCLES - 1 then
              chkRst_r <= '0';
              if runCnt_r = 0 then
                done_r  <= '1';
                state_r <= S_DONE;        -- BIT_TARGET = 0: defined no-op
              else
                state_r <= S_RUN;
              end if;
            else
              armCnt_r <= armCnt_r + 1;
            end if;
          when S_RUN =>
            chkRst_r <= '0';
            if runCnt_r = 1 then
              done_r  <= '1';
              state_r <= S_DONE;
            end if;
            runCnt_r <= runCnt_r - 1;
          when others =>
            state_r <= S_IDLE;
        end case;
      end if;
    end if;
  end process pr_fsm;

  i_chk : entity tich.prbs_check
    generic map ( G_ORDER => G_ORDER, G_LOCK_OK => G_LOCK_OK, G_CNT_W => G_CNT_W )
    port map (
      CLK         => CLK,
      RST         => chkRst,
      EN          => runEn,
      RX          => RX_I,
      LOCKED      => LOCKED,
      ERROR_COUNT => ERR_COUNT,
      BIT_COUNT   => BIT_COUNT,
      DBG_RXSR    => DBG_RX_SR
    );
end architecture rtl;
