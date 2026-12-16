-- rr unknown-llm (AI-generated)
-------------------------------------------------------------------------------
-- File       : fic0_rea_sampler.vhd
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-- Description: Analyzer sample word for the PolarFire FIC0 read-path capture: 37-bit sample from the fabric probe and
--              the stall-trigger outputs, registered on CLK_I.
-- DS-P2.326: the analyzer sample word for the PolarFire FIC0 read-path capture.
--
-- SAMPLE_O, registered on CLK_I, LSB first:
--   [31:0]  PROBE_I: the fabric's FIC0_RD_PROBE_O ([0] ARVALID [1] ARREADY [2] RVALID [3] RREADY
--           [5:4] RRESP [13:6] ARADDR(7:0) [21:14] ARID [29:22] RID [30] RLAST [31] '0')
--   [32] stall  [33] outstanding  [34] trig  [35] heartbeat   (from fic0_stall_trigger)
--   [36] event: an AR handshake, an R handshake, or a change of trig in this clock. A stall's own
--        rise and fall are not events: every normal read stalls for its latency, so they would double
--        the stored samples per read; the trigger sample carries stall/outstanding when it fires.
-- The analyzer stores only samples with event = 1 (one storage qualifier, bit 36 EQ 1), so its
-- depth counts bus events, not clock cycles. The register keeps the probe nets to one fanout
-- inside the fabric's FIC0 timing paths.
--
-- Bench-only: instantiated by deepskopion_pfsoc_top_fic0_rea, never by the product top.
library ieee;
use ieee.std_logic_1164.all;

entity fic0_rea_sampler is
  port (
    CLK_I         : in  std_logic;
    PROBE_I       : in  std_logic_vector(31 downto 0);
    STALL_I       : in  std_logic;
    OUTSTANDING_I : in  std_logic;
    TRIG_I        : in  std_logic;
    HEARTBEAT_I   : in  std_logic;
    SAMPLE_O      : out std_logic_vector(36 downto 0)
  );
end entity fic0_rea_sampler;

architecture rtl of fic0_rea_sampler is
  signal trig_r   : std_logic := '0';
  signal eventW  : std_logic;
  signal sample_r : std_logic_vector(36 downto 0) := (others => '0');
begin

  eventW <= (PROBE_I(0) and PROBE_I(1)) or (PROBE_I(2) and PROBE_I(3))
             or (TRIG_I xor trig_r);

  pr_sample : process (CLK_I)
  begin
    if rising_edge(CLK_I) then
      trig_r   <= TRIG_I;
      sample_r <= eventW & HEARTBEAT_I & TRIG_I & OUTSTANDING_I & STALL_I & PROBE_I;
    end if;
  end process pr_sample;

  SAMPLE_O <= sample_r;

end architecture rtl;
