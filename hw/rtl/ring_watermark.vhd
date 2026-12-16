-- rr unknown-llm (AI-generated)
-------------------------------------------------------------------------------
-- File       : ring_watermark.vhd
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-------------------------------------------------------------------------------
-- Description: DS-P3.60 ring-FILL watermark ALARM with hysteresis.
--
-- Raises a LEVEL ALARM (→ IRQ_F2P) when an SPSC ring's occupancy crosses a
-- HIGH watermark, so the consumer is told to drain BEFORE the ring overflows
-- (the early-warning complement to DS-T2.22's after-the-fact overflow counter).
--
-- The ALARM is a Schmitt trigger (two watermarks) to avoid interrupt thrash:
--   * SET   when FILL rises to/through HIGH (default 75% of the ring),
--   * CLEAR only when the consumer has drained back below LOW (default 50%).
-- So one FILL excursion = exactly one interrupt episode; the line stays
-- asserted through the whole drain and re-arms only after a deep drain. The
-- ALARM is level-sensitive so a slow PS can never miss it (GIC level-high).
--
-- FILL = (COMMIT_OFF - READ_OFF) mod 2^G_ADDR_WIDTH, computed by natural
-- unsigned wraparound on the ring-relative byte offsets. The caller passes
-- the low G_ADDR_WIDTH bits of the commit (write) and read pointers — for a
-- ring whose base is 2^G_ADDR_WIDTH-aligned those are the relative offsets.
--
-- Watermarks are fractions of the ring (G_HIGH_NUM/G_DEN, G_LOW_NUM/G_DEN) so
-- the unit test can shrink the ring (small G_ADDR_WIDTH) without changing the
-- thresholds' meaning. G_LOW_NUM < G_HIGH_NUM must hold (real hysteresis).
-------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity ring_watermark is
  generic (
    G_ADDR_WIDTH : integer := 28;  -- log2(RING_BYTES); 28 → 256 MB
    G_HIGH_NUM   : integer := 3;   -- HIGH = G_HIGH_NUM/G_DEN of full (3/4 = 75%)
    G_LOW_NUM    : integer := 2;   -- LOW  = G_LOW_NUM /G_DEN of full (2/4 = 50%)
    G_DEN        : integer := 4
  );
  port (
    CLK        : in  std_logic;
    RST        : in  std_logic;  -- synchronous, active-high
    COMMIT_OFF : in  std_logic_vector(G_ADDR_WIDTH - 1 downto 0);  -- ring write offset
    READ_OFF   : in  std_logic_vector(G_ADDR_WIDTH - 1 downto 0);  -- ring read  offset
    FILL       : out std_logic_vector(G_ADDR_WIDTH - 1 downto 0);  -- occupancy (RO obs)
    ALARM      : out std_logic;                       -- LEVEL ALARM → IRQ_F2P
    ALARM_CNT  : out std_logic_vector(31 downto 0)    -- # excursions ≥ HIGH
  );
end entity ring_watermark;

architecture rtl of ring_watermark is
  constant C_HIGH : unsigned(G_ADDR_WIDTH - 1 downto 0)
    := to_unsigned((2**G_ADDR_WIDTH / G_DEN) * G_HIGH_NUM, G_ADDR_WIDTH);
  constant C_LOW  : unsigned(G_ADDR_WIDTH - 1 downto 0)
    := to_unsigned((2**G_ADDR_WIDTH / G_DEN) * G_LOW_NUM,  G_ADDR_WIDTH);

  signal fill_r  : unsigned(G_ADDR_WIDTH - 1 downto 0) := (others => '0');
  signal alarm_r : std_logic := '0';
  signal cnt_r   : unsigned(31 downto 0) := (others => '0');
begin
  -- elaboration guard: hysteresis only makes sense with LOW strictly below HIGH
  assert G_LOW_NUM < G_HIGH_NUM
    report "ring_watermark: G_LOW_NUM must be < G_HIGH_NUM (need real hysteresis)"
    severity failure;

  pr_watermark : process (CLK)
  begin
    if rising_edge(CLK) then
      if RST = '1' then
        fill_r  <= (others => '0');
        alarm_r <= '0';
        cnt_r   <= (others => '0');
      else
        fill_r <= unsigned(COMMIT_OFF) - unsigned(READ_OFF);  -- mod 2^width
        if alarm_r = '0' then
          if fill_r >= C_HIGH then        -- crossed HIGH while armed → fire once
            alarm_r <= '1';
            cnt_r   <= cnt_r + 1;
          end if;
        else
          if fill_r < C_LOW then          -- drained below LOW → re-arm
            alarm_r <= '0';
          end if;
        end if;
      end if;
    end if;
  end process pr_watermark;

  FILL      <= std_logic_vector(fill_r);
  ALARM     <= alarm_r;
  ALARM_CNT <= std_logic_vector(cnt_r);
end architecture rtl;
