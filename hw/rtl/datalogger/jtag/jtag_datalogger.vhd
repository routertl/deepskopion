-- rr unknown-llm (AI-generated)
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-------------------------------------------------------------------------------
-- Title      : jtag_datalogger  (DS-P3.56 / JTAG P1)
-- Project    : deepskopion
-- File       : jtag_datalogger.vhd
-- Standard   : VHDL-2008
-- Style      : ESA-aligned two-process (pr_comb / pr_seq, t_reg record),
--              PascalCase internals; datalogger-contract UPPER_CASE ports (the
--              interface every datalogger shares with datalogger_gather).
-------------------------------------------------------------------------------
-- Description: PASSIVE IEEE-1149.1 (JTAG/TAP) datalogger. Watches TCK/TMS/TDI/TDO
-- as INPUTS ONLY (never drives the chain), mirrors the 16-state TAP FSM, and
-- captures the IR/DR shift streams (TDI host->device, TDO device->host) byte
-- by byte, emitting 32-bit zs_msg messages per
-- hw/rtl/datalogger/jtag/jtag_datalogger_protocol.yml. Domain = DOMAIN_JTAG (0x8,
-- system_ids.yml). Standard datalogger interface so it drops into datalogger_gather.
--
-- P1 SCOPE — CLK_SYS OVERSAMPLING (no second clock domain): TCK is an external,
-- async clock. P1 2-FF-synchronises TCK/TMS/TDI/TDO into clk_sys and advances
-- the TAP FSM on detected TCK rising edges (like the other deepskopion dataloggers
-- oversample their async buses), keeping the timestamp direct. CONSTRAINT: TCK
-- must be well below clk_sys (~<= clk_sys/4) for clean edge detection. A true
-- TCK-domain front-end for high-speed TCK is the P2 enhancement
-- (jtag_datalogger_protocol.yml open_points.tck_clock_domain).
--
-- BIT ORDER: JTAG shifts LSB-first; full TDI/TDO bytes are emitted LSB-first.
-- A sub-byte final shift byte carries its valid-bit count N in the *_shift_end
-- event low nibble; its N valid bits sit in the TOP N byte positions
-- (right-shift accumulator), so SW right-aligns the final byte by (8 - N).
-------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

library tich;
use tich.datalogger_pkg.all;       -- C_DATALOGGER_MSG_WIDTH (32)

entity jtag_datalogger is
  generic (
    G_JTAG_ID_WIDTH   : integer                        := 5;
    G_JTAG_DEV_ID     : natural range 0 to (2**5)-1     := 16;   -- system_ids.yml
    G_JTAG_PINS       : natural range 4 to 4            := 4;     -- TCK,TMS,TDI,TDO
    G_TIMESTAMP_WIDTH : natural range 16 to 32          := 16;
    G_CONFIG_WIDTH    : integer                        := 16;
    G_ERROR_WIDTH     : integer                        := 2;
    G_FIFO_DEPTH_LOG2 : integer                        := 4       -- 16-deep msg FIFO
    );
  port (
    CLK          : in  std_logic;
    RST          : in  std_logic;
    -- JTAG_PINS: [0]=TCK [1]=TMS [2]=TDI [3]=TDO (observed, never driven)
    JTAG_PINS    : in  std_logic_vector(G_JTAG_PINS-1 downto 0);
    CONFIG       : in  std_logic_vector(G_CONFIG_WIDTH-1 downto 0);
    TIMESTAMP    : in  std_logic_vector(G_TIMESTAMP_WIDTH-1 downto 0);
    JTAG_MSG_RDY : in  std_logic;
    JTAG_MSG_OUT : out std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0) := (others => '0');
    JTAG_MSG_VLD : out std_logic;
    JTAG_ERRORS  : out std_logic_vector(G_ERROR_WIDTH-1 downto 0)
    );
end entity jtag_datalogger;

architecture rtl of jtag_datalogger is

  -- ── Message format (32-bit): [31:27]=DevId [26:24]=Type [23:8]=Ts [7:0]=Payload
  constant C_TYPE_TDI      : std_logic_vector(2 downto 0) := "001";
  constant C_TYPE_TDO      : std_logic_vector(2 downto 0) := "010";
  constant C_TYPE_TAP_STATE : std_logic_vector(2 downto 0) := "011";  -- DS-T3.16 verbose_tap
  constant C_TYPE_EVENT    : std_logic_vector(2 downto 0) := "100";

  -- Event codes (jtag_datalogger_protocol.yml constants.events)
  constant C_EV_DISABLED  : std_logic_vector(7 downto 0) := x"00";
  constant C_EV_ENABLED   : std_logic_vector(7 downto 0) := x"03";
  constant C_EV_TAP_RESET  : std_logic_vector(7 downto 0) := x"0C";
  constant C_EV_IR_BEGIN   : std_logic_vector(7 downto 0) := x"10";
  constant C_EV_IR_END     : std_logic_vector(7 downto 0) := x"20";   -- or valid_bits
  constant C_EV_DR_BEGIN   : std_logic_vector(7 downto 0) := x"30";
  constant C_EV_DR_END     : std_logic_vector(7 downto 0) := x"40";   -- or valid_bits
  -- DS-T3.47: lifecycle event code for the new enable value.
  function EvCode(e : std_logic) return std_logic_vector is
  begin
    if e = '1' then return C_EV_ENABLED; else return C_EV_DISABLED; end if;
  end function;

  constant C_FIFO_DEPTH : integer := 2**G_FIFO_DEPTH_LOG2;

  -- ── 16-state IEEE-1149.1 TAP FSM (encoding matches the protocol spec) ──────
  type t_state is (
    S_TEST_LOGIC_RESET, S_RUN_TEST_IDLE,
    S_SELECT_DR_SCAN, S_CAPTURE_DR, S_SHIFT_DR, S_EXIT1_DR, S_PAUSE_DR, S_EXIT2_DR, S_UPDATE_DR,
    S_SELECT_IR_SCAN, S_CAPTURE_IR, S_SHIFT_IR, S_EXIT1_IR, S_PAUSE_IR, S_EXIT2_IR, S_UPDATE_IR);

  function TapNext(S : t_state; Tms : std_logic) return t_state is
  begin
    case S is
      when S_TEST_LOGIC_RESET => if Tms = '1' then return S_TEST_LOGIC_RESET; else return S_RUN_TEST_IDLE; end if;
      when S_RUN_TEST_IDLE    => if Tms = '1' then return S_SELECT_DR_SCAN;   else return S_RUN_TEST_IDLE; end if;
      when S_SELECT_DR_SCAN   => if Tms = '1' then return S_SELECT_IR_SCAN;   else return S_CAPTURE_DR;    end if;
      when S_CAPTURE_DR       => if Tms = '1' then return S_EXIT1_DR;         else return S_SHIFT_DR;      end if;
      when S_SHIFT_DR         => if Tms = '1' then return S_EXIT1_DR;         else return S_SHIFT_DR;      end if;
      when S_EXIT1_DR         => if Tms = '1' then return S_UPDATE_DR;        else return S_PAUSE_DR;      end if;
      when S_PAUSE_DR         => if Tms = '1' then return S_EXIT2_DR;         else return S_PAUSE_DR;      end if;
      when S_EXIT2_DR         => if Tms = '1' then return S_UPDATE_DR;        else return S_SHIFT_DR;      end if;
      when S_UPDATE_DR        => if Tms = '1' then return S_SELECT_DR_SCAN;   else return S_RUN_TEST_IDLE; end if;
      when S_SELECT_IR_SCAN   => if Tms = '1' then return S_TEST_LOGIC_RESET; else return S_CAPTURE_IR;    end if;
      when S_CAPTURE_IR       => if Tms = '1' then return S_EXIT1_IR;         else return S_SHIFT_IR;      end if;
      when S_SHIFT_IR         => if Tms = '1' then return S_EXIT1_IR;         else return S_SHIFT_IR;      end if;
      when S_EXIT1_IR         => if Tms = '1' then return S_UPDATE_IR;        else return S_PAUSE_IR;      end if;
      when S_PAUSE_IR         => if Tms = '1' then return S_EXIT2_IR;         else return S_PAUSE_IR;      end if;
      when S_EXIT2_IR         => if Tms = '1' then return S_UPDATE_IR;        else return S_SHIFT_IR;      end if;
      when S_UPDATE_IR        => if Tms = '1' then return S_SELECT_DR_SCAN;   else return S_RUN_TEST_IDLE; end if;
      when others             => return S_TEST_LOGIC_RESET;
    end case;
  end function;

  -- Assemble a 32-bit datalogger message.
  function MkMsg(MType : std_logic_vector(2 downto 0);
                 Ts    : std_logic_vector(G_TIMESTAMP_WIDTH-1 downto 0);
                 Pl    : std_logic_vector(7 downto 0)) return std_logic_vector is
  begin
    return std_logic_vector(to_unsigned(G_JTAG_DEV_ID, 5)) & MType & Ts(15 downto 0) & Pl;
  end function;

  -- Up to FIVE messages can be produced in one cycle: an ENABLED/DISABLED event for an
  -- enable change seen in that cycle, then up to four from a TAP edge (partial TDI,
  -- partial TDO, end-event and, in verbose_tap mode, a tap_state). DS-T3.47/DS-T3.50:
  -- they are appended to an 8-entry staging queue in every cycle, and one queued
  -- message is pushed to the FIFO per cycle, so TAP processing never waits for the
  -- push. With TCK at or below CLK/4 and enable changes at least two cycles apart the
  -- queue holds at most 5 messages (FDD, Staging queue); a message that finds the
  -- queue full is counted in JTAG_ERRORS.
  constant C_STG_DEPTH : integer := 8;
  type t_stage_array is array (0 to 4) of std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0);
  type t_stage_ring  is array (0 to C_STG_DEPTH-1) of std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0);
  type t_msg_ram     is array (0 to C_FIFO_DEPTH-1) of std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0);

  -- ── Register record (ESA two-process) ─────────────────────────────────────
  type t_reg is record
    TckM, TckS, TckQ : std_logic;                 -- TCK sync + delayed (edge detect)
    TmsM, TmsS       : std_logic;
    TdiM, TdiS       : std_logic;
    TdoM, TdoS       : std_logic;
    EnableQ          : std_logic;                 -- delayed enable (lifecycle edge)
    Tap              : t_state;
    TdiAcc, TdoAcc   : std_logic_vector(7 downto 0);
    BitCnt           : unsigned(3 downto 0);       -- 0..7
    Stg              : t_stage_ring;              -- staging queue (ring)
    StgWr, StgRd     : unsigned(2 downto 0);      -- ring write / read index
    StgCnt           : unsigned(3 downto 0);      -- 0..8 messages queued
    WrPtr, RdPtr     : unsigned(G_FIFO_DEPTH_LOG2 downto 0);
    OverflowCnt      : unsigned(G_ERROR_WIDTH-1 downto 0);
  end record;

  constant C_REG_INIT : t_reg := (
    TckM => '0', TckS => '0', TckQ => '0', TmsM => '0', TmsS => '0',
    TdiM => '0', TdiS => '0', TdoM => '0', TdoS => '0', EnableQ => '0',
    Tap => S_TEST_LOGIC_RESET, TdiAcc => (others => '0'), TdoAcc => (others => '0'),
    BitCnt => (others => '0'), Stg => (others => (others => '0')),
    StgWr => (others => '0'), StgRd => (others => '0'), StgCnt => (others => '0'),
    WrPtr => (others => '0'), RdPtr => (others => '0'), OverflowCnt => (others => '0'));

  signal reg_r, reg_n         : t_reg;
  signal msgRam_r              : t_msg_ram;
  signal ramWe            : std_logic;
  signal ramWrAddr        : unsigned(G_FIFO_DEPTH_LOG2-1 downto 0);
  signal ramWrData        : std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0);
  signal configEnable     : std_logic;
  signal verboseTap       : std_logic;   -- CONFIG bit[2] (jtag_config.verbose_tap), DS-T3.16
  signal deviceLoadConfig : std_logic_vector(G_CONFIG_WIDTH-G_JTAG_ID_WIDTH-1 downto 0);
  signal fifoFull, fifoEmpty : std_logic;

begin

  -- ── config_control: latch the per-device enable from the CONFIG broadcast ──
  i_config_control : entity tich.config_control
    generic map (
      G_DEV_ID       => G_JTAG_DEV_ID,
      G_CONFIG_WIDTH => G_CONFIG_WIDTH)
    port map (
      CLK        => CLK,
      RST        => RST,
      CONFIG     => CONFIG,
      CONFIG_OUT => deviceLoadConfig,
      CAPTURE_RST  => open);  -- DS-T2.31: per-datalogger reset not yet adopted here
  configEnable <= deviceLoadConfig(0);
  verboseTap   <= deviceLoadConfig(2);   -- [15:11]=id stripped by config_control; [2]=verbose_tap

  fifoFull  <= '1' when (reg_r.WrPtr(G_FIFO_DEPTH_LOG2-1 downto 0) = reg_r.RdPtr(G_FIFO_DEPTH_LOG2-1 downto 0))
                        and (reg_r.WrPtr(G_FIFO_DEPTH_LOG2) /= reg_r.RdPtr(G_FIFO_DEPTH_LOG2)) else '0';
  fifoEmpty <= '1' when reg_r.WrPtr = reg_r.RdPtr else '0';

  -----------------------------------------------------------------------------
  -- pr_comb: input sync, TAP FSM advance, IR/DR shift capture + message staging,
  -- staging->FIFO push, and the read-side handshake. All next-state in V.
  -----------------------------------------------------------------------------
  pr_comb : process(all)
    variable V       : t_reg;
    variable N       : integer range 0 to 5;
    variable Parts   : t_stage_array;
    variable Bc      : unsigned(3 downto 0);
    variable AccI    : std_logic_vector(7 downto 0);
    variable AccO    : std_logic_vector(7 downto 0);
    variable Full    : boolean;
    variable TckRise : std_logic;
    variable TapN    : t_state;
    variable Cnt     : unsigned(3 downto 0);
    variable Wr      : unsigned(2 downto 0);
  begin
    V := reg_r;

    -- 2-FF input synchronisers + TCK delayed copy for edge detect
    V.TckM := JTAG_PINS(0); V.TckS := reg_r.TckM; V.TckQ := reg_r.TckS;
    V.TmsM := JTAG_PINS(1); V.TmsS := reg_r.TmsM;
    V.TdiM := JTAG_PINS(2); V.TdiS := reg_r.TdiM;
    V.TdoM := JTAG_PINS(3); V.TdoS := reg_r.TdoM;
    if reg_r.TckS = '1' and reg_r.TckQ = '0' then TckRise := '1'; else TckRise := '0'; end if;

    V.EnableQ := configEnable;

    -- default RAM write controls
    ramWe     <= '0';
    ramWrAddr <= reg_r.WrPtr(G_FIFO_DEPTH_LOG2-1 downto 0);
    ramWrData <= reg_r.Stg(to_integer(reg_r.StgRd));

    -- PUSH: one queued message per cycle into the FIFO
    Cnt := reg_r.StgCnt;
    if reg_r.StgCnt /= 0 then
      if fifoFull = '0' then
        ramWe  <= '1';
        V.WrPtr := reg_r.WrPtr + 1;
      elsif V.OverflowCnt /= (V.OverflowCnt'range => '1') then
        V.OverflowCnt := V.OverflowCnt + 1;
      end if;
      V.StgRd := reg_r.StgRd + 1;
      Cnt     := reg_r.StgCnt - 1;
    end if;

    -- CAPTURE: every cycle, independent of the push (DS-T3.47, DS-T3.50)
    N := 0; Parts := (others => (others => '0'));
    Bc := reg_r.BitCnt; AccI := reg_r.TdiAcc; AccO := reg_r.TdoAcc; Full := false;

    -- an enable change is reported in the cycle it is seen, with that cycle's TIMESTAMP
    if configEnable /= reg_r.EnableQ then
      Parts(0) := MkMsg(C_TYPE_EVENT, TIMESTAMP, EvCode(configEnable)); N := 1;
    end if;

    if configEnable = '1' and TckRise = '1' then
      TapN := TapNext(reg_r.Tap, reg_r.TmsS);

      -- 1) shift capture in the SHIFT states (LSB-first, right-shift)
      if reg_r.Tap = S_SHIFT_DR or reg_r.Tap = S_SHIFT_IR then
        AccI := reg_r.TdiS & AccI(7 downto 1);
        AccO := reg_r.TdoS & AccO(7 downto 1);
        if Bc = 7 then
          Parts(N)     := MkMsg(C_TYPE_TDI, TIMESTAMP, AccI);   -- after an event, if any
          Parts(N + 1) := MkMsg(C_TYPE_TDO, TIMESTAMP, AccO);
          N := N + 2; Bc := (others => '0'); Full := true;
        else
          Bc := Bc + 1;
        end if;
      end if;

      -- 2) edge-triggered TAP events
      if TapN = S_SHIFT_IR and reg_r.Tap = S_CAPTURE_IR then
        Parts(N) := MkMsg(C_TYPE_EVENT, TIMESTAMP, C_EV_IR_BEGIN); N := N + 1; Bc := (others => '0');
      elsif reg_r.Tap = S_SHIFT_IR and TapN = S_EXIT1_IR then
        if (not Full) and Bc /= 0 then
          Parts(N) := MkMsg(C_TYPE_TDI, TIMESTAMP, AccI); N := N + 1;
          Parts(N) := MkMsg(C_TYPE_TDO, TIMESTAMP, AccO); N := N + 1;
        end if;
        Parts(N) := MkMsg(C_TYPE_EVENT, TIMESTAMP, C_EV_IR_END or std_logic_vector(resize(Bc, 8)));
        N := N + 1; Bc := (others => '0');
      elsif TapN = S_SHIFT_DR and reg_r.Tap = S_CAPTURE_DR then
        Parts(N) := MkMsg(C_TYPE_EVENT, TIMESTAMP, C_EV_DR_BEGIN); N := N + 1; Bc := (others => '0');
      elsif reg_r.Tap = S_SHIFT_DR and TapN = S_EXIT1_DR then
        if (not Full) and Bc /= 0 then
          Parts(N) := MkMsg(C_TYPE_TDI, TIMESTAMP, AccI); N := N + 1;
          Parts(N) := MkMsg(C_TYPE_TDO, TIMESTAMP, AccO); N := N + 1;
        end if;
        Parts(N) := MkMsg(C_TYPE_EVENT, TIMESTAMP, C_EV_DR_END or std_logic_vector(resize(Bc, 8)));
        N := N + 1; Bc := (others => '0');
      elsif TapN = S_TEST_LOGIC_RESET and reg_r.Tap /= S_TEST_LOGIC_RESET then
        Parts(N) := MkMsg(C_TYPE_EVENT, TIMESTAMP, C_EV_TAP_RESET); N := N + 1;
      end if;

      -- DS-T3.16: verbose_tap — emit a tap_state message on every FSM
      -- transition (not self-loops). Payload[3:0] = the 4-bit code of the
      -- state just entered; t_state'pos matches the yml tap_states ordering
      -- (test_logic_reset=0x0 .. update_ir=0xF). May be the 4th TAP message this
      -- edge (after TDI+TDO+end), the 5th message of the cycle after an event.
      if verboseTap = '1' and TapN /= reg_r.Tap then
        Parts(N) := MkMsg(C_TYPE_TAP_STATE, TIMESTAMP,
                          x"0" & std_logic_vector(to_unsigned(t_state'pos(TapN), 4)));
        N := N + 1;
      end if;

      V.Tap := TapN;
    end if;

    V.BitCnt := Bc; V.TdiAcc := AccI; V.TdoAcc := AccO;

    -- APPEND this cycle's messages in order; a message that finds the queue full is
    -- counted in JTAG_ERRORS (saturating), never dropped silently.
    Wr := reg_r.StgWr;
    for i in 0 to 4 loop
      if i < N then
        if Cnt /= C_STG_DEPTH then
          V.Stg(to_integer(Wr)) := Parts(i);
          Wr  := Wr + 1;
          Cnt := Cnt + 1;
        elsif V.OverflowCnt /= (V.OverflowCnt'range => '1') then
          V.OverflowCnt := V.OverflowCnt + 1;
        end if;
      end if;
    end loop;
    V.StgWr := Wr; V.StgCnt := Cnt;

    -- read-side handshake
    if fifoEmpty = '0' and JTAG_MSG_RDY = '1' then
      V.RdPtr := reg_r.RdPtr + 1;
    end if;

    reg_n <= V;
  end process pr_comb;

  -----------------------------------------------------------------------------
  -- pr_seq: register the record (synchronous reset) + the inferred message RAM.
  -----------------------------------------------------------------------------
  pr_seq : process(CLK)
  begin
    if rising_edge(CLK) then
      if RST = '1' then
        reg_r <= C_REG_INIT;
      else
        reg_r <= reg_n;
      end if;
      if ramWe = '1' then
        msgRam_r(to_integer(ramWrAddr)) <= ramWrData;
      end if;
    end if;
  end process pr_seq;

  -- ── Outputs ────────────────────────────────────────────────────────────────
  JTAG_MSG_OUT <= msgRam_r(to_integer(reg_r.RdPtr(G_FIFO_DEPTH_LOG2-1 downto 0)));
  JTAG_MSG_VLD <= not fifoEmpty;
  JTAG_ERRORS  <= std_logic_vector(reg_r.OverflowCnt);

end architecture rtl;
