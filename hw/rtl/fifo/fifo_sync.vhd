-- rr unknown-llm (AI-generated)
-------------------------------------------------------------------------------
-- File       : fifo_sync.vhd
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: MIT
-------------------------------------------------------------------------------
-- Description: Project FIFO boundary for portable synchronous buffering.
--
-- G_FIFO_DEPTH remains the address width (the FIFO contains 2**G_FIFO_DEPTH
-- words), preserving the historical deepskopion interface.  The implementation
-- is supplied by the registry-pinned open-logic FIFO.  G_FIFO_FWFT selects the
-- observable read contract: first-word fall-through, or a one-cycle registered
-- output for the UART playback path.
-------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

library olo;

entity fifo_sync is
  generic (
    G_FIFO_DEPTH   : integer := 6;
    G_FIFO_WIDTH   : integer := 32;
    G_FIFO_FWFT    : integer := 1;
    G_FULL_SLACK   : integer := 6;
    G_EMPTY_SLACK  : integer := 6;
    G_DEBUG_TRACES : integer := 0;
    G_CALLER_NAME  : string  := "not defined"
  );
  port (
    CLK : in std_logic;
    RST : in std_logic;
    RST_BUSY   : out std_logic;

    DIN        : in  std_logic_vector(G_FIFO_WIDTH - 1 downto 0);
    WR_EN      : in  std_logic;
    RD_EN      : in  std_logic;
    DOUT       : out std_logic_vector(G_FIFO_WIDTH - 1 downto 0);
    FULL       : out std_logic;
    EMPTY      : out std_logic;
    PROG_FULL  : out std_logic;
    PROG_EMPTY : out std_logic;
    DATA_CNT   : out std_logic_vector(G_FIFO_DEPTH downto 0) := (others => '0')
  );
end entity fifo_sync;

architecture rtl of fifo_sync is
  constant C_FIFO_WORD_DEPTH : positive := 2**G_FIFO_DEPTH;

  signal fifoDout      : std_logic_vector(G_FIFO_WIDTH - 1 downto 0);
  signal fifoDoutStd_r  : std_logic_vector(G_FIFO_WIDTH - 1 downto 0) := (others => '0');
  signal fifoFull      : std_logic;
  signal fifoEmpty     : std_logic;
  signal fifoAlmFull  : std_logic;
  signal fifoAlmEmpty : std_logic;
  signal fifoInLevel  : std_logic_vector(G_FIFO_DEPTH downto 0);
  signal fifoOutLevel : std_logic_vector(G_FIFO_DEPTH downto 0);
  signal fifoInValid  : std_logic;
  signal fifoOutReady : std_logic;

  -- Reset-busy contract: RST_BUSY asserts at once with RST (a combinational
  -- path from RST to the output, no flop in between) and stays high for four
  -- complete clocks after RST is released.  rstPipe_r is set by a clock
  -- edge that samples RST=1, exactly like the open-logic core's own reset, so
  -- a pulse of RST that covers no rising edge does not start the four-edge
  -- window: the core keeps its contents then, and the status is masked only
  -- while RST is high.
  signal rstPipe_r : std_logic_vector(3 downto 0) := (others => '1');
  signal rstBusyInt : std_logic;
begin
  assert G_FIFO_DEPTH <= 30
    report "G_FIFO_DEPTH too large: 2 ** G_FIFO_DEPTH overflows an integer"
    severity failure;
  assert G_FIFO_FWFT = 0 or G_FIFO_FWFT = 1
    report "G_FIFO_FWFT must be 0 (registered read) or 1 (FWFT)"
    severity failure;
  assert G_FULL_SLACK >= 0 and G_FULL_SLACK <= C_FIFO_WORD_DEPTH
    report "G_FULL_SLACK must be within the FIFO depth"
    severity failure;
  assert G_EMPTY_SLACK >= 0 and G_EMPTY_SLACK <= C_FIFO_WORD_DEPTH
    report "G_EMPTY_SLACK must be within the FIFO depth"
    severity failure;

  GEN_DEBUG_TRACES : if G_DEBUG_TRACES = 1 generate
    assert false report "FIFO caller: " & G_CALLER_NAME severity note;
    assert false report "FIFO words: " & integer'image(C_FIFO_WORD_DEPTH) severity note;
  end generate GEN_DEBUG_TRACES;

  pr_reset_busy : process(CLK)
  begin
    if rising_edge(CLK) then
      if RST = '1' then
        rstPipe_r <= (others => '1');
      else
        rstPipe_r <= rstPipe_r(rstPipe_r'high - 1 downto 0) & '0';
      end if;
    end if;
  end process pr_reset_busy;

  rstBusyInt <= '1' when (RST = '1' or rstPipe_r /= "0000") else '0';
  RST_BUSY     <= rstBusyInt;

  -- Requests during reset-busy are ignored, as they were by the former FIFO
  -- primitive.  The open-logic core itself receives the synchronous reset.
  fifoInValid  <= WR_EN and not rstBusyInt;
  fifoOutReady <= RD_EN and not rstBusyInt;

  i_fifo : entity olo.olo_base_fifo_sync
    generic map (
      Width_g         => G_FIFO_WIDTH,
      Depth_g         => C_FIFO_WORD_DEPTH,
      AlmFullOn_g     => true,
      AlmFullLevel_g  => C_FIFO_WORD_DEPTH - G_FULL_SLACK,
      AlmEmptyOn_g    => true,
      AlmEmptyLevel_g => G_EMPTY_SLACK,
      RamStyle_g      => "auto",
      RamBehavior_g   => "RBW",
      ReadyRstState_g => '0'
    )
    port map (
      Clk       => CLK,
      Rst       => RST,
      In_Data   => DIN,
      In_Valid  => fifoInValid,
      In_Ready  => open,  -- lint-ok: ready-chain FULL reports capacity; rstBusyInt blocks fifoInValid in reset
      In_Level  => fifoInLevel,
      Out_Data  => fifoDout,
      Out_Valid => open,
      Out_Ready => fifoOutReady,
      Out_Level => fifoOutLevel,
      Full      => fifoFull,
      AlmFull   => fifoAlmFull,
      Empty     => fifoEmpty,
      AlmEmpty  => fifoAlmEmpty
    );

  -- Keep status deterministic for the entire reset-busy interval, including
  -- time zero before the open-logic core has observed its synchronous reset.
  FULL       <= '0' when rstBusyInt = '1' else fifoFull;
  EMPTY      <= '1' when rstBusyInt = '1' else fifoEmpty;
  PROG_FULL  <= '0' when rstBusyInt = '1' else fifoAlmFull;
  PROG_EMPTY <= '1' when rstBusyInt = '1' else fifoAlmEmpty;
  DATA_CNT   <= (others => '0') when rstBusyInt = '1' else fifoInLevel;

  GEN_FWFT : if G_FIFO_FWFT = 1 generate
    DOUT <= (others => '0') when rstBusyInt = '1' else fifoDout;
  end generate GEN_FWFT;

  GEN_REGISTERED_READ : if G_FIFO_FWFT = 0 generate
    pr_register_dout : process(CLK)
    begin
      if rising_edge(CLK) then
        if RST = '1' then
          fifoDoutStd_r <= (others => '0');
        elsif fifoOutReady = '1' and fifoEmpty = '0' then
          fifoDoutStd_r <= fifoDout;
        end if;
      end if;
    end process pr_register_dout;

    DOUT <= fifoDoutStd_r;
  end generate GEN_REGISTERED_READ;
end architecture rtl;

