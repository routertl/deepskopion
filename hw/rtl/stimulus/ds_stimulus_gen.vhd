-- rr unknown-llm (AI-generated)
-------------------------------------------------------------------------------
-- Title      : ds_stimulus_gen
-- Project    : deepskopion / datalogger self-validation (DS-P2.100, DS-D.38 option a)
-------------------------------------------------------------------------------
-- File       : ds_stimulus_gen.vhd
-- Author     : Daniel J. Mazure  <djmazure@routertl.dev>
-- Created    : 2026-08-25
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-------------------------------------------------------------------------------
-- Description:
--   DS-D.38 Route 2 (fabric-side stimulus): the DE25 HPS has no fabric EMIO
--   injection path the way Zynq-7 PS7 does (DS-P2.95 — deepskopion_de25_top
--   tied the seam off with constants, so EMIO_MUX_SEL and the i2c/spi
--   injectors were "regbank-engaged but idle": fully wired, permanently
--   quiet). This block REPLACES the tied-off constants with real,
--   regbank-driven, FABRIC-GENERATED traffic — a UART transmitter, an I2C
--   master, an SPI master, and a free-running edge/pulse source.
--
--   Design honesty (ticket requirement): every byte this block puts on the
--   bus originates IN FABRIC from a regbank write. It is stimulus for the
--   self-validation loop, not a proxy for an external bus or a real PS
--   peripheral — nothing here claims HPS/EMIO provenance.
--
--   Scope (v1, deliberately minimal — a self-test generator, not a
--   general-purpose driver):
--     * UART: 8N1, LSB-first, configurable clk_sys-cycles-per-bit. One byte
--       per DATA write while enabled and idle; a write that lands while a
--       frame is in flight is dropped (no queue — matches the "trigger on
--       write" idiom the injectors already use for DATAIN).
--       BREAK PATTERN (CONTROL[1]=1): a DATA write sends DATA[15:0] "breaks"
--       (0 = 1), each the line held low for CONTROL[15:8] bit-times (0 = 1)
--       followed by one high bit-time. With N >= 13 no UART format fits (every
--       candidate stop bit samples low), which forces an autoSync calibration
--       failure in the UART datalogger on silicon.
--     * I2C: bit-banged open-drain master. START, 7-bit address + W, one to
--       four packed data bytes, STOP. No clock stretching or NACK-abort — the responder
--       (i2c_injector -> tich.i2c_slave) doesn't stretch, and completing the
--       byte unconditionally is what proves the wire-level protocol AND
--       exercises the responder's own ACK path; the master doesn't need to
--       branch on it. One transaction per DATA write while enabled and idle.
--     * SPI: mode 0 (CPOL=0/CPHA=0), MSB-first, 8 bits, CS framing. Push-pull
--       SCLK/MOSI/SS — no _T ports needed (ds_emio_mux only reads master
--       _O legs for SPI; see its header). One transfer per DATA write while
--       enabled and idle.
--     * Edge/pulse source: a free-running 50% duty toggle or the finite
--       canonical four-transition capture vector, independent of the three
--       protocol generators, for the EDGE self-test tap
--       (EMIO_MUX_SEL bit[7] — see deepskopion_core.vhd). Gives the EDGE
--       datalogger channel a live source that isn't just protocol traffic
--       reuse, so it can be enabled/observed on its own.
--
--   Control-plane idiom mirrors hw/rtl/responder/{i2c,spi}_injector.vhd:
--   CONTROL = enable (+ per-protocol config), DATA = write-strobe that
--   both supplies the payload AND triggers one transaction. DATA_VLD is
--   the regbank's per-slot valid pulse, which per DS-T3.2/DS-T2.14 is
--   held HIGH for several clk_sys cycles per single AXI write — this
--   block edge-detects it exactly like the injectors do, so one PS write
--   produces exactly one transaction trigger.
-------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity ds_stimulus_gen is
  generic (
    -- Used only by the finite EDGE oracle.  Both supported sample clocks are
    -- exact multiples of 50 MHz, making its 20 ns quantum exact.
    G_CLK_HZ : positive := 100_000_000
  );
  port (
    CLK : in std_logic;
    RST : in std_logic;

    -- ── UART TX generator, inputs ──────────────────────────────────────────────
    UART_CONTROL  : in  std_logic_vector(31 downto 0);  -- bit[0]=enable, bit[1]=break pattern, [15:8]=low bit-times
    UART_BAUD_DIV : in  std_logic_vector(31 downto 0);  -- clk_sys cycles/bit (>=2)
    UART_DATA     : in  std_logic_vector(31 downto 0);  -- [7:0]=byte to send
    UART_DATA_VLD : in  std_logic;                       -- write-strobe = trigger

    -- ── I2C master generator (open-drain), inputs ──────────────────────────────
    I2C_CONTROL  : in  std_logic_vector(31 downto 0);   -- bit[0]=enable, [7:1]=7b addr, [9:8]=byte_count-1
    I2C_CLK_DIV  : in  std_logic_vector(31 downto 0);    -- clk_sys cycles / SCL quarter-period (>=2)
    I2C_DATA     : in  std_logic_vector(31 downto 0);    -- packed bytes, first byte in [7:0]
    I2C_DATA_VLD : in  std_logic;                        -- write-strobe = trigger

    -- ── SPI master generator (mode 0, push-pull), inputs ───────────────────────
    SPI_CONTROL  : in  std_logic_vector(31 downto 0);   -- bit[0]=enable
    SPI_CLK_DIV  : in  std_logic_vector(31 downto 0);    -- clk_sys cycles / SCLK half-period (>=1)
    SPI_DATA     : in  std_logic_vector(31 downto 0);    -- [7:0]=byte to shift out
    SPI_DATA_VLD : in  std_logic;                        -- write-strobe = trigger

    -- ── Edge/pulse source, inputs ───────────────────────────────────────────────
    EDGE_CONTROL : in  std_logic_vector(31 downto 0);   -- bit[0]=enable, bit[1]=finite mode, [19:4]=half-period
    UART_TX_O     : out std_logic;   -- generator outputs start here
    I2C_SCL_O    : out std_logic;
    I2C_SCL_T    : out std_logic;                        -- '0'=drive O, '1'=release (pulled up)
    I2C_SDA_O    : out std_logic;
    I2C_SDA_T    : out std_logic;
    SPI_SCLK_O   : out std_logic;
    SPI_MOSI_O   : out std_logic;
    SPI_SS_O     : out std_logic;                        -- active-low
    EDGE_O       : out std_logic
  );
end entity ds_stimulus_gen;

architecture rtl of ds_stimulus_gen is

  ---------------------------------------------------------------------------
  -- Shared write-strobe edge-detect (DS-T3.2/DS-T2.14 idiom).
  ---------------------------------------------------------------------------
  signal uartVldD_r, uartVldPulse : std_logic := '0';
  signal i2cVldD_r,  i2cVldPulse  : std_logic := '0';
  signal spiVldD_r,  spiVldPulse  : std_logic := '0';

  ---------------------------------------------------------------------------
  -- UART TX
  ---------------------------------------------------------------------------
  type t_uart_state is (S_IDLE, S_START, S_DATA, S_STOP, S_BRK_LOW, S_BRK_HIGH);
  signal uartState_r    : t_uart_state := S_IDLE;
  signal uartShift_r  : std_logic_vector(7 downto 0) := (others => '0');
  signal uartBitCnt_r  : unsigned(3 downto 0) := (others => '0');
  signal uartBaudCnt_r : unsigned(31 downto 0) := (others => '0');
  signal uartTx_r     : std_logic := '1';
  signal uartBrkBits_r : unsigned(7 downto 0)  := (others => '0');  -- low bit-times done in this break
  signal uartBrkLow_r  : unsigned(7 downto 0)  := (others => '0');  -- low bit-times per break (latched)
  signal uartBrkLeft_r : unsigned(15 downto 0) := (others => '0');  -- breaks left, this one included

  ---------------------------------------------------------------------------
  -- I2C master (bit-banged, 4 phases/bit: SCL-low-setup, SCL-rise,
  -- SCL-high-hold, SCL-fall — same pattern used industry-wide for a
  -- simple synchronous bit-bang master).
  ---------------------------------------------------------------------------
  type t_i2c_state is (S_I2C_IDLE, S_I2C_START, S_I2C_ADDR, S_I2C_ADDR_ACK,
                        S_I2C_DATA, S_I2C_DATA_ACK, S_I2C_STOP);
  type t_i2c_phase is (P_LOW, P_RISE, P_HIGH, P_FALL);
  signal i2cState_r     : t_i2c_state := S_I2C_IDLE;
  signal i2cPhase_r     : t_i2c_phase := P_LOW;
  signal i2cClkCnt_r   : unsigned(31 downto 0) := (others => '0');
  signal i2cBitCnt_r   : unsigned(3 downto 0) := (others => '0');
  signal i2cAddr_r    : std_logic_vector(6 downto 0) := (others => '0');
  signal i2cShift_r   : std_logic_vector(7 downto 0) := (others => '0');
  signal i2cWord_r    : std_logic_vector(31 downto 0) := (others => '0');
  signal i2cBytesLeft_r : unsigned(2 downto 0) := to_unsigned(1, 3);
  signal i2cSclLow_r : std_logic := '0';  -- '1' = actively pull SCL low
  signal i2cSdaLow_r : std_logic := '0';  -- '1' = actively pull SDA low

  ---------------------------------------------------------------------------
  -- SPI master (mode 0)
  ---------------------------------------------------------------------------
  type t_spi_state is (S_SPI_IDLE, S_SPI_CS_SETUP, S_SPI_LOW, S_SPI_HIGH, S_SPI_CS_HOLD);
  signal spiState_r    : t_spi_state := S_SPI_IDLE;
  signal spiClkCnt_r  : unsigned(31 downto 0) := (others => '0');
  signal spiBitCnt_r  : unsigned(3 downto 0) := (others => '0');
  signal spiShift_r  : std_logic_vector(7 downto 0) := (others => '0');
  signal spiSclk_r   : std_logic := '0';
  signal spiMosi_r   : std_logic := '0';
  signal spiSs_r     : std_logic := '1';  -- idle deselected (active-low)

  ---------------------------------------------------------------------------
  -- Edge/pulse source: free-running toggle, half-period from EDGE_CONTROL.
  ---------------------------------------------------------------------------
  signal edgeCnt_r : unsigned(15 downto 0) := (others => '0');
  signal edge_r   : std_logic := '0';
  signal edgeStep_r : natural range 0 to 4 := 0;

  constant C_EDGE_QUANTUM_CYCLES : positive := G_CLK_HZ / 50_000_000;

begin

  assert G_CLK_HZ >= 50_000_000 and G_CLK_HZ mod 50_000_000 = 0
    report "finite EDGE mode requires a sample clock that exactly represents 20 ns"
    severity failure;

  -----------------------------------------------------------------------------
  -- Write-strobe edge detect
  -----------------------------------------------------------------------------
  pr_vld_edge : process(CLK)
  begin
    if rising_edge(CLK) then
      uartVldD_r <= UART_DATA_VLD;
      i2cVldD_r  <= I2C_DATA_VLD;
      spiVldD_r  <= SPI_DATA_VLD;
    end if;
  end process pr_vld_edge;
  uartVldPulse <= UART_DATA_VLD and not uartVldD_r;
  i2cVldPulse  <= I2C_DATA_VLD  and not i2cVldD_r;
  spiVldPulse  <= SPI_DATA_VLD  and not spiVldD_r;

  -----------------------------------------------------------------------------
  -- UART TX — 8N1, LSB-first.
  -----------------------------------------------------------------------------
  UART_TX_O <= uartTx_r;

  pr_uart : process(CLK)
    variable v_div : unsigned(31 downto 0);
  begin
    if rising_edge(CLK) then
      if RST = '1' or UART_CONTROL(0) = '0' then
        uartState_r    <= S_IDLE;
        uartTx_r     <= '1';
        uartBaudCnt_r <= (others => '0');
      else
        v_div := unsigned(UART_BAUD_DIV);
        if v_div < 2 then
          v_div := to_unsigned(2, 32);
        end if;

        case uartState_r is
          when S_IDLE =>
            uartTx_r <= '1';
            if uartVldPulse = '1' and UART_CONTROL(1) = '1' then
              uartBrkBits_r <= (others => '0');
              if unsigned(UART_CONTROL(15 downto 8)) = 0 then
                uartBrkLow_r <= to_unsigned(1, 8);
              else
                uartBrkLow_r <= unsigned(UART_CONTROL(15 downto 8));
              end if;
              if unsigned(UART_DATA(15 downto 0)) = 0 then
                uartBrkLeft_r <= to_unsigned(1, 16);
              else
                uartBrkLeft_r <= unsigned(UART_DATA(15 downto 0));
              end if;
              uartState_r    <= S_BRK_LOW;
              uartBaudCnt_r <= (others => '0');
            elsif uartVldPulse = '1' then
              uartShift_r  <= UART_DATA(7 downto 0);
              uartState_r    <= S_START;
              uartBaudCnt_r <= (others => '0');
            end if;

          when S_START =>
            uartTx_r <= '0';
            if uartBaudCnt_r = v_div - 1 then
              uartBaudCnt_r <= (others => '0');
              uartBitCnt_r  <= (others => '0');
              uartState_r    <= S_DATA;
            else
              uartBaudCnt_r <= uartBaudCnt_r + 1;
            end if;

          when S_DATA =>
            uartTx_r <= uartShift_r(0);
            if uartBaudCnt_r = v_div - 1 then
              uartBaudCnt_r <= (others => '0');
              uartShift_r  <= '0' & uartShift_r(7 downto 1);
              if uartBitCnt_r = 7 then
                uartState_r <= S_STOP;
              else
                uartBitCnt_r <= uartBitCnt_r + 1;
              end if;
            else
              uartBaudCnt_r <= uartBaudCnt_r + 1;
            end if;

          when S_STOP =>
            uartTx_r <= '1';
            if uartBaudCnt_r = v_div - 1 then
              uartBaudCnt_r <= (others => '0');
              uartState_r    <= S_IDLE;
            else
              uartBaudCnt_r <= uartBaudCnt_r + 1;
            end if;

          when S_BRK_LOW =>                 -- low for uartBrkLow_r bit-times
            uartTx_r <= '0';
            if uartBaudCnt_r = v_div - 1 then
              uartBaudCnt_r <= (others => '0');
              if uartBrkBits_r = uartBrkLow_r - 1 then
                uartState_r <= S_BRK_HIGH;
              else
                uartBrkBits_r <= uartBrkBits_r + 1;
              end if;
            else
              uartBaudCnt_r <= uartBaudCnt_r + 1;
            end if;

          when S_BRK_HIGH =>                -- one high bit-time between breaks
            uartTx_r <= '1';
            if uartBaudCnt_r = v_div - 1 then
              uartBaudCnt_r <= (others => '0');
              uartBrkBits_r <= (others => '0');
              if uartBrkLeft_r = 1 then
                uartState_r <= S_IDLE;
              else
                uartBrkLeft_r <= uartBrkLeft_r - 1;
                uartState_r    <= S_BRK_LOW;
              end if;
            else
              uartBaudCnt_r <= uartBaudCnt_r + 1;
            end if;
          when others => null;
        end case;
      end if;
    end if;
  end process pr_uart;

  -----------------------------------------------------------------------------
  -- I2C master — open-drain bit-bang. O is always driven '0' (the only level
  -- a master ever needs to assert); T is the active leg: '0' pulls the line
  -- low, '1' releases it (ds_emio_mux resolves "not pulled low by anyone" to
  -- '1' — see its header). Matches the polarity i2c_injector/ds_emio_mux use.
  -----------------------------------------------------------------------------
  I2C_SCL_O <= '0';
  I2C_SDA_O <= '0';
  I2C_SCL_T <= '0' when i2cSclLow_r = '1' else '1';
  I2C_SDA_T <= '0' when i2cSdaLow_r = '1' else '1';

  pr_i2c : process(CLK)
    variable v_div : unsigned(31 downto 0);
  begin
    if rising_edge(CLK) then
      if RST = '1' or I2C_CONTROL(0) = '0' then
        i2cState_r     <= S_I2C_IDLE;
        i2cPhase_r     <= P_LOW;
        i2cSclLow_r <= '0';
        i2cSdaLow_r <= '0';
        i2cClkCnt_r   <= (others => '0');
      else
        v_div := unsigned(I2C_CLK_DIV);
        if v_div < 2 then
          v_div := to_unsigned(2, 32);
        end if;

        if i2cState_r /= S_I2C_IDLE and i2cClkCnt_r /= v_div - 1 then
          i2cClkCnt_r <= i2cClkCnt_r + 1;
        else
          i2cClkCnt_r <= (others => '0');

          case i2cState_r is
            when S_I2C_IDLE =>
              i2cSclLow_r <= '0';
              i2cSdaLow_r <= '0';
              if i2cVldPulse = '1' then
                i2cAddr_r  <= I2C_CONTROL(7 downto 1);
                i2cShift_r <= I2C_DATA(7 downto 0);
                i2cWord_r  <= I2C_DATA;
                i2cBytesLeft_r <= resize(unsigned(I2C_CONTROL(9 downto 8)), 3) + 1;
                i2cState_r   <= S_I2C_START;
                i2cPhase_r   <= P_LOW;
              end if;

            -- START: SDA falls while SCL is high, then SCL falls.
            when S_I2C_START =>
              case i2cPhase_r is
                when P_LOW  => i2cSdaLow_r <= '0'; i2cSclLow_r <= '0'; i2cPhase_r <= P_RISE;
                when P_RISE => i2cSdaLow_r <= '1';                       i2cPhase_r <= P_HIGH;
                when P_HIGH => i2cSclLow_r <= '1';                       i2cPhase_r <= P_FALL;
                when P_FALL =>
                  i2cBitCnt_r <= (others => '0');
                  i2cState_r   <= S_I2C_ADDR;
                  i2cPhase_r   <= P_LOW;
                when others => null;
              end case;

            -- 7-bit address + W(0), MSB-first, 4-phase-per-bit.
            when S_I2C_ADDR =>
              case i2cPhase_r is
                when P_LOW =>
                  if i2cBitCnt_r < 7 then
                    i2cSdaLow_r <= not i2cAddr_r(6);  -- MSB first
                  else
                    i2cSdaLow_r <= '1';  -- R/W = write ('0') -> pull SDA low
                  end if;
                  i2cPhase_r <= P_RISE;
                when P_RISE => i2cSclLow_r <= '0'; i2cPhase_r <= P_HIGH;
                when P_HIGH => i2cPhase_r <= P_FALL;
                when P_FALL =>
                  i2cSclLow_r <= '1';
                  if i2cBitCnt_r = 7 then
                    i2cState_r   <= S_I2C_ADDR_ACK;
                    i2cPhase_r   <= P_LOW;
                  else
                    i2cAddr_r  <= i2cAddr_r(5 downto 0) & '0';
                    i2cBitCnt_r <= i2cBitCnt_r + 1;
                    i2cPhase_r   <= P_LOW;
                  end if;
                when others => null;
              end case;

            -- ACK slot: master releases SDA so the responder can drive it.
            when S_I2C_ADDR_ACK =>
              case i2cPhase_r is
                when P_LOW  => i2cSdaLow_r <= '0'; i2cPhase_r <= P_RISE;
                when P_RISE => i2cSclLow_r <= '0'; i2cPhase_r <= P_HIGH;
                when P_HIGH => i2cPhase_r <= P_FALL;
                when P_FALL =>
                  i2cSclLow_r <= '1';
                  i2cBitCnt_r   <= (others => '0');
                  i2cState_r     <= S_I2C_DATA;
                  i2cPhase_r     <= P_LOW;
                when others => null;
              end case;

            when S_I2C_DATA =>
              case i2cPhase_r is
                when P_LOW  => i2cSdaLow_r <= not i2cShift_r(7); i2cPhase_r <= P_RISE;  -- MSB first
                when P_RISE => i2cSclLow_r <= '0'; i2cPhase_r <= P_HIGH;
                when P_HIGH => i2cPhase_r <= P_FALL;
                when P_FALL =>
                  i2cSclLow_r <= '1';
                  if i2cBitCnt_r = 7 then
                    i2cState_r   <= S_I2C_DATA_ACK;
                    i2cPhase_r   <= P_LOW;
                  else
                    i2cShift_r <= i2cShift_r(6 downto 0) & '0';
                    i2cBitCnt_r <= i2cBitCnt_r + 1;
                    i2cPhase_r   <= P_LOW;
                  end if;
                when others => null;
              end case;

            when S_I2C_DATA_ACK =>
              case i2cPhase_r is
                when P_LOW  => i2cSdaLow_r <= '0'; i2cPhase_r <= P_RISE;
                when P_RISE => i2cSclLow_r <= '0'; i2cPhase_r <= P_HIGH;
                when P_HIGH => i2cPhase_r <= P_FALL;
                when P_FALL =>
                  i2cSclLow_r <= '1';
                  if i2cBytesLeft_r > 1 then
                    i2cWord_r       <= X"00" & i2cWord_r(31 downto 8);
                    i2cShift_r      <= i2cWord_r(15 downto 8);
                    i2cBytesLeft_r <= i2cBytesLeft_r - 1;
                    i2cBitCnt_r      <= (others => '0');
                    i2cState_r        <= S_I2C_DATA;
                  else
                    i2cSdaLow_r <= '1';
                    i2cState_r     <= S_I2C_STOP;
                  end if;
                  i2cPhase_r     <= P_LOW;
                when others => null;
              end case;

            -- STOP: SDA held low while SCL rises, then SDA released (rises).
            when S_I2C_STOP =>
              case i2cPhase_r is
                when P_LOW  => i2cPhase_r <= P_RISE;
                when P_RISE => i2cSclLow_r <= '0'; i2cPhase_r <= P_HIGH;
                when P_HIGH => i2cSdaLow_r <= '0'; i2cPhase_r <= P_FALL;
                when P_FALL => i2cState_r <= S_I2C_IDLE; i2cPhase_r <= P_LOW;
                when others => null;
              end case;
            when others => null;
          end case;
        end if;
      end if;
    end if;
  end process pr_i2c;

  -----------------------------------------------------------------------------
  -- SPI master — mode 0 (CPOL=0/CPHA=0), MSB-first. SCLK idles low; MOSI is
  -- set up while SCLK is low and sampled by the slave on the SCLK rising
  -- edge (spi_slave.vhd's convention — the responder is the existing
  -- clean-room slave this master must speak to correctly).
  -----------------------------------------------------------------------------
  SPI_SCLK_O <= spiSclk_r;
  SPI_MOSI_O <= spiMosi_r;
  SPI_SS_O   <= spiSs_r;

  pr_spi : process(CLK)
    variable v_div : unsigned(31 downto 0);
  begin
    if rising_edge(CLK) then
      if RST = '1' or SPI_CONTROL(0) = '0' then
        spiState_r   <= S_SPI_IDLE;
        spiSclk_r  <= '0';
        spiSs_r    <= '1';
        spiClkCnt_r <= (others => '0');
      else
        v_div := unsigned(SPI_CLK_DIV);
        if v_div = 0 then
          v_div := to_unsigned(1, 32);
        end if;

        case spiState_r is
          when S_SPI_IDLE =>
            spiSclk_r <= '0';
            if spiVldPulse = '1' then
              spiShift_r <= SPI_DATA(7 downto 0);
              spiSs_r    <= '0';
              spiBitCnt_r <= (others => '0');
              spiClkCnt_r <= (others => '0');
              spiState_r   <= S_SPI_CS_SETUP;
            end if;

          when S_SPI_CS_SETUP =>
            if spiClkCnt_r = v_div - 1 then
              spiClkCnt_r <= (others => '0');
              spiMosi_r  <= spiShift_r(7);  -- MSB first, set up before 1st rising edge
              spiState_r   <= S_SPI_LOW;
            else
              spiClkCnt_r <= spiClkCnt_r + 1;
            end if;

          when S_SPI_LOW =>
            if spiClkCnt_r = v_div - 1 then
              spiClkCnt_r <= (others => '0');
              spiSclk_r  <= '1';
              spiState_r   <= S_SPI_HIGH;
            else
              spiClkCnt_r <= spiClkCnt_r + 1;
            end if;

          when S_SPI_HIGH =>
            if spiClkCnt_r = v_div - 1 then
              spiClkCnt_r <= (others => '0');
              spiSclk_r  <= '0';
              if spiBitCnt_r = 7 then
                spiState_r <= S_SPI_CS_HOLD;
              else
                spiShift_r <= spiShift_r(6 downto 0) & '0';
                spiMosi_r  <= spiShift_r(6);
                spiBitCnt_r <= spiBitCnt_r + 1;
                spiState_r   <= S_SPI_LOW;
              end if;
            else
              spiClkCnt_r <= spiClkCnt_r + 1;
            end if;

          when S_SPI_CS_HOLD =>
            if spiClkCnt_r = v_div - 1 then
              spiSs_r  <= '1';
              spiState_r <= S_SPI_IDLE;
            else
              spiClkCnt_r <= spiClkCnt_r + 1;
            end if;
          when others => null;
        end case;
      end if;
    end if;
  end process pr_spi;

  -----------------------------------------------------------------------------
  -- Edge/pulse source — free-running 50% duty toggle. Independent of the
  -- protocol generators above so it can drive the EDGE self-test tap on its
  -- own (deepskopion_core EMIO_MUX_SEL bit[7]).
  -----------------------------------------------------------------------------
  EDGE_O <= edge_r;

  pr_edge : process(CLK)
    variable v_half : unsigned(15 downto 0);
  begin
    if rising_edge(CLK) then
      if RST = '1' or EDGE_CONTROL(0) = '0' then
        edgeCnt_r <= (others => '0');
        edge_r   <= '0';
        edgeStep_r <= 0;
      elsif EDGE_CONTROL(1) = '1' then
        -- Canonical finite vector, in a 20 ns quantum common to the 50 MHz
        -- Intel and 100 MHz Xilinx sample clocks:
        --   t=10 us -> 1, then intervals 200 ns -> 0, 320 ns -> 1,
        --   280 ns -> 0, then hold.  No free-running tail can contaminate a
        --   transition-exact live capture.
        case edgeStep_r is
          when 0 =>
            if edgeCnt_r = 500*C_EDGE_QUANTUM_CYCLES - 1 then
              edgeCnt_r <= (others => '0'); edge_r <= '1'; edgeStep_r <= 1;
            else edgeCnt_r <= edgeCnt_r + 1; end if;
          when 1 =>
            if edgeCnt_r = 10*C_EDGE_QUANTUM_CYCLES - 1 then
              edgeCnt_r <= (others => '0'); edge_r <= '0'; edgeStep_r <= 2;
            else edgeCnt_r <= edgeCnt_r + 1; end if;
          when 2 =>
            if edgeCnt_r = 16*C_EDGE_QUANTUM_CYCLES - 1 then
              edgeCnt_r <= (others => '0'); edge_r <= '1'; edgeStep_r <= 3;
            else edgeCnt_r <= edgeCnt_r + 1; end if;
          when 3 =>
            if edgeCnt_r = 14*C_EDGE_QUANTUM_CYCLES - 1 then
              edgeCnt_r <= (others => '0'); edge_r <= '0'; edgeStep_r <= 4;
            else edgeCnt_r <= edgeCnt_r + 1; end if;
          when others => edge_r <= '0';
        end case;
      else
        v_half := unsigned(EDGE_CONTROL(19 downto 4));
        if v_half = 0 then
          v_half := to_unsigned(1, 16);
        end if;
        if edgeCnt_r = v_half - 1 then
          edgeCnt_r <= (others => '0');
          edge_r   <= not edge_r;
        else
          edgeCnt_r <= edgeCnt_r + 1;
        end if;
      end if;
    end if;
  end process pr_edge;

end architecture rtl;
