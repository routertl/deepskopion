-- rr unknown-llm (AI-generated)
-------------------------------------------------------------------------------
-- File       : fic0_stall_trigger.vhd
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-- Description: Stall trigger for the on-chip analyzer on the PolarFire FIC0 read channel: asserts TRIG_O once a read
--              has stalled for G_STALL_CYCLES consecutive clocks.
-- DS-P2.326: stall trigger for an on-chip analyzer on the PolarFire FIC0 read channel.
--
-- Watches one AXI read channel (single-beat reads: one R handshake per AR) and asserts
-- TRIG_O once a read has been stalled for G_STALL_CYCLES consecutive clocks. A read is
-- stalled while either
--   * an AR is offered and not accepted (ARVALID and not ARREADY), or
--   * an AR has been accepted and its R handshake has not yet happened.
-- TRIG_O is sticky until RST_I: the analyzer arms once and the trigger stays set however
-- long the bus stays stuck. STALL_O shows the stall condition itself, and
-- OUTSTANDING_O whether an accepted read is still waiting for its R, so a capture tells
-- the two stall kinds apart. HEARTBEAT_O is bit G_HEARTBEAT_BIT of a free-running
-- counter: a sample in which it still toggles proves CLK_I was running.
--
-- Bench-only: instantiated by deepskopion_pfsoc_top_fic0_rea, never by the product top.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity fic0_stall_trigger is
  generic (
    G_STALL_CYCLES  : positive := 1_000_000;  -- 10 ms at 100 MHz
    G_HEARTBEAT_BIT : natural  := 9
  );
  port (
    CLK_I         : in  std_logic;
    RST_I         : in  std_logic;
    ARVALID_I     : in  std_logic;
    ARREADY_I     : in  std_logic;
    RVALID_I      : in  std_logic;
    RREADY_I      : in  std_logic;
    STALL_O       : out std_logic;
    OUTSTANDING_O : out std_logic;
    TRIG_O        : out std_logic;
    HEARTBEAT_O   : out std_logic
  );
end entity fic0_stall_trigger;

architecture rtl of fic0_stall_trigger is
  signal outstanding_r : std_logic := '0';
  signal count_r       : natural range 0 to G_STALL_CYCLES := 0;
  signal trig_r        : std_logic := '0';
  signal hb_r          : unsigned(G_HEARTBEAT_BIT downto 0) := (others => '0');
  signal stall         : std_logic;
begin

  stall <= (ARVALID_I and not ARREADY_I) or outstanding_r;

  pr_track : process (CLK_I)
  begin
    if rising_edge(CLK_I) then
      hb_r <= hb_r + 1;
      if RST_I = '1' then
        outstanding_r <= '0';
        count_r       <= 0;
        trig_r        <= '0';
      else
        -- An accepted AR opens a read; its R handshake closes it. Both in one clock
        -- (a new AR in the same cycle the previous R completes) keep it open.
        if ARVALID_I = '1' and ARREADY_I = '1' then
          outstanding_r <= '1';
        elsif RVALID_I = '1' and RREADY_I = '1' then
          outstanding_r <= '0';
        end if;

        if stall = '1' then
          if count_r < G_STALL_CYCLES then
            count_r <= count_r + 1;
          end if;
          if count_r = G_STALL_CYCLES - 1 then
            trig_r <= '1';
          end if;
        else
          count_r <= 0;
        end if;
      end if;
    end if;
  end process pr_track;

  STALL_O       <= stall;
  OUTSTANDING_O <= outstanding_r;
  TRIG_O        <= trig_r;
  HEARTBEAT_O   <= hb_r(G_HEARTBEAT_BIT);

end architecture rtl;
