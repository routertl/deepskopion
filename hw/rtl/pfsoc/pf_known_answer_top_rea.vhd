-- rr unknown-llm (AI-generated)
-------------------------------------------------------------------------------
-- File       : pf_known_answer_top_rea.vhd
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-- Description: PolarFire SoC known-answer wrapper: pf_known_answer_core (G_KA = 90) with the REA analyzer on the
--              dedicated JTAG TAP through the UJTAG primitive.
--
-- pf_known_answer_top_rea.vhd — PolarFire SoC known-answer IMAGE with an on-chip
-- REA (RouteRTL Embedded Analyzer) core. DS-P2.132 (PF-T10 / RTL-P3.1706
-- first-silicon witness). Instantiates pf_known_answer_core (G_KA = 90, low
-- nibble 0xA) and wires its deterministic known-answer word (PROBE_O) into
-- rr_rea_jtag_microchip, which taps the dedicated JTAG TAP via Microchip's
-- UJTAG primitive (zero user pins) so the trace is read back over the embedded
-- FlashPro5 + OpenOCD transport.
--
-- The REA sample word (PROBE_O) is, LSB-first: counter[7:0] :: 0xA :: heartbeat
-- :: "101". The exported VCD is checked for that EXACT pattern (nibble 0xA at
-- bits[11:8], sync "101" at bits[15:13], counter[7:0] incrementing) — not mere
-- non-emptiness — which is what makes this a real known-answer capture.

library ieee;
use ieee.std_logic_1164.all;

entity pf_known_answer_top_rea is
  port (
    ref_clk_50mhz : in  std_logic;
    -- Dedicated JTAG TAP pins for the UJTAG macro. Libero maps these to the
    -- device's hardwired JTAG pads (dedicated bank) — they consume no user
    -- package pins — but they MUST be real top-level ports (see the wrapper).
    JTAG_TCK      : in  std_logic;
    JTAG_TDI      : in  std_logic;
    JTAG_TMS      : in  std_logic;
    JTAG_TRSTB    : in  std_logic;
    LED           : out std_logic_vector(3 downto 0);
    JTAG_TDO      : out std_logic
    );
end entity pf_known_answer_top_rea;

architecture rtl of pf_known_answer_top_rea is

  signal probe : std_logic_vector(15 downto 0);

  -- rr_rea_ujtag_local: the Microchip UJTAG wrapper around the LOCAL rr_rea_top
  -- (hw/rtl/pfsoc/rr_rea_ujtag_local.vhd). The SDK's rr_rea_jtag_microchip.vhd
  -- targets a newer, incompatible rr_rea_top interface — see that file's header.
  component rr_rea_ujtag_local is
    generic (
      G_SAMPLE_W    : positive := 12;
      G_DEPTH       : positive := 4096;
      G_TIMESTAMP_W : natural  := 32;
      G_NUM_CHAN    : positive := 1;
      G_CTRL_CHAIN  : integer  := 1
      );
    port (
      CLK_SAMPLE  : in  std_logic;
      RST_SAMPLE  : in  std_logic;
      probe_in    : in  std_logic_vector(G_SAMPLE_W - 1 downto 0);
      trigger_out : out std_logic;
      JTAG_TCK    : in  std_logic;
      JTAG_TDI    : in  std_logic;
      JTAG_TMS    : in  std_logic;
      JTAG_TRSTB  : in  std_logic;
      JTAG_TDO    : out std_logic
      );
  end component rr_rea_ujtag_local;

begin

  i_core : entity work.pf_known_answer_core
    generic map (
      G_KA        => 90,                -- 0x5A, REA known-answer nibble 0xA
      G_BLINK_BIT => 24
      )
    port map (
      ref_clk_50mhz => ref_clk_50mhz,
      LED           => LED,
      PROBE_O       => probe
      );

  u_rea : rr_rea_ujtag_local
    generic map (
      G_SAMPLE_W    => 16,
      G_DEPTH       => 4096,
      G_TIMESTAMP_W => 32,
      G_NUM_CHAN    => 1,
      G_CTRL_CHAIN  => 1
      )
    port map (
      CLK_SAMPLE  => ref_clk_50mhz,
      RST_SAMPLE  => '0',
      probe_in    => probe,
      trigger_out => open,
      JTAG_TCK    => JTAG_TCK,
      JTAG_TDI    => JTAG_TDI,
      JTAG_TMS    => JTAG_TMS,
      JTAG_TRSTB  => JTAG_TRSTB,
      JTAG_TDO    => JTAG_TDO
      );

end architecture rtl;
