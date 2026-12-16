-------------------------------------------------------------------------------
-- Title      : Datalogger Gather (Auto-Generated)
-- Project    : Zybo Z7-20
-------------------------------------------------------------------------------
-- File       : datalogger_gather.vhd
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-- Generated  : tools/datalogger-builder/datalogger_gather_gen.py
-- Generator  : datalogger_gather_gen.py
-------------------------------------------------------------------------------
-- Description: Auto-generated datalogger aggregation module.
--              Instantiates protocol dataloggers and feeds the single-tier
--              burst arbiter chain (D.4 — stream tier collapsed; the
--              downstream zs_msg_framer is the single stamping authority).
-- DO NOT EDIT MANUALLY - Regenerate from datalogger_config.yml
-------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.std_logic_misc.all;
library tich;
use tich.datalogger_config_pkg.all;
use tich.datalogger_pkg.all;
use tich.datalogger_records_pkg.all;
use tich.arbiter_pkg.all;
use tich.axi_pkg.all;
use tich.system_regbank_pkg.all;
use tich.zs_msg_pkg.all;        -- DS-P3.29: severity / domain constants + make_msg_type

entity datalogger_gather is
  generic(
    G_SYS_CLK : natural := 100_000_000
    );
  port(
    RST                   : in  std_logic;
    CLK                   : in  std_logic;
    CAPTURE_PINS            : in  std_logic_vector(C_NUM_DATALOGGER_PINS-1 downto 0);
    CONFIG                : in  std_logic_vector(C_DATALOGGER_CONFIG_WIDTH-1 downto 0);
    TIMESTAMP             : in  std_logic_vector(C_TIMESTAMP_WIDTH-1 downto 0);
    -- Burst output stream (DS-P3.29: per-source metadata threaded
    -- through the chain). DOUT_PAYLOAD is the original 32-bit
    -- datalogger message; DOUT_DATALOGGER_ID is the 5-bit device_id
    -- (extracted from payload[31:27]) zero-extended to 8 bits;
    -- DOUT_MSG_TYPE is (severity[15:12] | domain[11:8] |
    -- event_id[7:0]) — severity = INFO, domain per protocol, event_id
    -- from payload[26:24].
    DOUT_PAYLOAD    : out std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0);
    DOUT_DATALOGGER_ID : out std_logic_vector(7 downto 0);
    DOUT_MSG_TYPE   : out std_logic_vector(15 downto 0);
    DOUT_VALID      : out std_logic;
    DOUT_REQ             : in  std_logic;
    FIFO_CSR        : out t_fifo_csr := C_INIT_FIFO_CSR;
    -- Per-protocol telemetry counters (DS-P3.26). One slot per active
    -- protocol, indexed by the sorted-name C_PROTO_IDX_<NAME> constants
    -- from datalogger_config_pkg. Each slot carries:
    --   .pkt_cnt — accepted-handshake count summed across instances
    --   .err_cnt — cycles-with-error count summed across instances
    PROTO_COUNTERS        : out t_proto_counter_array(0 to C_NUM_PROTO_COUNTERS-1)
                              := (others => C_INIT_PROTO_COUNTER);
    -- DS-T3.18: per-EDGE-instance running loss counters — one 32-bit slot per
    -- edge datalogger, channel k in bits [(k+1)*32-1 : k*32]. Fed into the per-
    -- channel error_event_bank in deepskopion_top so in-band loss frames carry
    -- the overflowing channel's datalogger_id (wave_stream loss kind v0.11).
    EDGE_ERR_CNTS         : out std_logic_vector(C_EDGE_DATALOGGERS*32-1 downto 0)
                              := (others => '0');
    -- DS-P3.117: per-EDGE-instance max-frequency taps. EDGE_MAX_IVALS carries the
    -- latched smallest validated edge-to-edge interval (CLK ticks) per channel,
    -- channel k in bits [(k+1)*C_EDGE_MAXFREQ_WIDTH-1 : k*C_EDGE_MAXFREQ_WIDTH]
    -- (all-ones = no edge yet / re-armed). EDGE_MAX_NEW pulses one CLK on the
    -- channel that just latched a new (smaller) min. Fed into the per-channel
    -- maxfreq_event_bank in deepskopion_top → in-band EVT_EDGE_MAXFREQ frames.
    EDGE_MAX_IVALS        : out std_logic_vector(C_EDGE_DATALOGGERS*C_EDGE_MAXFREQ_WIDTH-1 downto 0)
                              := (others => '1');
    EDGE_MAX_NEW          : out std_logic_vector(C_EDGE_DATALOGGERS-1 downto 0)
                              := (others => '0')
    );
end entity datalogger_gather;

architecture rtl of datalogger_gather is

  -----------------------------------------------------------------------------
  -- Constants
  -----------------------------------------------------------------------------
  -- DS-P3.29: tagged-message width carried through the arbiter chain.
  --   bits [55:24] — payload (C_INPUT_WIDTH = 32, the original datalogger
  --                  message word)
  --   bits [23:16] — datalogger_id (8 bits — 5 bits of device_id zero-
  --                  extended into the top of the byte for room to grow)
  --   bits [15: 0] — msg_type (severity | domain | event_id)
  -- See deepskopion D.4 + DS-P3.29 + zs_msg_pkg.
  constant C_DATALOGGER_ID_FIELD_WIDTH : integer := 8;
  constant C_MSG_TYPE_FIELD_WIDTH   : integer := 16;
  constant C_TAGGED_WIDTH : integer := C_INPUT_WIDTH
                                     + C_DATALOGGER_ID_FIELD_WIDTH
                                     + C_MSG_TYPE_FIELD_WIDTH;

  -----------------------------------------------------------------------------
  -- Types
  -----------------------------------------------------------------------------
  type t_array_of_msgs is array (natural range <>) of std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0);
  type t_array_of_errors is array (natural range <>) of std_logic_vector(C_ERROR_WIDTH-1 downto 0);

  -----------------------------------------------------------------------------
  -- Signals
  -----------------------------------------------------------------------------
  -- Top-layer burst arbiter wiring at the tagged-tuple width (DS-P3.29).
  signal epArbiterDataFlat  : std_logic_vector(C_NUM_ARB_INPUTS*C_TAGGED_WIDTH - 1 downto 0) := (others => '0');
  signal epArbiterValidFlat : std_logic_vector(C_NUM_ARB_INPUTS - 1 downto 0) := (others => '0');
  signal epDoutData         : std_logic_vector(C_TAGGED_WIDTH - 1 downto 0) := (others => '0');
  signal epDoutValid        : std_logic := '0';
  signal arb2ndLayerFullIn    : std_logic_vector(0 to C_NUM_ARB_INPUTS-1) := (others => '0');

  -- DS-T2: FIFO_CSR.{level,empty,overflow,overflowCnt} were
  -- previously undriven. Wire them from the 2nd-layer burst arbiter
  -- so PS-side reads reflect runtime state instead of init values.
  -- (Lives in the generator template — a hand-edit on the generated
  -- file is reverted by the next `rr project run` regen; see DS-T10.)
  constant C_ARB_FIFO_DEPTH : integer := 9;
  constant C_ARB_FIFO_CNT_WIDTH : integer := C_ARB_FIFO_DEPTH + 1;
  signal arb2ndFifoCnt   : t_fifo_buffer_cnt(0 to C_NUM_ARB_INPUTS - 1)(C_ARB_FIFO_CNT_WIDTH - 1 downto 0)
                                  := (others => (others => '0'));
  signal arb2ndDoutEmpty : std_logic := '1';
  -- Overflow detection: a write attempt to a full per-input FIFO is
  -- a dropped word. One-cycle pulse OR'd across inputs.
  signal burstOverflowPulse : std_logic := '0';
  signal burstOverflowCnt_r : unsigned(C_FIFO_OVERFLOW_WIDTH - 1 downto 0)
                                := (others => '0');
  -- Sum of per-input FIFO occupancies, clamped to C_FIFO_LEVEL_WIDTH.
  signal burstLevelSum      : unsigned(C_FIFO_LEVEL_WIDTH - 1 downto 0)
                                := (others => '0');

  -- Per-protocol telemetry counters (DS-P3.26). Declared at architecture
  -- scope so the aggregation into PROTO_COUNTERS at the end of the file
  -- can reach them. Each is driven by exactly one process inside its
  -- protocol's `if C_X_DATALOGGERS > 0 generate` block; when a protocol
  -- block is disabled the corresponding signal stays at its init value
  -- (zero) — no driver conflict.
  signal edgePktCnt_r : unsigned(31 downto 0) := (others => '0');
  signal edgeErrCnt_r : unsigned(31 downto 0) := (others => '0');
  signal edgeDropCnt_r : unsigned(31 downto 0) := (others => '0');
  -- DS-T3.54: capture-FIFO entries the datalogger refused while FULL (protocols whose ports map {edge_ovf}).
  signal edgeOvfCnt_r : unsigned(31 downto 0) := (others => '0');
  -- DS-T3.18: per-EDGE-instance running loss counters. Arch scope so the EDGE
  -- block's pr_count_edge writes them and the EDGE_ERR_CNTS port reads them.
  type t_edge_err_cnt_array is array(0 to C_EDGE_DATALOGGERS-1) of unsigned(31 downto 0);
  signal edgeErrCntArr_r : t_edge_err_cnt_array := (others => (others => '0'));
  -- DS-P3.117: per-EDGE-instance max-frequency taps. Arch scope so the EDGE
  -- datalogger generate inside GEN_EDGE_BLOCK drives them and the EDGE_MAX_IVALS /
  -- EDGE_MAX_NEW ports read them (mirrors the edgeErrCntArr_r pattern).
  -- C_EDGE_MAXFREQ_WIDTH comes from datalogger_config_pkg (single source of truth;
  -- must match the edge_datalogger G_MAXFREQ_WIDTH and the maxfreq_event_bank
  -- G_IVAL_WIDTH in deepskopion_top).
  type t_edge_max_ival_array is array(0 to C_EDGE_DATALOGGERS-1)
       of std_logic_vector(C_EDGE_MAXFREQ_WIDTH-1 downto 0);
  signal edgeMaxIvalArr : t_edge_max_ival_array := (others => (others => '1'));
  signal edgeMaxNewArr  : std_logic_vector(0 to C_EDGE_DATALOGGERS-1) := (others => '0');

begin

  -----------------------------------------------------------------------------
  -- EDGE Block (Burst)
  -----------------------------------------------------------------------------
  GEN_EDGE_BLOCK : if C_EDGE_DATALOGGERS > 0 generate
    signal edgeMessages       : t_array_of_msgs(0 to C_EDGE_DATALOGGERS-1);
    signal edgeReq            : std_logic_vector(0 to C_EDGE_DATALOGGERS-1);
    signal edgeAck            : std_logic_vector(0 to C_EDGE_DATALOGGERS-1);
    signal edgeErrors         : t_array_of_errors(0 to C_EDGE_DATALOGGERS-1);
    -- Per-instance tagged tuple (payload + datalogger_id + msg_type),
    -- packed into the C_TAGGED_WIDTH bus the arbiter carries (DS-P3.29).
    signal edgeArbDataFlat  : std_logic_vector(C_EDGE_DATALOGGERS*C_TAGGED_WIDTH - 1 downto 0);
    signal edgeArbValidFlat : std_logic_vector(C_EDGE_DATALOGGERS - 1 downto 0);
    signal edgeArbDoutData  : std_logic_vector(C_TAGGED_WIDTH - 1 downto 0);
    signal edgeArbDoutValid : std_logic;
    signal edgeArbFullIn      : std_logic_vector(0 to C_EDGE_DATALOGGERS-1);
    signal edge2ndLayerReady  : std_logic;
  begin

    GEN_EDGE_DATALOGGERS : for i in 0 to C_EDGE_DATALOGGERS-1 generate
      signal mappedEDGE : std_logic_vector(C_EDGE_PINS-1 downto 0);
      -- DS-T2.84: the datalogger's lifecycle-frame flag and the event_id it selects.
      signal lifecycleEDGE : std_logic;
      -- DS-P2.16: the datalogger's Stream-RLE word flag.
      signal streamEDGE    : std_logic;
      signal evtIdEDGE     : std_logic_vector(7 downto 0);
    begin

      -- Pin Mapping + system-wide async input conditioning (DS-T3.5). Every
      -- captured line passes through a 2-FF synchroniser + glitch filter before
      -- it reaches the datalogger. The rejection window self-sizes from this
      -- protocol's max frequency (C_EDGE_MAX_FREQ_HZ) vs G_SYS_CLK:
      -- slow lines (UART/I2C) get real glitch rejection; fast lines (SPI/QSPI/
      -- JTAG clocks) floor the window at 2 — a pure synchroniser that never eats
      -- a real edge. Fixes the uart_datalogger auto-baud collapse on a spurious
      -- 1-clk EMIO edge, and hardens every other datalogger's CDC the same way.
      GEN_EDGE_PIN_MAP : for j in 0 to C_EDGE_PINS-1 generate
        i_cond : entity tich.glitch_filter
          generic map (
            G_CLK_HZ      => G_SYS_CLK,
            G_MAX_FREQ_HZ => C_EDGE_MAX_FREQ_HZ
          )
          port map (
            CLK     => CLK,
            RST     => RST,
            D_ASYNC => CAPTURE_PINS(C_EDGE_PIN_ARRAY(i)(j)),
            Q       => mappedEDGE(j)
          );
      end generate;

      -- Datalogger Instance
      i_edge_datalogger : entity tich.edge_datalogger
        generic map (
          G_ED_ID_WIDTH => C_DATALOGGER_ID_WIDTH,
          G_ED_DEV_ID => C_EDGE_IDS(i),
          G_TIMESTAMP_WIDTH => C_TIMESTAMP_WIDTH,
          G_CONFIG_WIDTH => C_DATALOGGER_CONFIG_WIDTH,
          G_ERROR_WIDTH => C_ERROR_WIDTH,
          G_MAXFREQ_WIDTH => 24,
          G_MAXFREQ_MIN_INTERVAL => 2
        )
        port map (
          CLK => CLK,
          RST => RST,
          EDGE_IN => mappedEDGE(0),
          CONFIG => CONFIG,
          TIMESTAMP => TIMESTAMP,
          ED_MSG_OUT => edgeMessages(i),
          ED_MSG_VLD => edgeReq(i),
          ED_MSG_RDY => edgeAck(i),
          ED_ERRORS => edgeErrors(i),
          ED_MAX_INTERVAL => edgeMaxIvalArr(i),
          ED_MAX_NEW => edgeMaxNewArr(i),
          ED_MSG_LIFECYCLE => lifecycleEDGE,
          ED_MSG_STREAM => streamEDGE
        );

      -- DS-P3.29 — pack the tagged tuple at source. Layout (high→low):
      --   [55:24] payload (the 32-bit datalogger message)
      --   [23:16] datalogger_id — 5-bit device_id from payload[31:27]
      --                        zero-extended to 8 bits
      --   [15: 0] msg_type   — make_msg_type(SEV_INFO,
      --                                       C_DOMAIN_EDGE,
      --                                       payload[26:24] zero-ext)
      -- DS-T2.84: a lifecycle frame is tagged C_ZS_EVT_EDGE_LIFECYCLE
      -- instead. Its payload[26:24] is indistinguishable from a data word, and
      -- the core routes on this event_id.
      -- DS-P2.16: a Stream-RLE word is tagged C_ZS_EVT_EDGE_RLE, for the
      -- same reason: its [26:24] is an RLE word type, not S/F/E.
      evtIdEDGE <= C_ZS_EVT_EDGE_LIFECYCLE when lifecycleEDGE = '1' else
                    C_ZS_EVT_EDGE_RLE       when streamEDGE    = '1' else
                    "00000" & edgeMessages(i)(26 downto 24);
      edgeArbDataFlat((i + 1) * C_TAGGED_WIDTH - 1 downto i * C_TAGGED_WIDTH) <=
        edgeMessages(i)
        & "000" & edgeMessages(i)(31 downto 27)
        & make_msg_type(C_ZS_SEV_INFO, C_DOMAIN_EDGE, evtIdEDGE);
      edgeArbValidFlat(i) <= edgeReq(i);
      edgeAck(i) <= not edgeArbFullIn(i);

    end generate GEN_EDGE_DATALOGGERS;

    -- Per-protocol telemetry accumulators (DS-P3.26 / DS-T2.22). pkt_cnt counts
    -- accepted handshakes (req && ack) summed across instances per cycle;
    -- err_cnt counts cycles where any instance asserts a non-zero errors bus;
    -- drop_cnt counts BACKPRESSURE cycles (req && !ack — the datalogger has a
    -- message but the arbiter FIFO is full), summed across instances. A
    -- climbing drop_cnt is the out-of-band signal that this protocol's gather
    -- path is backpressured and real-time fidelity is at risk (DS-T2.22; the
    -- deeper ring-full datalogger-input loss is tracked separately). Counters are
    -- 32-bit, free-running, wrap on overflow. PS reads them via the regbank's
    -- PKT_CNT / ERR_CNT / DROP_CNT_<PROTO> slots.
    pr_count_edge : process(CLK)
      variable v_pkt_events  : natural range 0 to C_EDGE_DATALOGGERS;
      variable v_err_events  : natural range 0 to C_EDGE_DATALOGGERS;
      variable v_drop_events : natural range 0 to C_EDGE_DATALOGGERS;
    begin
      if rising_edge(CLK) then
        if RST = '1' then
          edgePktCnt_r <= (others => '0');
          edgeErrCnt_r <= (others => '0');
          edgeDropCnt_r <= (others => '0');
          edgeErrCntArr_r <= (others => (others => '0'));
        else
          v_pkt_events  := 0;
          v_err_events  := 0;
          v_drop_events := 0;
          for i in 0 to C_EDGE_DATALOGGERS-1 loop
            if edgeReq(i) = '1' and edgeAck(i) = '1' then
              v_pkt_events := v_pkt_events + 1;
            end if;
            if edgeReq(i) = '1' and edgeAck(i) = '0' then
              v_drop_events := v_drop_events + 1;
            end if;
            if or_reduce(edgeErrors(i)) = '1' then
              v_err_events := v_err_events + 1;
            end if;
            -- DS-T3.18: per-instance loss tally — each channel counts its own
            -- error cycles so the in-band loss frame carries that channel's id.
            if or_reduce(edgeErrors(i)) = '1' then
              edgeErrCntArr_r(i) <= edgeErrCntArr_r(i) + 1;
            end if;
          end loop;
          edgePktCnt_r <= edgePktCnt_r + to_unsigned(v_pkt_events, 32);
          edgeErrCnt_r <= edgeErrCnt_r + to_unsigned(v_err_events, 32);
          edgeDropCnt_r <= edgeDropCnt_r + to_unsigned(v_drop_events, 32);
        end if;
      end if;
    end process pr_count_edge;

    -- 1st Layer Arbiter (if multiple instances). DS-P3.29: arbiter
    -- widened to C_TAGGED_WIDTH so the chain carries (payload,
    -- datalogger_id, msg_type) instead of bare 32-bit message.
    GEN_EDGE_ARB : if C_EDGE_DATALOGGERS > 1 generate
      i_edge_arbiter : entity tich.arbiter
        generic map (
          G_FIFO_DEPTH => 7,
          G_NUM_INPUTS => C_EDGE_DATALOGGERS,
          G_DATA_WIDTH => C_TAGGED_WIDTH
        )
        port map (
          CLK        => CLK,
          RST        => RST,
          DIN_DATA   => edgeArbDataFlat,
          DIN_VALID  => edgeArbValidFlat,
          DOUT_DATA  => edgeArbDoutData,
          DOUT_VALID => edgeArbDoutValid,
          DOUT_EMPTY => open,
          DOUT_FULL  => open,
          FULL       => edgeArbFullIn,
          READY      => edge2ndLayerReady
        );

      epArbiterDataFlat((C_ARB_EDGE_INDEX + 1) * C_TAGGED_WIDTH - 1
                        downto C_ARB_EDGE_INDEX * C_TAGGED_WIDTH)
        <= edgeArbDoutData;
      epArbiterValidFlat(C_ARB_EDGE_INDEX) <= edgeArbDoutValid;
      edge2ndLayerReady <= not arb2ndLayerFullIn(C_ARB_EDGE_INDEX);

    else generate
      -- Single-instance pass-through (no per-protocol arbiter). The
      -- single datalogger's tagged tuple goes straight into the top
      -- arbiter's input slot.
      epArbiterDataFlat((C_ARB_EDGE_INDEX + 1) * C_TAGGED_WIDTH - 1
                        downto C_ARB_EDGE_INDEX * C_TAGGED_WIDTH)
        <= edgeArbDataFlat(C_TAGGED_WIDTH - 1 downto 0);
      epArbiterValidFlat(C_ARB_EDGE_INDEX) <= edgeArbValidFlat(0);
      edgeArbFullIn(0) <= arb2ndLayerFullIn(C_ARB_EDGE_INDEX);
    end generate GEN_EDGE_ARB;

  end generate GEN_EDGE_BLOCK;

  -----------------------------------------------------------------------------
  -- 2nd-layer burst arbiter — single tier post-D.4. Gated behind a generate
  -- guard so an empty-burst config (C_NUM_ARB_INPUTS=0) doesn't instantiate the
  -- arbiter with a null-range input array (Vivado 2024.1 elaborator crash —
  -- see DS-P2.35).
  -----------------------------------------------------------------------------
  GEN_ARB : if C_NUM_ARB_INPUTS > 0 generate
    i_2nd_layer_burst_arbiter : entity tich.arbiter
      generic map (
        G_FIFO_DEPTH => C_ARB_FIFO_DEPTH,
        G_NUM_INPUTS => C_NUM_ARB_INPUTS,
        G_DATA_WIDTH => C_TAGGED_WIDTH
      )
      port map (
        CLK        => CLK,
        RST        => RST,
        DIN_DATA   => epArbiterDataFlat,
        DIN_VALID  => epArbiterValidFlat,
        DOUT_DATA  => epDoutData,
        DOUT_VALID => epDoutValid,
        DOUT_EMPTY => arb2ndDoutEmpty,
        DOUT_FULL  => open,
        EMPTY      => open,
        FULL       => arb2ndLayerFullIn,
        FIFO_CNT   => arb2ndFifoCnt,
        READY      => DOUT_REQ
      );

    -- DS-T2: overflow pulse — any input attempted a write while its
    -- per-input FIFO was full. The write is dropped by the arbiter
    -- (the input FIFO's wr_en is gated on `not full`). One cycle wide.
    burstOverflowPulse <= or_reduce(epArbiterValidFlat
                                      and arb2ndLayerFullIn);

    -- DS-T2: total occupancy across all per-input FIFOs, clamped to
    -- C_FIFO_LEVEL_WIDTH. C_NUM_ARB_INPUTS * 2^G_FIFO_DEPTH = 4 * 512 =
    -- 2048 max, fits comfortably in 16 bits.
    pr_sum_level : process(all)
      variable acc : unsigned(C_FIFO_LEVEL_WIDTH - 1 downto 0);
    begin
      acc := (others => '0');
      for i in 0 to C_NUM_ARB_INPUTS - 1 loop
        acc := acc + resize(arb2ndFifoCnt(i), C_FIFO_LEVEL_WIDTH);
      end loop;
      burstLevelSum <= acc;
    end process pr_sum_level;

    -- DS-T2: saturating overflow event counter. Increments on each
    -- overflow pulse; clamps at all-ones (no wraparound — drops are
    -- forever-visible to the PS once they occur).
    pr_overflow_cnt : process(CLK)
    begin
      if rising_edge(CLK) then
        if RST = '1' then
          burstOverflowCnt_r <= (others => '0');
        elsif burstOverflowPulse = '1'
              and burstOverflowCnt_r /= unsigned'(C_FIFO_OVERFLOW_WIDTH - 1 downto 0 => '1') then
          burstOverflowCnt_r <= burstOverflowCnt_r + 1;
        end if;
      end if;
    end process pr_overflow_cnt;
  end generate GEN_ARB;

  -----------------------------------------------------------------------------
  -- Outputs — DS-P3.29 splits the tagged tuple back into payload +
  -- datalogger_id + msg_type for the downstream framer.
  --   bits [55:24] payload  → DOUT_PAYLOAD
  --   bits [23:16] datalogger  → DOUT_DATALOGGER_ID
  --   bits [15: 0] msg_type → DOUT_MSG_TYPE
  -----------------------------------------------------------------------------
  DOUT_PAYLOAD    <= epDoutData(C_TAGGED_WIDTH - 1
                                              downto C_DATALOGGER_ID_FIELD_WIDTH
                                                    + C_MSG_TYPE_FIELD_WIDTH);
  DOUT_DATALOGGER_ID <= epDoutData(C_DATALOGGER_ID_FIELD_WIDTH
                                              + C_MSG_TYPE_FIELD_WIDTH - 1
                                              downto C_MSG_TYPE_FIELD_WIDTH);
  DOUT_MSG_TYPE   <= epDoutData(C_MSG_TYPE_FIELD_WIDTH - 1 downto 0);
  DOUT_VALID      <= epDoutValid;

  -- DS-T2: drive all CSR fields (previously only fifoStatus.full was wired).
  FIFO_CSR.fifoStatus.full     <= or_reduce(arb2ndLayerFullIn);
  FIFO_CSR.fifoStatus.empty    <= arb2ndDoutEmpty;
  FIFO_CSR.fifoStatus.overflow <= burstOverflowPulse;
  FIFO_CSR.level               <= std_logic_vector(burstLevelSum);
  FIFO_CSR.overflowCnt         <= std_logic_vector(burstOverflowCnt_r);

  -----------------------------------------------------------------------------
  -- Per-protocol counter aggregation (DS-P3.26)
  --
  -- Drives the PROTO_COUNTERS output array from the architecture-scope
  -- per-protocol counter signals. Index per protocol comes from the
  -- generator-emitted C_PROTO_IDX_<NAME> constants. Disabled protocols
  -- naturally read zero (their counter signal stays at init value
  -- because no process inside a `generate` drives it).
  -----------------------------------------------------------------------------
  PROTO_COUNTERS(C_PROTO_IDX_EDGE).pkt_cnt <= std_logic_vector(edgePktCnt_r);
  PROTO_COUNTERS(C_PROTO_IDX_EDGE).err_cnt <= std_logic_vector(edgeErrCnt_r);
  PROTO_COUNTERS(C_PROTO_IDX_EDGE).drop_cnt <= std_logic_vector(edgeDropCnt_r);
  PROTO_COUNTERS(C_PROTO_IDX_EDGE).ovf_cnt <= std_logic_vector(edgeOvfCnt_r);

  -- DS-T3.18: expose the per-EDGE-instance loss counters on EDGE_ERR_CNTS.
  GEN_EDGE_ERR_CNTS : for k in 0 to C_EDGE_DATALOGGERS-1 generate
    EDGE_ERR_CNTS((k+1)*32-1 downto k*32) <= std_logic_vector(edgeErrCntArr_r(k));
  end generate GEN_EDGE_ERR_CNTS;

  -- DS-P3.117: expose the per-EDGE-instance max-frequency taps on
  -- EDGE_MAX_IVALS / EDGE_MAX_NEW (channel k → slot k), fed to the
  -- maxfreq_event_bank in deepskopion_top.
  GEN_EDGE_MAX_TAPS : for k in 0 to C_EDGE_DATALOGGERS-1 generate
    EDGE_MAX_IVALS((k+1)*C_EDGE_MAXFREQ_WIDTH-1 downto k*C_EDGE_MAXFREQ_WIDTH)
      <= edgeMaxIvalArr(k);
    EDGE_MAX_NEW(k) <= edgeMaxNewArr(k);
  end generate GEN_EDGE_MAX_TAPS;

end architecture rtl;
