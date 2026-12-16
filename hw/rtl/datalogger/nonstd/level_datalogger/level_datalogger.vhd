-- rr unknown-llm (AI-generated)
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-------------------------------------------------------------------------------
-- Title      : level_datalogger
-- Project    : datalogger
-------------------------------------------------------------------------------
-- File       : level_datalogger.vhd
-- Author     : Daniel  <djmazure@routertl.com>
-- Company    :
-- Created    : 2025-06-10
-- Last update: 2025-06-10
-- Platform   :
-- Standard   : VHDL-2008
-------------------------------------------------------------------------------
-- Description: Level Datalogger. Creates a datalogger message when the injector pins
--              are toggled. The message contains the timestamp, the pin state
-------------------------------------------------------------------------------
-- Copyright (c) 2025 RouteRTL
-------------------------------------------------------------------------------
-- Revisions  :
-- Date        Version  Author  Description
-- 2025-02-11  1.0      dmazure Created
-------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;
use ieee.std_logic_misc.all;

library tich;
use tich.datalogger_pkg.all;

entity level_datalogger is
    generic (
      G_LEVEL_ID_WIDTH  : integer                                    := 5;
      G_LEVEL_DEV_ID    : natural range 0 to (2**G_LEVEL_ID_WIDTH)-1 := 24;
      G_TIMESTAMP_WIDTH : natural range 16 to 32                     := 16;
      G_CONFIG_WIDTH    : integer                                    := 16;
      G_ERROR_WIDTH     : integer                                    := 2;
      G_SIM_EN          : integer                                    := 0; -- 1 for simulation, 0 for synthesis
      G_ILA_EN          : integer                                    := 1
      );
    port (
      CLK         : in  std_logic;
      RST         : in  std_logic;
      LEVEL_PINS  : in  std_logic_vector(C_LEVEL_INJ_PINS-1 downto 0);
      CONFIG      : in  std_logic_vector(G_CONFIG_WIDTH-1 downto 0);
      TIMESTAMP   : in  std_logic_vector(G_TIMESTAMP_WIDTH-1 downto 0);
      LEVEL_MSG_RDY : in  std_logic;
      -- LEVEL
      LEVEL_MSG_OUT : out std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0) := (others => '0');
      LEVEL_MSG_VLD : out std_logic;
      --
      LEVEL_ERRORS : out std_logic_vector(G_ERROR_WIDTH-1 downto 0)
      );
end entity level_datalogger;


architecture rtl of level_datalogger is

  constant C_MSG_INJ_CODE         : std_logic_vector(2 downto 0) := "000";
  constant C_TIMESTAMP_SLICE_HIGH : integer := 16;

  signal deviceLoadConfig : std_logic_vector(G_CONFIG_WIDTH-G_LEVEL_ID_WIDTH-1 downto 0);
  signal configEnable     : std_logic;
  -- DS-P3.90 Phase 2: per-datalogger reset (global RST OR this device disabled).
  signal dataloggerRst       : std_logic;

  signal levelPins_r : std_logic_vector(C_LEVEL_INJ_PINS-1 downto 0) := (others => '0');
  signal msgVld_r    : std_logic := '0';
  signal msg         : std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0);
  -- not a register, but there are some bits that might not be used thus need to be initialized
  signal msgOut      : std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0) := (others => '0');
  signal pinChange_r : std_logic := '0';
  -- DS-T3.11: the (timestamp, pins) tuple latched at the CHANGE instant, so the
  -- frame reports WHEN the level changed — not when the arbiter finally accepted
  -- it. Reading TIMESTAMP/LEVEL_PINS combinationally at the (RDY-stallable)
  -- delivery lagged the real change by the whole backpressure window.
  signal tsCaptured_r   : std_logic_vector(C_TIMESTAMP_SLICE_HIGH-1 downto 0) := (others => '0');
  signal pinsCaptured_r : std_logic_vector(C_LEVEL_INJ_PINS-1 downto 0) := (others => '0');
  -- DS-T3.45 (LEVEL-REQ-11): a two-entry change queue. Slot 0 is the oldest pending
  -- change (pinChange_r, tsCaptured_r, pinsCaptured_r), slot 1 the next one. The frame
  -- on LEVEL_MSG_OUT has its own registers, loaded from slot 0 on the edge that raises
  -- msgVld_r, so a change seen on that edge has a free slot and keeps its own values.
  signal nextChange_r : std_logic := '0';
  signal tsNext_r     : std_logic_vector(C_TIMESTAMP_SLICE_HIGH-1 downto 0) := (others => '0');
  signal pinsNext_r   : std_logic_vector(C_LEVEL_INJ_PINS-1 downto 0) := (others => '0');
  signal tsFrame_r    : std_logic_vector(C_TIMESTAMP_SLICE_HIGH-1 downto 0) := (others => '0');
  signal pinsFrame_r  : std_logic_vector(C_LEVEL_INJ_PINS-1 downto 0) := (others => '0');
  signal coalesced_r  : std_logic := '0';   -- LEVEL_ERRORS(0): a change was coalesced

  -- DS-P3.90 Phase 1: uniform symmetric ENABLED/DISABLED lifecycle frames.
  constant C_LEVEL_EVENT_TYPE     : std_logic_vector(2 downto 0) := "100";
  constant C_LEVEL_EVENT_ENABLED  : std_logic_vector(7 downto 0) := x"03";
  constant C_LEVEL_EVENT_DISABLED : std_logic_vector(7 downto 0) := x"00";
  signal lifecycleMsg : std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0);
  signal lifecycleVld : std_logic;

begin

    assert C_DATALOGGER_MSG_WIDTH - G_LEVEL_ID_WIDTH - C_TIMESTAMP_SLICE_HIGH - C_MSG_INJ_CODE'length
           >= C_LEVEL_INJ_PINS;

    GEN_INFO: if G_SIM_EN = 1 generate
      assert false report "Level Datalogger: Simulation mode enabled" severity note;
      assert false report "Level Datalogger: Device ID: " & integer'image(G_LEVEL_DEV_ID) severity note;
      assert false report "Level Datalogger: Config Width: " & integer'image(G_CONFIG_WIDTH) severity note;
      assert false report "Level Datalogger: Timestamp Width: " & integer'image(G_TIMESTAMP_WIDTH) severity note;
    end generate GEN_INFO;

  -- Register the configuration values
  i_config_control : entity tich.config_control
  generic map (
    G_DEV_ID_WIDTH => G_LEVEL_ID_WIDTH,
    G_DEV_ID       => G_LEVEL_DEV_ID,
    G_CONFIG_WIDTH => G_CONFIG_WIDTH
    )
  port map (
    CLK        => CLK,
    RST        => RST,
    CONFIG     => CONFIG,
    CONFIG_OUT => deviceLoadConfig,
      CAPTURE_RST  => dataloggerRst  -- DS-P3.90 Phase 2: resets the decode regs on disable
    );

    --
    configEnable <= deviceLoadConfig(0);

    -- DS-P3.90 Phase 1: uniform ENABLED/DISABLED lifecycle, in the always-on
    -- (global RST) domain so it survives a future per-datalogger CAPTURE_RST (H.96).
    i_lifecycle : entity tich.datalogger_lifecycle
      generic map (
        G_DEV_ID        => G_LEVEL_DEV_ID,
        G_DEV_ID_WIDTH  => G_LEVEL_ID_WIDTH,
        G_TYPE          => C_LEVEL_EVENT_TYPE,
        G_TS_WIDTH      => C_TIMESTAMP_SLICE_HIGH,
        G_CODE_ENABLED  => C_LEVEL_EVENT_ENABLED,
        G_CODE_DISABLED => C_LEVEL_EVENT_DISABLED
        )
      port map (
        CLK       => CLK,
        RST       => RST,
        CONFIG_EN => configEnable,
        TIMESTAMP => TIMESTAMP(C_TIMESTAMP_SLICE_HIGH-1 downto 0),
        MSG_OUT   => lifecycleMsg,
        MSG_VLD   => lifecycleVld
        );

    -- Main logic

    pr_capture: process(CLK)
      variable v0Vld, v1Vld : std_logic;
      variable v0Ts, v1Ts   : std_logic_vector(C_TIMESTAMP_SLICE_HIGH-1 downto 0);
      variable v0Pins, v1Pins : std_logic_vector(C_LEVEL_INJ_PINS-1 downto 0);
    begin
      if rising_edge(CLK) then
        if configEnable = '1' then
          v0Vld := pinChange_r;  v0Ts := tsCaptured_r; v0Pins := pinsCaptured_r;
          v1Vld := nextChange_r; v1Ts := tsNext_r;     v1Pins := pinsNext_r;
          -- Hand-over on an edge with LEVEL_MSG_RDY = '1' (a one-cycle grant from the
          -- arbiter): slot 0 goes to the frame registers and the queue shifts.
          if LEVEL_MSG_RDY = '1' then
            msgVld_r <= v0Vld;
            if v0Vld = '1' then
              tsFrame_r   <= v0Ts;
              pinsFrame_r <= v0Pins;
            end if;
            v0Vld := v1Vld; v0Ts := v1Ts; v0Pins := v1Pins;
            v1Vld := '0';
          end if;
          -- A change is any edge whose LEVEL_PINS differs from the previous sample
          -- (levelPins_r, 0 after reset or disable). DS-T3.11: it is queued with the
          -- TIMESTAMP and pins of this edge, the change instant.
          if LEVEL_PINS /= levelPins_r then
            if v0Vld = '0' then
              v0Vld := '1'; v0Ts := TIMESTAMP(C_TIMESTAMP_SLICE_HIGH-1 downto 0);
              v0Pins := LEVEL_PINS(C_LEVEL_INJ_PINS-1 downto 0);
            elsif v1Vld = '0' then
              v1Vld := '1'; v1Ts := TIMESTAMP(C_TIMESTAMP_SLICE_HIGH-1 downto 0);
              v1Pins := LEVEL_PINS(C_LEVEL_INJ_PINS-1 downto 0);
            else
              -- Both slots full (no hand-over on this edge): the newer pending change
              -- is replaced by this one, or dropped when this one returns to the older
              -- pending level (the net change after it is nil). Never silent.
              coalesced_r <= '1';
              if LEVEL_PINS(C_LEVEL_INJ_PINS-1 downto 0) = v0Pins then
                v1Vld := '0';
              else
                v1Ts := TIMESTAMP(C_TIMESTAMP_SLICE_HIGH-1 downto 0);
                v1Pins := LEVEL_PINS(C_LEVEL_INJ_PINS-1 downto 0);
              end if;
            end if;
          end if;
          levelPins_r    <= LEVEL_PINS;
          pinChange_r    <= v0Vld;  tsCaptured_r <= v0Ts; pinsCaptured_r <= v0Pins;
          nextChange_r   <= v1Vld;  tsNext_r     <= v1Ts; pinsNext_r     <= v1Pins;
        end if;
        -- DS-P3.90 Phase 2: per-datalogger reset. dataloggerRst = global RST OR this
        -- device disabled (config ENABLE=0), so ENABLE=0 flushes ALL decode
        -- state — the last sample, the queue, the frame, the output-valid and the
        -- coalesce flag — and a re-enable starts a clean capture (it re-emits the
        -- current level because levelPins_r is cleared). Lifecycle + config
        -- stay on global RST (H.96); only the decode regs take dataloggerRst.
        if dataloggerRst = '1' then
          levelPins_r    <= (others => '0');
          pinChange_r    <= '0';
          msgVld_r       <= '0';
          tsCaptured_r   <= (others => '0');  -- DS-T3.11
          pinsCaptured_r <= (others => '0');  -- DS-T3.11
          nextChange_r   <= '0';              -- DS-T3.45
          tsNext_r       <= (others => '0');
          pinsNext_r     <= (others => '0');
          tsFrame_r      <= (others => '0');
          pinsFrame_r    <= (others => '0');
          coalesced_r    <= '0';
        end if;
      end if;
    end process pr_capture;


    -- DS-T3.11: build the frame from the change-instant values, not live TIMESTAMP/LEVEL_PINS;
    -- DS-T3.45: from the frame registers, loaded from queue slot 0 at the hand-over.
    msg(C_DATALOGGER_MSG_WIDTH-1 downto C_LEVEL_INJ_PINS) <=
      std_logic_vector(to_unsigned(G_LEVEL_DEV_ID, G_LEVEL_ID_WIDTH)) & C_MSG_INJ_CODE & tsFrame_r;
    msg(C_LEVEL_INJ_PINS -1 downto 0)                  <= pinsFrame_r;

    -- Lifecycle frame (ENABLED/DISABLED) takes top priority over the level
    -- payload so an enable/disable marker is never masked (DS-P3.90 Phase 1).
    msgOut <= lifecycleMsg when lifecycleVld = '1' else
              msg          when msgVld_r = '1' else
              (others => '0');

    LEVEL_MSG_OUT <= msgOut;
    LEVEL_MSG_VLD <= lifecycleVld or msgVld_r;

    -- LEVEL_ERRORS(0): a change was coalesced under backpressure (LEVEL-REQ-11);
    -- cleared by reset or disable. Other bits are unused.
    LEVEL_ERRORS <= (0 => coalesced_r, others => '0');


end architecture rtl;