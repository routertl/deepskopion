-- rr unknown-llm (AI-generated)
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-------------------------------------------------------------------------------
-- Title      : i2c_injector
-- Project    : deepskopion / datalogger self-validation (DS-P2.51 Phase 2)
-------------------------------------------------------------------------------
-- File       : i2c_injector.vhd
-- Author     : Daniel J. Mazure  <djmazure@routertl.dev>
-- Created    : 2026-05-22
-- Standard   : VHDL-2008
-------------------------------------------------------------------------------
-- Description:
--   Wraps tich.i2c_slave with an AXI-Lite-fed TX FIFO so the PS (or any
--   AXI master) can pre-load the byte sequence the slave will return
--   on master reads. The slave handles the bus protocol directly —
--   START/STOP/ACK/NACK detection, address match, open-drain SDA drive.
--
--   Architecture (clean-room implementation — i2c_slave is the responder;
--   the injector is just the regbank-fed FIFO that feeds the slave's
--   I2C_TX_DIN/VLD/RDY ports):
--
--                   CONTROL                  ┌──────────────┐
--               ───────────────────────────▶│              │
--                                            │  i2c_slave   │ ──▶ SDA_O / SDA_T
--               ┌──────────────────┐  TX     │ (responder)  │ ◀── SCL / SDA_I
--      DATAIN ─▶│ portable FIFO 8b │────────▶│ I2C_TX_*      │
--      DATAIN_VLD                  │         └──────────────┘
--               └──────────────────┘
--               STATUS ◀───────────────  fifo flags + slave errors
--
-- CONTROL layout (32 bits; matches the existing i2c_slave G_CTRL_WIDTH=16
-- field expectations, zero-padded high):
--   [0]    = enable           (active = '1'; '0' disables FSM)
--   [7:1]  = i2c_dev_address  (7-bit I2C address the slave responds to)
--   [8]    = reserved
--   [9]    = fifo_reset       (write '1' to drain TX FIFO; self-clearing)
--   [31:10]= reserved
--
-- STATUS layout (RO):
--   [0]    = fifoEmpty
--   [1]    = fifoProgFull
--   [2]    = slave_error  (sticky)
--   [G_FIFO_DEPTH+3 downto 3] = fifo data count (G_FIFO_DEPTH + 1 bits; at most bit 14)
--   [15]   = drain_busy   (DS-T3.2, DS-T3.46) — a drain in progress, or a counted byte not yet offered
--   rest   = 0
--
-- DS-T3.2 (regbank-front-door defect, 2026-05-28): the previous design
-- (a) level-sampled CONTROL[9] into fifoReset_r (so a regbank slot left
-- at '1' held the FIFO in perpetual reset) AND (b) routed fifoReset_r
-- straight into the FIFO's RST. The boundary's reset-busy guard then
-- asserted for ~5 cycles AFTER the RST pulse — any DATAIN write landing
-- inside that window was silently dropped. The canonical PS firmware
-- "reset, then preload 4 bytes" sequence (back-to-back AXI writes through
-- the regbank) lost ALL or PART of the preload. See
-- tb_regbank_i2c_inj_seam test_reset_then_immediate_preload_race.
--
-- Two changes:
--   (1) Edge-detect (CONTROL[9] and ENABLE) so fifoReset_r is a genuine
--       one-cycle pulse on the RISING edge — implements the documented
--       "self-clearing" contract regardless of how long the host leaves
--       the level high in the regbank slot.
--   (2) The FIFO is not reset by CONTROL[9]. DS-T3.46: on the fifoReset_r
--       pulse the bytes already queued are marked for discard
--       (discardCnt_r) and popped in the background, one per cycle, never
--       offered to the slave. STATUS reports only the bytes not marked, so
--       it reads empty on the edge after the pulse (I2C-INJ-REQ-5), and a
--       DATAIN write on or after that edge is kept behind the discarded
--       bytes. drain_busy (STATUS[15]) is '1' while bytes remain to be
--       discarded, and while a counted byte is not yet offered to the slave;
--       it is 0 only when the next counted byte, if any, is offered.
-------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

library tich;
use tich.datalogger_pkg.all;

entity i2c_injector is
  generic (
    G_FIFO_DEPTH  : integer range 3 to 11 := 6;  -- 2^6 = 64 bytes of pre-loaded response; 3 to 11 only (see below)
    G_FIFO_FWFT   : integer range 1 to 1 := 1;  -- only 1: first-word-fall-through, the slave reads DOUT on the pop edge
    G_CLK_FREQ_HZ : natural := 100_000_000  -- CLK freq → i2c_slave SCL-stuck-low timeout
  );
  port (
    CLK         : in  std_logic;
    RST         : in  std_logic;

    -- Timestamp slice fed straight through to the slave (used for SCL-stuck
    -- timeout + glitch detector).
    TIMESTAMP   : in  std_logic_vector(C_TIMESTAMP_WIDTH-1 downto 0);

    -- Regbank-driven control plane.
    ENABLE      : in  std_logic;                       -- master gate (e.g. regbank-slot valid)
    CONTROL     : in  std_logic_vector(31 downto 0);   -- enable / addr / fifo_reset (see header)
    DATAIN      : in  std_logic_vector(31 downto 0);   -- low 8 bits push into TX FIFO
    DATAIN_VLD  : in  std_logic;                       -- WR_EN strobe

    -- I2C bus legs — wire to the open-drain bus model in deepskopion_top.
    SCL         : in  std_logic;
    SDA_I       : in  std_logic;
    STATUS      : out std_logic_vector(31 downto 0);
    SDA_O       : out std_logic;
    SDA_T       : out std_logic;
    -- DS-T2.34 REA probe: i2c_slave FSM-meaningful internals, passed through.
    DBG         : out std_logic_vector(19 downto 0) := (others => '0');
    -- DS-T2.34 FIFO-handshake probe: [15:8]=fifoDout, [7:4]=fifoDataCnt(3:0),
    -- [3]=fifoEmpty, [2]=fifoRdEn(pop), [1]=I2C_TX_VLD, [0]=0.
    DBG_FIFO    : out std_logic_vector(15 downto 0) := (others => '0');
    DBG_SHIFT   : out std_logic_vector(7 downto 0)  := (others => '0');  -- slave's latched byte
    -- DS-T2.34 bail-decision probe (slave non-sequential abort conditions).
    DBG2        : out std_logic_vector(7 downto 0)  := (others => '0')
  );
end entity i2c_injector;

architecture rtl of i2c_injector is

  constant C_FIFO_WIDTH : integer := 8;

  signal fifoRst       : std_logic;
  signal fifoDin       : std_logic_vector(C_FIFO_WIDTH-1 downto 0);
  signal fifoDout      : std_logic_vector(C_FIFO_WIDTH-1 downto 0);
  signal fifoWrEn     : std_logic;
  signal fifoRdEn     : std_logic;
  signal fifoFull      : std_logic;
  signal fifoEmpty     : std_logic;
  signal fifoProgFull : std_logic;
  signal fifoDataCnt  : std_logic_vector(G_FIFO_DEPTH downto 0);

  -- Slave-side control word: low bit = enable, bits [7:1] = address
  -- (zero-extended to 16 bits to match i2c_slave's G_CTRL_WIDTH=16).
  signal slaveCtrl     : std_logic_vector(15 downto 0);
  signal slaveErrors   : std_logic_vector(0 downto 0);
  signal slaveErrSticky_r : std_logic := '0';

  -- Latched fifo-reset pulse from CONTROL[9]. Genuine one-cycle edge
  -- pulse (DS-T3.2) — implements the documented "self-clearing" contract.
  signal fifoReset_r   : std_logic := '0';
  signal ctrl9Prev_r        : std_logic := '0';   -- 1-cycle delay for edge-detect

  -- DS-T2.14: DATAIN_VLD from the regbank is held HIGH for several
  -- sys_clk cycles per AXI write (verified on bench: each write_u32 to
  -- I2C_INJ_DATAIN produced 5 FIFO writes). Edge-detect it so one AXI
  -- write produces one FIFO write strobe, matching the documented
  -- "DATAIN write-strobe" contract.
  signal datainVldPrev_r   : std_logic := '0';   -- 1-cycle delay for edge-detect
  signal fifoWrPulse  : std_logic;          -- one-cycle pulse per AXI write

  -- DS-T3.46 drain: on the fifoReset_r edge, discardCnt_r takes the number of
  -- bytes already in the FIFO (fifoCnt_r). Those bytes are popped in the
  -- background, one per cycle, and never offered to the slave; bytes written on
  -- or after that edge stay queued behind them. STATUS reports the visible count
  -- fifoCnt_r - discardCnt_r, so the FIFO reads empty on the edge after the
  -- pulse (I2C-INJ-REQ-5) and a write during the drain is kept. The FIFO is
  -- never reset by CONTROL[9] (DS-T3.2: a reset drops writes in its busy window).
  signal fifoCnt_r     : unsigned(G_FIFO_DEPTH downto 0) := (others => '0');  -- bytes in the FIFO
  signal discardCnt_r  : unsigned(G_FIFO_DEPTH downto 0) := (others => '0');  -- of which to discard
  signal visibleCnt    : unsigned(G_FIFO_DEPTH downto 0);
  signal discardPop    : std_logic;
  signal fifoWrAcc     : std_logic;        -- a write the FIFO accepts this edge
  signal fifoRstBusy   : std_logic;        -- fifo_sync ignores requests while 1 (after RST)
  -- DATAIN writes held while a drain frees the physical FIFO (see pr_hold): entries in order, hold0_r first.
  constant C_HOLD_DEPTH : natural := 2;
  signal holdN_r       : unsigned(1 downto 0) := (others => '0');  -- held entries, 0 .. C_HOLD_DEPTH
  signal hold0_r       : std_logic_vector(C_FIFO_WIDTH-1 downto 0) := (others => '0');
  signal hold1_r       : std_logic_vector(C_FIFO_WIDTH-1 downto 0) := (others => '0');
  signal holdLive      : unsigned(1 downto 0);  -- held entries that survive this edge (0 on a drain-start edge)
  signal holdWr        : std_logic;             -- hold0_r goes to the FIFO this edge
  signal directWr      : std_logic;             -- DATAIN goes to the FIFO this edge
  signal holdPush      : std_logic;             -- DATAIN joins the hold this edge
  signal fifoRdAcc     : std_logic;        -- a read the FIFO accepts this edge
  signal fifoRdEnSlave : std_logic;        -- slave's ready (I2C_TX_RDY)
  signal i2cTxVld       : std_logic;        -- DS-T2.34: probed TX-valid to slave
  signal dbgShiftS      : std_logic_vector(7 downto 0);

begin

  -- DS-T3.46: the slave takes the FIFO head (DOUT) on the clock edge that pops it, which only a first-word-fall-through
  -- FIFO presents (fifo_sync GEN_FWFT); with a registered read the first byte after reset would be sent as 0x00 and a
  -- queued byte consumed. Any other G_FIFO_FWFT fails elaboration: the generic's range is 1 to 1 (a language rule that
  -- every elaborator, synthesis included, applies), and this assertion states it.
  assert G_FIFO_FWFT = 1
    report "i2c_injector: G_FIFO_FWFT must be 1 (first-word-fall-through TX FIFO)"
    severity failure;

  -- DS-T3.46: STATUS packs the G_FIFO_DEPTH + 1 bit data count into [G_FIFO_DEPTH + 3 : 3], below drain_busy at bit
  -- 15, so G_FIFO_DEPTH 11 is the largest depth whose count ends at bit 14; at 12 the count's top bit and drain_busy
  -- would both drive STATUS(15). The TX FIFO's PROG_FULL slack (6 entries, fifo_sync G_FULL_SLACK) needs at least
  -- 2^3 entries. Any other depth fails elaboration: the generic's range is 3 to 11, and this assertion states it.
  assert G_FIFO_DEPTH >= 3 and G_FIFO_DEPTH <= 11
    report "i2c_injector: G_FIFO_DEPTH must be 3 to 11 (data count below STATUS(15), FIFO PROG_FULL slack)"
    severity failure;

  -- DS-T2.34: the data-available signal to the slave, as a named signal so the
  -- REA can probe it alongside fifoDout / fifoEmpty / fifoRdEn.
  -- DS-T3.46: the slave sees a byte only when no discard is pending and no drain
  -- starts in this cycle, so it never takes a byte that the drain removes.
  i2cTxVld <= '1' when fifoEmpty = '0' and discardCnt_r = 0 and fifoReset_r = '0' else '0';
  DBG_SHIFT  <= dbgShiftS;
  DBG_FIFO   <= fifoDout
              & fifoDataCnt(3 downto 0)
              & fifoEmpty & fifoRdEn & i2cTxVld & '0';

  ---------------------------------------------------------------------------
  -- CONTROL decode
  ---------------------------------------------------------------------------
  slaveCtrl <= CONTROL(15 downto 0);  -- enable, address, etc.

  -- Genuine one-cycle pulse on the RISING edge of (CONTROL[9] and ENABLE).
  -- DS-T3.2: implements the documented "self-clearing" contract — the host
  -- writes CONTROL[9]='1' once, and the pulse fires exactly once regardless
  -- of how long the host leaves the bit set in the regbank slot. The
  -- previous level-sampling form held fifoReset_r high for the entire
  -- duration of CONTROL(9), which (with the old fifoRst routing) kept
  -- the XPM FIFO in perpetual reset and silently dropped every DATAIN
  -- write until the host wrote CONTROL[9] back to '0'.
  pr_fifo_reset : process(CLK)
  begin
    if rising_edge(CLK) then
      if RST = '1' then
        fifoReset_r <= '0';
        ctrl9Prev_r      <= '0';
      else
        ctrl9Prev_r      <= CONTROL(9) and ENABLE;
        fifoReset_r <= (CONTROL(9) and ENABLE) and not ctrl9Prev_r;
      end if;
    end if;
  end process pr_fifo_reset;

  -- DS-T3.46: FIFO occupancy and the drain's discard count.
  -- fifo_sync ignores WR_EN and RD_EN for four clocks after RST while reporting
  -- FULL = 0 (fifo_sync.vhd:99-101, :135): count only what it accepts.
  fifoWrAcc  <= fifoWrEn and not fifoFull and not fifoRstBusy;
  fifoRdAcc  <= fifoRdEn and not fifoEmpty and not fifoRstBusy;
  discardPop <= '1' when discardCnt_r /= 0 and fifoEmpty = '0' else '0';
  visibleCnt <= fifoCnt_r - discardCnt_r + holdN_r;  -- a held write counts

  pr_drain : process(CLK)
    variable vCnt : unsigned(G_FIFO_DEPTH downto 0);
  begin
    if rising_edge(CLK) then
      if RST = '1' then
        fifoCnt_r    <= (others => '0');
        discardCnt_r <= (others => '0');
      else
        vCnt := fifoCnt_r;
        if fifoRdAcc = '1' then
          vCnt := vCnt - 1;
        end if;
        if fifoReset_r = '1' then
          discardCnt_r <= vCnt;                      -- every byte written before this edge
        elsif discardPop = '1' then
          discardCnt_r <= discardCnt_r - 1;
        end if;
        if fifoWrAcc = '1' then
          vCnt := vCnt + 1;                          -- a write on this edge is kept
        end if;
        fifoCnt_r <= vCnt;
      end if;
    end if;
  end process pr_drain;

  -- DS-T2.14: edge-detect DATAIN_VLD so one AXI write = one FIFO push.
  -- The regbank holds .valid high for ~5 sys_clk cycles per write; the
  -- previous level-sampled form pushed the same byte 5 times.
  pr_datain_edge : process(CLK)
  begin
    if rising_edge(CLK) then
      if RST = '1' then
        datainVldPrev_r <= '0';
      else
        datainVldPrev_r <= DATAIN_VLD and ENABLE;
      end if;
    end if;
  end process pr_datain_edge;
  fifoWrPulse <= (DATAIN_VLD and ENABLE) and not datainVldPrev_r;

  -- DS-T3.2: fifoRst is hard-RST only. CONTROL[9] is handled via the
  -- drain-mode FSM above so writes during reset don't get dropped by
  -- the XPM wr_rst_busy window.
  fifoRst   <= RST;
  -- DS-T3.46: a drain from a full FIFO reports empty at once, but the physical FIFO stays FULL until the discard
  -- pops have freed a word (measured: the drain-start edge and the next two edges). A DATAIN write that meets FULL
  -- on the drain-start edge or while discards are pending joins an ordered hold of C_HOLD_DEPTH entries, and so
  -- does every write while the hold is not empty, so the order is kept. The hold head goes to the FIFO on each
  -- edge with space. DATAIN strobes are rising-edge detected, so they are at least two clocks apart and at most
  -- two fall in that FULL window. Held entries were written before a new drain-start edge, so that edge drops them
  -- (I2C-INJ-REQ-5); a write on that edge is kept. A write that meets FULL with no drain under way is refused, as
  -- before, and so is a write that finds the hold full (an assertion reports it in simulation).
  holdLive <= (others => '0') when fifoReset_r = '1' else holdN_r;
  holdWr   <= '1' when holdLive /= 0 and fifoFull = '0' and fifoRstBusy = '0' else '0';
  directWr <= '1' when fifoWrPulse = '1' and holdLive = 0 and fifoFull = '0' else '0';
  holdPush <= '1' when fifoWrPulse = '1' and directWr = '0'
                       and (holdLive /= 0 or discardCnt_r /= 0 or fifoReset_r = '1') else '0';
  fifoDin  <= hold0_r when holdWr = '1' else DATAIN(C_FIFO_WIDTH-1 downto 0);
  fifoWrEn <= holdWr or directWr;

  pr_hold : process(CLK)
    variable vN : unsigned(1 downto 0);
  begin
    if rising_edge(CLK) then
      if RST = '1' then
        holdN_r <= (others => '0');
      else
        vN := holdLive;
        if holdWr = '1' then
          hold0_r <= hold1_r;
          vN      := vN - 1;
        end if;
        if holdPush = '1' then
          assert vN < C_HOLD_DEPTH
            report "i2c_injector: DATAIN write dropped, the drain hold is full" severity error;
          if vN = 0 then
            hold0_r <= DATAIN(C_FIFO_WIDTH-1 downto 0);
            vN      := vN + 1;
          elsif vN = 1 then
            hold1_r <= DATAIN(C_FIFO_WIDTH-1 downto 0);
            vN      := vN + 1;
          end if;
        end if;
        holdN_r <= vN;
      end if;
    end if;
  end process pr_hold;

  ---------------------------------------------------------------------------
  -- TX FIFO (response data the master will read back)
  ---------------------------------------------------------------------------
  i_tx_fifo : entity tich.fifo_sync
    generic map (
      G_FIFO_DEPTH  => G_FIFO_DEPTH,
      G_FIFO_WIDTH  => C_FIFO_WIDTH,
      G_FIFO_FWFT   => G_FIFO_FWFT,
      G_CALLER_NAME => "i2c_injector"
    )
    port map (
      CLK        => CLK,
      RST        => fifoRst,
      DIN        => fifoDin,
      WR_EN      => fifoWrEn,
      RD_EN      => fifoRdEn,
      DOUT       => fifoDout,
      FULL       => fifoFull,
      EMPTY      => fifoEmpty,
      PROG_FULL  => fifoProgFull,
      PROG_EMPTY => open,
      DATA_CNT   => fifoDataCnt,
      RST_BUSY   => fifoRstBusy
    );

  ---------------------------------------------------------------------------
  -- I2C slave (the actual bus responder).
  --
  -- In FWFT mode the FIFO presents DOUT as soon as a word is available
  -- (EMPTY='0' implies DOUT is valid). The slave consumes one byte per
  -- master-read transaction by pulsing I2C_TX_RDY; we route that to RD_EN.
  ---------------------------------------------------------------------------
  i_slave : entity tich.i2c_slave
    generic map (
      G_CTRL_WIDTH  => 16,
      G_ERROR_WIDTH => 1,
      G_ILA_EN      => 0,
      G_CLK_FREQ_HZ => G_CLK_FREQ_HZ
    )
    port map (
      CLK         => CLK,
      RST         => RST,
      SCL         => SCL,
      SDA_I       => SDA_I,
      SDA_O       => SDA_O,
      SDA_T       => SDA_T,
      TIMESTAMP   => TIMESTAMP,
      I2C_CTRL    => slaveCtrl,
      I2C_TX_DIN  => fifoDout,
      -- DS-T3.2: mask TX_VLD while draining so the slave doesn't consume
      -- drained bytes as response data. (DS-T2.34: named signal for probing.)
      I2C_TX_VLD  => i2cTxVld,
      I2C_TX_RDY  => fifoRdEnSlave,
      I2C_RX_DOUT => open,
      I2C_RX_VLD  => open,
      I2C_RX_RDY  => '1',         -- always ready to absorb whatever the master writes
      I2C_ERRORS  => slaveErrors,
      DBG         => DBG,         -- DS-T2.34 REA probe passthrough
      DBG_SHIFT   => dbgShiftS,  -- DS-T2.34 latched-byte probe passthrough
      DBG2        => DBG2          -- DS-T2.34 bail-decision probe passthrough
    );

  -- DS-T3.46: a read is a slave handshake (ready and valid) or a discard pop.
  fifoRdEn <= (fifoRdEnSlave and i2cTxVld) or discardPop;

  -- Sticky error bit — clears on RST or fifoReset_r. DS-T3.53: an error pulse in the same cycle as the drain clear
  -- wins over it (the 0xFF fallback it reports went out on the bus); RST wins over both.
  pr_err_sticky : process(CLK)
  begin
    if rising_edge(CLK) then
      if RST = '1' then
        slaveErrSticky_r <= '0';
      elsif slaveErrors(0) = '1' then
        slaveErrSticky_r <= '1';
      elsif fifoReset_r = '1' then
        slaveErrSticky_r <= '0';
      end if;
    end if;
  end process pr_err_sticky;

  ---------------------------------------------------------------------------
  -- STATUS pack — drive each bit/slice once, tie remaining high bits to '0'.
  -- DS-T3.2: bit [15] = drain_busy. Sits above the data-count slice for
  -- any supported FIFO depth.
  ---------------------------------------------------------------------------
  STATUS(0)                                               <= '1' when visibleCnt = 0 else '0';
  STATUS(1)                                               <= fifoProgFull;
  STATUS(2)                                               <= slaveErrSticky_r;
  STATUS(G_FIFO_DEPTH + 3 downto 3)                       <= std_logic_vector(visibleCnt);
  STATUS(14 downto G_FIFO_DEPTH + 4)                      <= (others => '0');
  -- DS-T3.46: drain_busy is 0 only when the next counted byte, if any, is offered to the slave: 1 on the drain-start
  -- pulse, while discards are pending, while writes are held, and on the edge after a write into an empty FIFO,
  -- whose EMPTY shows the write one edge later.
  STATUS(15) <= '1' when discardCnt_r /= 0 or fifoReset_r = '1' or holdN_r /= 0 or (fifoEmpty = '1' and fifoCnt_r /= 0)
                else '0';
  STATUS(31 downto 16)                                    <= (others => '0');

end architecture rtl;
