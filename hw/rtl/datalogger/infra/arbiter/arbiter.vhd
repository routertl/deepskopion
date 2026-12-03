-- rr unknown-llm (AI-generated)
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-------------------------------------------------------------------------------
-- File       : arbiter.vhd
-- Standard   : VHDL-2008
-- Description: N-input round-robin arbiter with per-input sync FIFOs and
--              optional chaining output FIFO. Slim post-D.4 shape — token
--              messages, metadata insertion, weights, RR fill-level mode,
--              and FLUSH machinery have all been removed (vestigial under
--              the ZS-frame stamping model — every message now self-
--              describes via the downstream zs_msg_framer).
--
--              Behaviour:
--                * One sync FIFO per input (G_FIFO_DEPTH wide, FWFT).
--                * Round-robin selector rotates ONLY when the currently
--                  selected FIFO is empty (skip empty inputs without
--                  consuming a slot) OR when one word has been forwarded
--                  to the output (one word per input per RR tour).
--                * READY='0' stalls the output handshake; selector stays
--                  on the current input until the consumer accepts.
--                * Optional G_OUTPUT_FIFO=1 inserts a chaining FIFO
--                  between the mux and DOUT — used by the 2nd-layer
--                  arbiter inside datalogger_gather.
-------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.std_logic_misc.all;
library tich;
use tich.datalogger_pkg.all;
use tich.arbiter_pkg.all;

entity arbiter is
  generic (
    G_FIFO_DEPTH  : integer := 9;                     -- log2-style: FIFO holds 2^G_FIFO_DEPTH words
    G_NUM_INPUTS  : integer := 4;
    G_OUTPUT_FIFO : integer := 1;                     -- 1 = insert chaining FIFO on output; 0 = passthrough mux
    G_DATA_WIDTH  : integer := C_INPUT_WIDTH          -- DS-P3.29: parametric so the same arbiter can carry
                                                      -- bare 32-bit datalogger messages OR wider tagged tuples
                                                      -- (payload + datalogger_id + msg_type) through the chain.
  );
  port (
    CLK        : in  std_logic;
    RST        : in  std_logic;
    -- Per-input data + valid (flat). Bit i of DIN_VALID gates the
    -- (i+1)*G_DATA_WIDTH-1 downto i*G_DATA_WIDTH slice of DIN_DATA.
    DIN_DATA   : in  std_logic_vector(G_NUM_INPUTS * G_DATA_WIDTH - 1 downto 0);
    DIN_VALID  : in  std_logic_vector(G_NUM_INPUTS - 1 downto 0);
    -- Arbitrated output stream (flat).
    DOUT_DATA  : out std_logic_vector(G_DATA_WIDTH - 1 downto 0);
    DOUT_VALID : out std_logic;
    DOUT_EMPTY : out std_logic;
    DOUT_FULL  : out std_logic;
    -- Per-input FIFO status.
    EMPTY      : out std_logic_vector(0 to G_NUM_INPUTS - 1);
    FULL       : out std_logic_vector(0 to G_NUM_INPUTS - 1);
    FIFO_CNT   : out t_fifo_buffer_cnt(0 to G_NUM_INPUTS - 1)(G_FIFO_DEPTH + 1 - 1 downto 0);
    -- Output-side ready (consumer back-pressure).
    READY      : in  std_logic
  );
end entity arbiter;

architecture rtl of arbiter is

  -----------------------------------------------------------------------------
  -- Constants
  -----------------------------------------------------------------------------
  constant C_ONE_HOT_INIT       : std_logic_vector(G_NUM_INPUTS - 1 downto 0) := (0 => '1', others => '0');
  constant C_ARB_FIFO_FWFT      : integer := 1;
  constant C_ARB_FIFO_CNT_WIDTH : integer := G_FIFO_DEPTH + C_ARB_FIFO_FWFT;

  -----------------------------------------------------------------------------
  -- Per-input FIFO bundle
  -----------------------------------------------------------------------------
  type t_fifo_data_array is array (0 to G_NUM_INPUTS - 1) of std_logic_vector(G_DATA_WIDTH - 1 downto 0);
  type t_fifo_cnt_array  is array (0 to G_NUM_INPUTS - 1) of std_logic_vector(C_ARB_FIFO_CNT_WIDTH - 1 downto 0);

  signal fifoDin      : t_fifo_data_array := (others => (others => '0'));
  signal fifoDout     : t_fifo_data_array := (others => (others => '0'));
  signal fifoWrEn    : std_logic_vector(0 to G_NUM_INPUTS - 1) := (others => '0');
  signal fifoRdEn    : std_logic_vector(0 to G_NUM_INPUTS - 1) := (others => '0');
  signal fifoFull     : std_logic_vector(0 to G_NUM_INPUTS - 1) := (others => '0');
  signal fifoEmpty    : std_logic_vector(0 to G_NUM_INPUTS - 1) := (others => '1');
  signal fifoDataCnt : t_fifo_cnt_array := (others => (others => '0'));
  signal fifoRstBusy : std_logic_vector(0 to G_NUM_INPUTS - 1) := (others => '0');

  signal fifosBusy : std_logic := '0';

  -----------------------------------------------------------------------------
  -- Mux + RR selector
  -----------------------------------------------------------------------------
  signal sel_r        : std_logic_vector(G_NUM_INPUTS - 1 downto 0) := C_ONE_HOT_INIT;
  signal selIndex    : integer range 0 to G_NUM_INPUTS - 1 := 0;
  signal muxData     : std_logic_vector(G_DATA_WIDTH - 1 downto 0) := (others => '0');
  signal muxValid    : std_logic := '0';
  signal readyInt    : std_logic := '0';
  signal acceptWord  : std_logic := '0';   -- muxValid AND readyInt — output handshake fires

begin

  -----------------------------------------------------------------------------
  -- Per-input FIFOs
  -----------------------------------------------------------------------------
  GEN_FIFO_IN : for i in 0 to G_NUM_INPUTS - 1 generate
    fifoDin(i)   <= DIN_DATA((i + 1) * G_DATA_WIDTH - 1 downto i * G_DATA_WIDTH);
    -- DS-T2.1 (2026-05-16) — gate wr_en on `not fifoRstBusy(i)` in
    -- addition to `not fifoFull(i)`. The XPM FWFT FIFO holds RST_BUSY
    -- high for ~3 cycles after RST drops; without this gate writes
    -- arriving during the RST_BUSY window are silently dropped by the
    -- macro. Contract: producers driving DIN_VALID(i) immediately on
    -- the RST-release cycle see the writes dropped — fix moves that
    -- gating inside the arbiter so the producer doesn't need to know
    -- about FIFO internals.
    fifoWrEn(i) <= DIN_VALID(i) and not fifoFull(i) and not fifoRstBusy(i);

    i_fifo_in : entity tich.fifo_sync
      generic map (
        G_FIFO_DEPTH  => G_FIFO_DEPTH,
        G_FIFO_WIDTH  => G_DATA_WIDTH,
        G_FIFO_FWFT   => C_ARB_FIFO_FWFT,
        G_CALLER_NAME => "Arbiter Buffer In"
      )
      port map (
        RST       => RST,
        CLK       => CLK,
        DIN       => fifoDin(i),
        WR_EN     => fifoWrEn(i),
        RD_EN     => fifoRdEn(i),
        DOUT      => fifoDout(i),
        FULL      => fifoFull(i),
        PROG_FULL => open,
        EMPTY     => fifoEmpty(i),
        DATA_CNT  => fifoDataCnt(i),
        RST_BUSY  => fifoRstBusy(i)
      );

    FULL(i)     <= fifoFull(i);
    EMPTY(i)    <= fifoEmpty(i);
    FIFO_CNT(i) <= unsigned(fifoDataCnt(i));
  end generate GEN_FIFO_IN;

  fifosBusy <= or_reduce(fifoRstBusy);

  -----------------------------------------------------------------------------
  -- One-hot to index conversion
  -----------------------------------------------------------------------------
  pr_one_hot_to_index : process (all)
  begin
    selIndex <= 0;
    for i in 0 to G_NUM_INPUTS - 1 loop
      if sel_r(i) = '1' then
        selIndex <= i;
      end if;
    end loop;
  end process pr_one_hot_to_index;

  -----------------------------------------------------------------------------
  -- Mux + handshake
  -- The selected FIFO is FWFT, so `fifoDout(selIndex)` already holds the
  -- next word when fifoEmpty(selIndex)='0'. acceptWord pulses for one
  -- cycle when the downstream consumer takes a word.
  -----------------------------------------------------------------------------
  muxData    <= fifoDout(selIndex);
  muxValid   <= not fifoEmpty(selIndex) and not fifosBusy;
  acceptWord <= muxValid and readyInt;

  -- Pop the selected FIFO exactly when the consumer accepts the word.
  GEN_RD_EN : for i in 0 to G_NUM_INPUTS - 1 generate
    fifoRdEn(i) <= acceptWord when (i = selIndex) else '0';
  end generate GEN_RD_EN;

  -----------------------------------------------------------------------------
  -- Round-robin rotation
  -- Rotate one-hot when EITHER (a) we just popped a word from the current
  -- selected input (fair sharing — one word per tour) OR (b) the current
  -- selected input is empty and there's no rst-busy storm (skip dead
  -- slots without burning output bandwidth).
  -----------------------------------------------------------------------------
  pr_sel : process (CLK)
  begin
    if rising_edge(CLK) then
      if RST = '1' then
        sel_r <= C_ONE_HOT_INIT;
      elsif fifosBusy = '0' then
        if acceptWord = '1' then
          sel_r <= sel_r(G_NUM_INPUTS - 2 downto 0) & sel_r(G_NUM_INPUTS - 1);
        elsif fifoEmpty(selIndex) = '1' then
          sel_r <= sel_r(G_NUM_INPUTS - 2 downto 0) & sel_r(G_NUM_INPUTS - 1);
        end if;
      end if;
      assert unsigned(sel_r) /= 0
        report "arbiter: sel_r collapsed to all-zero (one-hot invariant broken)"
        severity error;
    end if;
  end process pr_sel;

  -----------------------------------------------------------------------------
  -- Output stage — optional chaining FIFO or direct mux pass-through.
  -----------------------------------------------------------------------------
  GEN_FIFO_OUT : if G_OUTPUT_FIFO > 0 generate
    signal fifoOutDin      : std_logic_vector(G_DATA_WIDTH - 1 downto 0);
    signal fifoOutDout     : std_logic_vector(G_DATA_WIDTH - 1 downto 0);
    signal fifoOutWrEn    : std_logic;
    signal fifoOutRdEn    : std_logic;
    signal fifoOutFull     : std_logic;
    signal fifoOutEmpty    : std_logic;
    signal fifoOutDataCnt : std_logic_vector(C_ARB_FIFO_CNT_WIDTH - 1 downto 0);
  begin

    fifoOutDin   <= muxData;
    fifoOutWrEn <= acceptWord;
    fifoOutRdEn <= READY and not fifoOutEmpty;
    readyInt      <= not fifoOutFull;

    i_fifo_out : entity tich.fifo_sync
      generic map (
        G_FIFO_DEPTH  => G_FIFO_DEPTH,
        G_FIFO_WIDTH  => G_DATA_WIDTH,
        G_FIFO_FWFT   => C_ARB_FIFO_FWFT,
        G_CALLER_NAME => "Arbiter Buffer Out"
      )
      port map (
        RST      => RST,
        CLK      => CLK,
        DIN      => fifoOutDin,
        WR_EN    => fifoOutWrEn,
        RD_EN    => fifoOutRdEn,
        DOUT     => fifoOutDout,
        FULL     => fifoOutFull,
        EMPTY    => fifoOutEmpty,
        DATA_CNT => fifoOutDataCnt,
        RST_BUSY => open
      );

    DOUT_DATA  <= fifoOutDout;
    DOUT_VALID <= not fifoOutEmpty;
    DOUT_EMPTY <= fifoOutEmpty;
    DOUT_FULL  <= fifoOutFull;

  else generate

    -- Direct pass-through mux; consumer must use READY for back-pressure.
    readyInt  <= READY and not fifosBusy;
    DOUT_DATA  <= muxData;
    DOUT_VALID <= muxValid and readyInt;
    DOUT_EMPTY <= not muxValid;
    DOUT_FULL  <= '0';

  end generate GEN_FIFO_OUT;

end architecture RTL;
