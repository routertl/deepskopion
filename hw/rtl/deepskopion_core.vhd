-- rr unknown-llm (AI-generated)
-------------------------------------------------------------------------------
-- File       : deepskopion_core.vhd
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-- Description: DeepSkopion portable core: the datalogger, regbank, DMA and EMIO assembly shared by the Zybo, DE25 and
--              PolarFire SoC tops.
-- DE-H0 portable assembly. Platform clocks, buses, pins and debug transports
-- cross this entity; no vendor library or primitive is permitted below it.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
library tich;
use tich.rom_info_pkg.all;
use tich.datalogger_config_pkg.all;
use tich.datalogger_pkg.all;
use tich.datalogger_records_pkg.all;
use tich.system_regbank_pkg.all;
use tich.zs_msg_pkg.all;
library rr;
library ctu_can_fd_rtl;

entity deepskopion_core is
  generic (
    G_DDR_BASE_ADDR : unsigned(31 downto 0) := x"1000_0000";
    G_DDR_WIN_WIDTH : integer := 28;
    G_AXI_MAX_BURST : positive := 16;
    G_DDR_DATA_WIDTH : positive := 128;
    G_SYS_CLK_HZ : positive := 100_000_000;
    -- PF-H0 (DS-P2.124) decision D3: which rr-ddr-stream backend the core's DMA
    -- write instance elaborates. "axi" (default) selects rr.ddr_stream_axi, the
    -- Zynq/DE25-proven body; "fic" selects rr.ddr_stream_fic, the PolarFire SoC
    -- MSS-FIC sibling (DDR-P2.15). ddr_stream_fic is a drop-in AXI-record wrapper
    -- around the SAME ddr_stream_axi core with PolarFire FIC defaults (64-bit
    -- native, 64-beat cap), so the core-side contract is byte-identical either
    -- arm. This is a BACKWARD-COMPATIBLE, default-off edit: Zynq and DE25 leave
    -- G_DDR_BACKEND at "axi" and elaborate exactly the i_ddr_burst instance they
    -- always have (the guard test_core_ddr_base_generic_guard.py still matches
    -- that label + generic map), while deepskopion_pfsoc_top sets "fic". It IS a
    -- shared-core edit, which is why the plan says "no behaviour change to
    -- Zynq/DE25", not "no core edit" — the invariance is re-proven by the
    -- already-green xilinx_baseline / de25_baseline elaborating the "axi" arm.
    G_DDR_BACKEND : string := "axi";
    -- DS-P2.67: TXT buffers per CTU CAN FD core (the core's own default is 4).
    -- The Zynq top sets 2: with four, the TX priority select over the buffers
    -- feeds the arbitrator's timestamp compare in one cycle and canfd_demo
    -- missed 100 MHz on xc7z020-1 (WNS -0.538 / -0.696 ns); with two it meets
    -- timing (WNS +0.121 ns). The core reports the count in
    -- TXTB_INFO.TXT_BUFFER_COUNT; the Zynq kernel's ctucanfd driver reads it
    -- (sw/linux/kernel_patches/ctucanfd_ntxbufs.sh). DE25 keeps 4: its kernel
    -- step runs no patch script, so its driver still assumes four.
    G_CTU_TXT_BUFFERS : natural range 2 to 8 := 4;
    -- DS-P1.90: the fabric stimulus generator also drives the EMIO legs
    -- INSIDE the core, one protocol at a time, while that protocol's
    -- STIM_*_CONTROL enable bit[0] is set; with the bit clear each leg is the
    -- emio_*_i port, unchanged. The Zynq top sets it: there the emio_* ports
    -- come from the PS EMIO and the stim_*_o ports have no top-level consumer,
    -- so without it the stimulus generator drove nothing on that board. DE25
    -- and PolarFire loop stim_*_o back into emio_*_i at the top and keep the
    -- default (false), which elaborates the pre-DS-P1.90 wiring.
    G_STIM_DRIVES_EMIO : boolean := false
  );
  port (
    CLK_SYS_I : in std_logic;
    CLK_DDR_I : in std_logic;
    RST_SYS_I : in std_logic;
    RST_DDR_I : in std_logic;
    JA : in std_logic_vector(7 downto 0);
    JB : in std_logic_vector(7 downto 0);

    S_AXIL_AWADDR_I : in std_logic_vector(31 downto 0);
    S_AXIL_AWPROT_I : in std_logic_vector(2 downto 0);
    S_AXIL_AWVALID_I : in std_logic;
    S_AXIL_WDATA_I : in std_logic_vector(31 downto 0);
    S_AXIL_WSTRB_I : in std_logic_vector(3 downto 0);
    S_AXIL_WVALID_I : in std_logic;
    S_AXIL_BREADY_I : in std_logic;
    S_AXIL_ARADDR_I : in std_logic_vector(31 downto 0);
    S_AXIL_ARPROT_I : in std_logic_vector(2 downto 0);
    S_AXIL_ARVALID_I : in std_logic;
    S_AXIL_RREADY_I : in std_logic;

    CANFD0_APB_PADDR_I : in std_logic_vector(31 downto 0);
    CANFD0_APB_PENABLE_I : in std_logic;
    CANFD0_APB_PSEL_I : in std_logic;
    CANFD0_APB_PWRITE_I : in std_logic;
    CANFD0_APB_PWDATA_I : in std_logic_vector(31 downto 0);
    CANFD1_APB_PADDR_I : in std_logic_vector(31 downto 0);
    CANFD1_APB_PENABLE_I : in std_logic;
    CANFD1_APB_PSEL_I : in std_logic;
    CANFD1_APB_PWRITE_I : in std_logic;
    CANFD1_APB_PWDATA_I : in std_logic_vector(31 downto 0);
    M_AXI_C2H_I : in rr.ddr_stream_pkg.axi4_c2h_bus_t;

    EMIO_UART_TX_I : in std_logic;
    EMIO_I2C_SCL_O_I : in std_logic;
    EMIO_I2C_SCL_T_I : in std_logic;
    EMIO_I2C_SDA_O_I : in std_logic;
    EMIO_I2C_SDA_T_I : in std_logic;
    EMIO_SPI_SCLK_O_I : in std_logic;
    EMIO_SPI_SCLK_T_I : in std_logic;
    EMIO_SPI_MOSI_O_I : in std_logic;
    EMIO_SPI_MOSI_T_I : in std_logic;
    EMIO_SPI_MISO_O_I : in std_logic;
    EMIO_SPI_MISO_T_I : in std_logic;
    EMIO_SPI_SS_O_I : in std_logic;
    EMIO_SPI_SS_T_I : in std_logic;
    EMIO_GPIO_O_I : in std_logic;
    EMIO_GPIO_T_I : in std_logic;
    EMIO_CAN0_TX_I : in std_logic;
    EMIO_CAN1_TX_I : in std_logic;

    -- DS-P2.126: PolarFire MSS peripherals routed to the fabric (the EMIO
    -- analogue). emioMuxSel bits [11:8] select these legs over the legacy
    -- emio_* inputs (Zybo PS EMIO, or the ds_stimulus_gen loopback on DE25
    -- and PolarFire). Bits reset to 0, so a platform that ties these inputs
    -- idle keeps today's capture. Edge/pulse has no MSS generator — that
    -- stays on bit[7] and ds_stimulus_gen.
    --   bit[8]  I2C  ← MSS I2C_0 open-drain OE (1 = drive low)
    --   bit[9]  UART ← MSS MMUART_1 TX
    --   bit[10] SPI  ← MSS SPI_0 master (CLK/DO/SS1); GPIO CS follows SS
    --   bit[11] CAN  ← MSS CAN_0 TX into the wired-AND bus
    MSS_UART_TX_I : in std_logic;
    MSS_I2C_SCL_OE_I : in std_logic;
    MSS_I2C_SDA_OE_I : in std_logic;
    MSS_SPI_CLK_I : in std_logic;
    MSS_SPI_CLK_OE_I : in std_logic;
    MSS_SPI_DO_I : in std_logic;
    MSS_SPI_DO_OE_I : in std_logic;
    MSS_SPI_SS_I : in std_logic;
    MSS_SPI_SS_OE_I : in std_logic;
    MSS_CAN_TX_I : in std_logic;
    REA_TRIGGER_I : in std_logic;
    REA_TAP_TCK_I : in std_logic;
    REA_TAP_TMS_I : in std_logic;
    REA_TAP_TDI_I : in std_logic;
    REA_TAP_TDO_I : in std_logic;
    LED : out std_logic_vector(3 downto 0);
    S_AXIL_AWREADY_O : out std_logic;
    S_AXIL_WREADY_O : out std_logic;
    S_AXIL_BRESP_O : out std_logic_vector(1 downto 0);
    S_AXIL_BVALID_O : out std_logic;
    S_AXIL_ARREADY_O : out std_logic;
    S_AXIL_RDATA_O : out std_logic_vector(31 downto 0);
    S_AXIL_RRESP_O : out std_logic_vector(1 downto 0);
    S_AXIL_RVALID_O : out std_logic;
    CANFD0_APB_PRDATA_O : out std_logic_vector(31 downto 0);
    CANFD0_APB_PREADY_O : out std_logic;
    CANFD0_APB_PSLVERR_O : out std_logic;
    CANFD1_APB_PRDATA_O : out std_logic_vector(31 downto 0);
    CANFD1_APB_PREADY_O : out std_logic;
    CANFD1_APB_PSLVERR_O : out std_logic;

    M_AXI_H2C_O : out rr.ddr_stream_pkg.axi4_h2c_bus_t;
    IRQ_O : out std_logic_vector(2 downto 0);
    EMIO_UART_RX_O : out std_logic;
    EMIO_I2C_SCL_I_O : out std_logic;
    EMIO_I2C_SDA_I_O : out std_logic;
    EMIO_SPI_SCLK_I_O : out std_logic;
    EMIO_SPI_MOSI_I_O : out std_logic;
    EMIO_SPI_MISO_I_O : out std_logic;
    EMIO_SPI_SS_I_O : out std_logic;
    EMIO_GPIO_I_O : out std_logic;
    EMIO_CAN_RX_O : out std_logic;

    -- DS-P2.100 / DS-D.38 option a: fabric-side stimulus generator drives —
    -- the DE25 top loops these back into the emio_*_i legs above in place
    -- of the DS-P2.95 tied-off constants (Zynq top leaves them open; the
    -- real PS7 EMIO still drives emio_*_i there). Push-pull UART/SPI legs
    -- need no _T (see ds_stimulus_gen.vhd header); I2C stays open-drain.
    STIM_UART_TX_O : out std_logic;
    STIM_I2C_SCL_O_O : out std_logic;
    STIM_I2C_SCL_T_O : out std_logic;
    STIM_I2C_SDA_O_O : out std_logic;
    STIM_I2C_SDA_T_O : out std_logic;
    STIM_SPI_SCLK_O_O : out std_logic;
    STIM_SPI_MOSI_O_O : out std_logic;
    STIM_SPI_SS_O_O : out std_logic;
    MSS_UART_RX_O : out std_logic;
    MSS_I2C_SCL_O : out std_logic;
    MSS_I2C_SDA_O : out std_logic;
    MSS_SPI_DI_O : out std_logic;
    MSS_CAN_RX_O : out std_logic;

    REA_PROBE_O : out std_logic_vector(31 downto 0)
  );
end entity deepskopion_core;

architecture rtl of deepskopion_core is

  ---------------------------------------------------------------------------
  -- deepskopion_bd — Vivado-generated wrapper sourced from
  -- hw/bd/deepskopion_bd.tcl. Provides the PS7, two smartconnects,
  -- proc_sys_reset, and exposes M_AXI_GP0 / S_AXI_HP0 / fclk_clk0 /
  -- fclk_aresetn alongside the PS dedicated pins.
  ---------------------------------------------------------------------------


  ---------------------------------------------------------------------------
  -- Clock + reset (from BD's fclk_clk0 / fclk_aresetn)
  ---------------------------------------------------------------------------
  signal clkSys      : std_logic;                   -- 100 MHz from BD FCLK_CLK0
  signal rstSys      : std_logic;
  -- DS-P2.153: registered + replication-hinted copy of RST_SYS_I (see the
  -- pr_rst_sys_reg rationale at the assignment).
  signal rstSysQ_r    : std_logic := '1';
  attribute syn_maxfan : integer;
  attribute syn_maxfan of rstSysQ_r : signal is 250;
  signal clkDdr      : std_logic;                   -- 125 MHz from BD FCLK_CLK1
  signal rstDdr      : std_logic;

  ---------------------------------------------------------------------------
  -- AXI4 master record bundles to/from rr-ddr-stream (internal-only)
  ---------------------------------------------------------------------------
  signal axiH2c : rr.ddr_stream_pkg.axi4_h2c_bus_t;
  signal axiC2h : rr.ddr_stream_pkg.axi4_c2h_bus_t;

  -- DS-P2.45: rr-ddr-stream RR--P3.6 widened the AXI record data lanes
  -- from 128 to 512 bits (independent user/DDR widths). The Zynq-7 BD's
  -- S_AXI_HP0 slave is 128 bits with a 16-bit WSTRB. Slice the record
  -- to the BD's native width at the boundary; the upper record bits
  -- stay constant zero (the design only drives [ddr_data_width_g-1:0]).

  ---------------------------------------------------------------------------
  -- AXI-Lite slave from BD's M_AXI_GP0 (flat signals; sliced into regbank's
  -- 11-bit address window).
  ---------------------------------------------------------------------------
  signal gp0Awaddr  : std_logic_vector(31 downto 0);
  signal gp0Awprot  : std_logic_vector(2 downto 0);
  signal gp0Awvalid : std_logic;
  signal gp0Awready : std_logic;
  signal gp0Wdata   : std_logic_vector(31 downto 0);
  signal gp0Wstrb   : std_logic_vector(3 downto 0);
  signal gp0Wvalid  : std_logic;
  signal gp0Wready  : std_logic;
  signal gp0Bresp   : std_logic_vector(1 downto 0);
  signal gp0Bvalid  : std_logic;
  signal gp0Bready  : std_logic;
  signal gp0Araddr  : std_logic_vector(31 downto 0);
  signal gp0Arprot  : std_logic_vector(2 downto 0);
  signal gp0Arvalid : std_logic;
  signal gp0Arready : std_logic;
  signal gp0Rdata   : std_logic_vector(31 downto 0);
  signal gp0Rresp   : std_logic_vector(1 downto 0);
  signal gp0Rvalid  : std_logic;
  signal gp0Rready  : std_logic;

  ---------------------------------------------------------------------------
  -- Free-running timestamp counter (DS-P3.30, 2026-05-17).
  --
  -- Full counter is 64-bit so the zs_msg header's timestamp field
  -- carries an absolute time that doesn't wrap on any practical
  -- capture (~5800 years at 100 MHz). The per-protocol datalogger chain
  -- still consumes a 32-bit TIMESTAMP slice (C_TIMESTAMP_WIDTH) — the
  -- datalogger payload formats embed only short ts slices anyway — so
  -- we expose two views of the SAME counter:
  --   timestamp   : std_logic_vector(31:0)  → datalogger_gather port
  --                                            (per-protocol slicing)
  --   timestamp64 : std_logic_vector(63:0)  → zs_msg_framer header
  ---------------------------------------------------------------------------
  signal timestamp_r : unsigned(63 downto 0) := (others => '0');
  signal timestamp   : std_logic_vector(C_TIMESTAMP_WIDTH-1 downto 0);

  ---------------------------------------------------------------------------
  -- Per-datalogger CONFIG bus — driven by regbank DATALOGGER_CONFIG.
  ---------------------------------------------------------------------------
  signal configWord : std_logic_vector(C_DATALOGGER_CONFIG_WIDTH-1 downto 0);

  ---------------------------------------------------------------------------
  -- datalogger_gather → zs_msg_framer wiring. DS-P3.29: per-source
  -- metadata (datalogger_id + msg_type) now threaded through the chain
  -- alongside the 32-bit payload.
  ---------------------------------------------------------------------------
  signal doutPayload    : std_logic_vector(C_DATALOGGER_MSG_WIDTH-1 downto 0);
  signal doutDataloggerId : std_logic_vector(7 downto 0);
  signal doutMsgType   : std_logic_vector(15 downto 0);
  signal doutValid      : std_logic;
  signal fifoCsr        : t_fifo_csr;
  signal doutReq             : std_logic;
  signal ddrBusy              : std_logic;
  -- DDR-P3.10: input-side back-pressure from rr-ddr-stream's skid.
  signal ddrSAxisReady      : std_logic;

  ---------------------------------------------------------------------------
  -- Heartbeat / liveness LEDs
  ---------------------------------------------------------------------------
  signal hbDiv_r : unsigned(26 downto 0) := (others => '0');

  ---------------------------------------------------------------------------
  -- Logical capturePin matrix — 64-bit bus, gather slices per
  -- datalogger_config.yml indices. DS-P1.66: boardPin holds every source the
  -- core can capture (PMOD / EMIO mux / tap, order = board_pins.yml) and the
  -- generator's C_CAPTURE_BOARD_PIN says which one feeds each logical pin.
  ---------------------------------------------------------------------------
  signal capturePin : std_logic_vector(C_NUM_DATALOGGER_PINS-1 downto 0) := (others => '0');
  signal boardPin   : std_logic_vector(C_NUM_BOARD_PINS-1 downto 0);

  ---------------------------------------------------------------------------
  -- Telemetry fan-in into regbank wrapper.
  ---------------------------------------------------------------------------
  signal heartbeatCnt_r           : unsigned(31 downto 0) := (others => '0');
  signal fifoOverflowCnt_r : unsigned(31 downto 0) := (others => '0');
  signal telemetryIn            : t_memArrayReg := (others => (data => (others => '0'), valid => '0'));

  -- Per-protocol PKT_CNT_*/ERR_CNT_* bundle driven by datalogger_gather
  -- (DS-P3.26). Indexed by datalogger_config_pkg.C_PROTO_IDX_<NAME>.
  signal protoCounters : t_proto_counter_array(0 to C_NUM_PROTO_COUNTERS-1)
                        := (others => C_INIT_PROTO_COUNTER);

  ---------------------------------------------------------------------------
  -- DS-P2.51 Phase 1: PS EMIO wires + per-protocol pre-gather mux.
  --
  -- emioMuxSel slot decode:
  --   bit[0] = I2C #4  source select  (0 = PMOD, 1 = internal I2C)
  --   bit[1] = UART #12 source select (0 = PMOD, 1 = internal UART)
  --   bit[2] = SPI #8  source select  (0 = PMOD, 1 = internal SPI)
  --   bit[8]  = internal I2C  is MSS fabric (0 = legacy emio/stimulus)
  --   bit[9]  = internal UART is MSS fabric
  --   bit[10] = internal SPI  is MSS fabric
  --   bit[11] = internal CAN  is MSS fabric
  ---------------------------------------------------------------------------
  signal regsOutLocal : t_memArrayReg;
  signal emioMuxSel   : std_logic_vector(2 downto 0);
  signal mssI2cSel    : std_logic;   -- DS-P2.126 emioMuxSel bit[8]
  signal mssUartSel   : std_logic;   -- DS-P2.126 emioMuxSel bit[9]
  signal mssSpiSel    : std_logic;   -- DS-P2.126 emioMuxSel bit[10]
  signal mssCanSel    : std_logic;   -- DS-P2.126 emioMuxSel bit[11]
  signal mssSpiClkW  : std_logic;
  signal mssSpiDoW   : std_logic;
  signal mssSpiSsW   : std_logic;
  signal emioEdgeSel  : std_logic;   -- DS-P3.71: emioMuxSel bit[3] (edge self-test)

  -- DS-P2.100: fabric-side stimulus generator (ds_stimulus_gen) regbank
  -- unpack + output legs. See instantiation below (near the injectors) for
  -- the CONTROL/DATA/DATA_VLD wiring.
  signal stimUartControlW  : std_logic_vector(31 downto 0);
  signal stimUartBaudW     : std_logic_vector(31 downto 0);
  signal stimUartDataW     : std_logic_vector(31 downto 0);
  signal stimUartDataVldW : std_logic;
  signal stimI2cControlW   : std_logic_vector(31 downto 0);
  signal stimI2cClkDivW   : std_logic_vector(31 downto 0);
  signal stimI2cDataW      : std_logic_vector(31 downto 0);
  signal stimI2cDataVldW  : std_logic;
  signal stimSpiControlW   : std_logic_vector(31 downto 0);
  signal stimSpiClkDivW   : std_logic_vector(31 downto 0);
  signal stimSpiDataW      : std_logic_vector(31 downto 0);
  signal stimSpiDataVldW  : std_logic;
  signal stimEdgeControlW  : std_logic_vector(31 downto 0);
  signal stimEdgeW          : std_logic;  -- ds_stimulus_gen EDGE_O (already in clkSys, no CDC needed)
  signal stimEdgeSel        : std_logic;  -- DS-P2.100: emioMuxSel bit[7]
  -- DS-P1.90: generator output legs, and the EMIO legs as the core consumes
  -- them (the emio_*_i port, or the generator while its enable bit is set
  -- and G_STIM_DRIVES_EMIO is true).
  signal stimUartTxW    : std_logic;
  signal stimI2cSclOW, stimI2cSclTW : std_logic;
  signal stimI2cSdaOW, stimI2cSdaTW : std_logic;
  signal stimSpiSclkW, stimSpiMosiW, stimSpiSsW : std_logic;
  signal stimUartOn, stimI2cOn, stimSpiOn : std_logic;
  signal emioUartTxW    : std_logic;
  signal emioI2cSclOW, emioI2cSclTW : std_logic;
  signal emioI2cSdaOW, emioI2cSdaTW : std_logic;
  signal emioSpiSclkOW : std_logic;
  signal emioSpiMosiOW : std_logic;
  signal emioSpiSsOW : std_logic;
  signal emioGpioOW, emioGpioTW : std_logic;

  -- EMIO legs (out from BD, into our bus model)
  signal uart0TxW     : std_logic;
  signal uart0RxW     : std_logic;  -- driven back into BD; idle '1' in Phase 1
  signal i2c0SclOW   : std_logic;
  signal i2c0SclTW   : std_logic;
  signal i2c0SdaOW   : std_logic;
  signal i2c0SdaTW   : std_logic;
  signal spi0SclkOW  : std_logic;
  signal spi0MosiOW  : std_logic;
  signal spi0SsOW    : std_logic;

  -- DS-P3.102: CAN0/CAN1 EMIO legs + the fabric wired-AND CAN bus. The two PS
  -- CAN controllers (EMIO) form a real 2-node bus entirely in fabric (open-drain
  -- wired-AND: dominant '0' wins, recessive '1' idle), so no transceiver is
  -- needed for bring-up. A configured can_datalogger taps it as board pin
  -- CAN_BUS (DS-P1.66). Idle (both controllers recessive) → canBusW = '1',
  -- so this is harmless when CAN is unused.
  signal can0PhyTxW  : std_logic;   -- PS CAN0 controller TX (into the AND)
  signal can1PhyTxW  : std_logic;   -- PS CAN1 controller TX (into the AND)
  signal canBusW      : std_logic;   -- the wired-AND bus (→ both RX + datalogger)
  -- DS-P3.109: 2× CTU CAN FD soft cores join the SAME wired-AND bus as FD traffic
  -- nodes (classic PS-CAN and FD-CTU coexist — whichever pair is enabled drives;
  -- the disabled pair idles recessive '1' and the AND is unaffected). Build 1:
  -- APB idle-tied (cores present → validates Z7-20 fit/timing); the live loop wires
  -- M_AXI_GP1 → 2× axi_apb_bridge for SW config + IRQ_F2P + the ctucanfd driver.
  signal ctuATxW     : std_logic;   -- CTU CAN FD node A TX (into the AND)
  signal ctuBTxW     : std_logic;   -- CTU CAN FD node B TX (into the AND)
  signal ctuArstnW    : std_logic;   -- active-low reset for the CTU cores
  signal ctuAIrqW    : std_logic;   -- CTU A irq → IRQ_F2P[1] (GIC SPI #30)
  signal ctuBIrqW    : std_logic;   -- CTU B irq → IRQ_F2P[2] (GIC SPI #31)
  signal irqF2pW      : std_logic_vector(2 downto 0);  -- [2:0] = {ctu_b, ctu_a, ring_alarm}
  -- DS-P3.109: APB buses from the BD (M_AXI_GP1 → axi_apb_bridge, APB3 — no
  -- pstrb/pprot) → CTU s_apb_* slaves. psel/pready/pslverr are 1-bit (0 to 0)
  -- vectors as the bridge emits them. BD master → CTU: paddr/penable/psel/pwrite/
  -- pwdata; CTU → BD master: prdata/pready/pslverr.
  signal canfd0ApbPaddrW   : std_logic_vector(31 downto 0);
  signal canfd0ApbPenableW : std_logic;
  signal canfd0ApbPselW    : std_logic_vector(0 to 0);
  signal canfd0ApbPwriteW  : std_logic;
  signal canfd0ApbPwdataW  : std_logic_vector(31 downto 0);
  signal canfd0ApbPrdataW  : std_logic_vector(31 downto 0);
  signal canfd0ApbPreadyW  : std_logic_vector(0 to 0);
  signal canfd0ApbPslverrW : std_logic_vector(0 to 0);
  signal canfd1ApbPaddrW   : std_logic_vector(31 downto 0);
  signal canfd1ApbPenableW : std_logic;
  signal canfd1ApbPselW    : std_logic_vector(0 to 0);
  signal canfd1ApbPwriteW  : std_logic;
  signal canfd1ApbPwdataW  : std_logic_vector(31 downto 0);
  signal canfd1ApbPrdataW  : std_logic_vector(31 downto 0);
  signal canfd1ApbPreadyW  : std_logic_vector(0 to 0);
  signal canfd1ApbPslverrW : std_logic_vector(0 to 0);

  -- DS-T2.16: EMIO GPIO bit 0 = fabric-driven SPI chip-select. The Linux SPI
  -- core toggles it around each transfer via cs-gpios (project.yml
  -- linux.dt_nodes) — replacing the native SPI0_SS_O that never asserts at the
  -- EMIO seam. spi0CsGpioW is the resolved CS the SPI injector watches.
  signal gpioOW       : std_logic_vector(0 downto 0);
  signal gpioIW       : std_logic_vector(0 downto 0);
  signal gpioTW       : std_logic_vector(0 downto 0);
  signal spi0CsGpioW : std_logic;
  -- DS-T2.18 timing: registered copy of the GPIO CS for the high-fanout SPI
  -- DATALOGGER path (gpio→resolution→ds_emio_mux→qspi_datalogger was a long
  -- combinational net, WNS -0.051). Registering it breaks the path; the 1-cycle
  -- (10 ns) skew vs SCLK/MOSI is negligible at SPI's ~µs bit period. The SPI
  -- INJECTOR keeps the unregistered spi0CsGpioW (its path met timing in v9).
  signal spi0CsGpio_r : std_logic := '1';

  -- Bus levels (the actual wire the datalogger sees + the PS reads back via _I)
  signal i2c0BusSclW : std_logic;
  signal i2c0BusSdaW : std_logic;
  signal spi0BusSclkW: std_logic;
  signal spi0BusMosiW: std_logic;
  signal spi0BusMisoW: std_logic;
  signal spi0BusSsW  : std_logic;

  -- Muxed sources feeding capturePin (chosen between PMOD pin and EMIO bus).
  signal srcI2cSclW  : std_logic;
  signal srcI2cSdaW  : std_logic;
  signal srcUartTxW  : std_logic;  -- COMBINATIONAL EMIO UART0 TX (async to clkSys);
                                      -- conditioned by the gather's per-pin glitch_filter
                                      -- (DS-P2.10), not a separate top-level filter.
  signal srcSpiSsW   : std_logic;
  signal srcSpiMosiW : std_logic;
  signal srcSpiMisoW : std_logic;
  signal srcSpiSclkW : std_logic;

  ---------------------------------------------------------------------------
  -- DS-P2.51 Phase 2: I2C/SPI injector responders.
  --
  -- Each injector wraps the matching slave block with a regbank-fed TX
  -- FIFO. The slave drives its half of the bus open-drain (I2C) or
  -- push-pull (SPI MISO when CS asserted); the bus model below combines
  -- master + responder drives into the resolved `*_bus_*` signals.
  ---------------------------------------------------------------------------
  -- I2C injector
  signal i2cInjControlW  : std_logic_vector(31 downto 0);
  signal i2cInjDatainW   : std_logic_vector(31 downto 0);
  signal i2cInjDatainVld : std_logic;
  signal i2cInjStatusW   : std_logic_vector(31 downto 0);
  signal i2cInjSdaOW    : std_logic;
  signal i2cInjSdaTW    : std_logic;

  -- SPI injector
  signal spiInjControlW  : std_logic_vector(31 downto 0);
  signal spiInjDatainW   : std_logic_vector(31 downto 0);
  signal spiInjDatainVld : std_logic;
  signal spiInjStatusW   : std_logic_vector(31 downto 0);
  signal spiInjMisoOW   : std_logic;
  signal spiInjMisoTW   : std_logic;

  -- DS-T9 / DS-T2.11: EMIO-loop REA probe word (32 bits) + regbank tap.
  -- The probe_word spans the full EMIO loopback seam (PS master out,
  -- injector drive-back, PS read-in, muxed datalogger sources, mux sel, framer
  -- liveness). It feeds BOTH the rr_rea_xilinx7 REA core (cycle-accurate JTAG
  -- waveform) and the EMIO_PROBE regbank RO slot (static AXI/devmem snapshot —
  -- only the low 31 bits, so sticky&probe stays in one 32-bit reg; the new
  -- SPI SS read-in leg is REA-capture-only).
  --
  -- DS-T9 widening (2026-05-31): bit 31 adds the SPI SS read-in (spi0BusSsW)
  -- — the most diagnostic still-unprobed read-in leg: it confirms chip-select
  -- reaches the bus the SPI injector samples ("does the injector get
  -- triggered"). CAPPED AT 32 BITS: rr_rea_xilinx7's trigger value/mask are
  -- 32-bit JTAG regs (rr_rea_regbank trig_value_r), so G_SAMPLE_W must be <= 32
  -- — G_SAMPLE_W=35 failed synth with [Synth 8-11324] array-index-out-of-range
  -- (RTL-P2.658). The SPI SCLK/MOSI + UART RX read-in legs are deferred until
  -- the IP supports wider triggers.
  -- NOTE: I2C SCL/SDA and SPI MISO read-in legs are NOT added — u_bd's *_I
  -- ports are fed by the resolved i2c0_bus_*_w / spi0BusMisoW nets, which
  -- bits 4/3/11 ALREADY probe (I2C0_SCL_I=>i2c0BusSclW,
  -- SPI0_MISO_I=>spi0BusMisoW). Re-probing them would be duplication.
  signal emioProbeWord  : std_logic_vector(31 downto 0);
  signal reaTriggerOut  : std_logic;
  signal reaTrigSticky_r  : std_logic := '0';
  -- DS-P3.56 P3: the DDR-commit REA's BSCANE2 tap, routed to the jtag_datalogger
  -- so it watches the live USER1 scan (datalogger-watching-REA bring-up).
  signal reaTapTck      : std_logic;
  signal reaTapTms      : std_logic;
  signal reaTapTdi      : std_logic;
  signal reaTapTdo      : std_logic;

  -- ── DS-T2.18 DDR-commit instrumentation ──────────────────────────────────
  -- Diagnoses why frames enqueue (RING_WRITE_PTR advances on framerOutValid)
  -- but never land in DRAM (cold-cache DRAM read = 100% zero). Three observers:
  --   1. clkDdr liveness: a free-running divider in the clkDdr (fclk_clk1,
  --      125 MHz) domain — deliberately NOT reset by rstDdr, so it ticks even
  --      if rstDdr is stuck. CDC'd to clkSys + edge-counted → CLK_DDR_TICKS.
  --      Distinguishes "dead clock" (count stuck 0) from "stuck reset".
  --   2. rstDdr observed in clkSys: live state + a sticky "ever deasserted"
  --      flag (persistent from config) → DDR_RESET_STATUS.
  --   3. The HP0 write handshake on a clkDdr-clocked REA core (repurposes the
  --      single USER1 BSCANE2 chain — rr's xsdb capture path is USER1-only).
  attribute async_reg : string;
  attribute altera_attribute : string;
  -- clkDdr-domain free-running liveness divider (init-valued, no reset).
  signal clkDdrDiv_r       : unsigned(7 downto 0) := (others => '0');
  signal clkDdrToggle_r    : std_logic := '0';
  -- clkSys-side synchroniser + edge counter for the toggle.
  signal clkDdrTglSync_r    : std_logic_vector(1 downto 0) := (others => '0');
  attribute async_reg of clkDdrTglSync_r : signal is "TRUE";
  attribute altera_attribute of clkDdrTglSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  signal clkDdrTglSyncD_r  : std_logic := '0';
  signal clkDdrLiveCnt_r    : unsigned(31 downto 0) := (others => '0');
  -- rstDdr observed in clkSys: 2-FF sync (init reset-asserted) + sticky.
  signal rstDdrSync_r        : std_logic_vector(1 downto 0) := (others => '1');
  attribute async_reg of rstDdrSync_r : signal is "TRUE";
  attribute altera_attribute of rstDdrSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  signal rstDdrEverDeassert_r : std_logic := '0';
  -- clkDdr-domain benign power-on reset for the REA core (rstSys synced into
  -- clkDdr — NOT the suspect rstDdr, so a stuck rstDdr can't blind the REA).
  signal rstSysInDdr_r      : std_logic_vector(1 downto 0) := (others => '1');
  attribute async_reg of rstSysInDdr_r : signal is "TRUE";
  attribute altera_attribute of rstSysInDdr_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  -- DS-T2.34: i2c REA probe word (re-repurposes the single USER1 REA core back
  -- to the i2c seam + slave FSM, on clkSys). Captures the real bus SCL/SDA, the
  -- injector drive/release, and the slave's bit counter + detected edges + FSM
  -- state — to localise the premature-SDA-release / SCL-miscount that fails ~27%
  -- of multi-byte master reads on silicon (sim is 9/9). LSB-first layout matches
  -- debug/i2c_seam.yml.
  signal i2cSlaveDbgW : std_logic_vector(19 downto 0);
  signal i2cDbgFifoW  : std_logic_vector(15 downto 0);  -- DS-T2.34 FIFO internals
  signal i2cDbgShiftW : std_logic_vector(7 downto 0);   -- DS-T2.34 slave latched byte
  signal i2cDbg2W      : std_logic_vector(7 downto 0);   -- DS-T2.34 bail-decision conds


  -- ── DS-T2.20 / DS-T1.21: DMA commit-progress observability (PS-LOOP-REQ-9) ─
  -- The DMA write (commit) address from ddr_stream_axi.wr_commit_addr_o and its
  -- write-idle flag — so the PS RingOracle can walk the ring up to the COMMIT
  -- point, not its own enqueue counter (RING_WRITE_PTR), and know when the DMA
  -- has caught up. wr_commit_addr is clkDdr-domain (native to the REA).
  signal ddrWrCommitAddr   : std_logic_vector(31 downto 0);  -- clkDdr
  signal ddrWriteIdle       : std_logic;                       -- from ddr_stream
  -- DS-P2.167: ddrWriteIdle is a clkSys signal (not upBusBusyCdc), but
  -- pr_wp_sticky samples it on clkDdr. 2-FF sync into clkDdr with ASYNC_REG.
  signal ddrWriteIdleDdrSync_r : std_logic_vector(1 downto 0) := (others => '1');
  attribute async_reg of ddrWriteIdleDdrSync_r : signal is "TRUE";
  attribute altera_attribute of ddrWriteIdleDdrSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  -- clkSys observers for the regbank: write_idle (clean 1-bit CDC) + a toggle
  -- handshake for ddr_commit_addr (DS-T1.21). Instead of an incoherent plain
  -- 2-FF across 32 bits, commitAddrHeldDdr_r is held stable in clkDdr while
  -- a toggle handshake synchronizes req/ack across domains, ensuring coherent,
  -- skew-free 32-bit sampling into ddrCommitAddrSys_r (RING_COMMIT_PTR).
  signal ddrWriteIdleSync_r  : std_logic_vector(1 downto 0) := (others => '0');
  attribute async_reg of ddrWriteIdleSync_r : signal is "TRUE";
  attribute altera_attribute of ddrWriteIdleSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";

  signal commitAddrHeldDdr_r : std_logic_vector(31 downto 0) := (others => '0');
  signal commitReqTglDdr_r   : std_logic := '0';
  signal commitAckSyncDdr_r  : std_logic_vector(1 downto 0) := (others => '0');
  attribute async_reg of commitAckSyncDdr_r : signal is "TRUE";
  attribute altera_attribute of commitAckSyncDdr_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";

  signal commitReqSyncSys_r  : std_logic_vector(1 downto 0) := (others => '0');
  attribute async_reg of commitReqSyncSys_r : signal is "TRUE";
  attribute altera_attribute of commitReqSyncSys_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  signal commitAckTglSys_r   : std_logic := '0';
  signal ddrCommitAddrSys_r  : std_logic_vector(31 downto 0) := (others => '0');

  -- ── DS-T1.13: write-plane ARMING observability (rr_ddr_stream 0.3.2 vs 0.3.1) ─
  -- The DS-T1.12 wedge (RING_COMMIT_PTR stuck at 0, DDR_RESET_STATUS write_idle=1,
  -- no AW ever issued) is proven on silicon by A/B but does NOT reproduce in sim.
  -- Per the sim-pass/silicon-fail rule the mechanism must be OBSERVED, so tap the
  -- uploader's arming path: the CDC empty/full flags it uses to decide there is
  -- data to write (ddr_csr_o, registered in clkSys), the raw plane reset/CS
  -- state (dbg_reset_status_o), and STICKY "ever happened since rstDdr" latches
  -- for the AW/W/B handshake + write-active. A single stuck bit here (e.g.
  -- chip_empty never falling, or aw_valid never seen) names the first divergence
  -- vs the 0.3.1 control. The stickies encode the whole power-on→first-ingress
  -- history in ONE clkSys read, so the A/B is a register compare over the proven
  -- devmem channel (DDR_RESET_STATUS upper bits) rather than a live REA trace
  -- whose Altera readback is UNCONFIRMED (rea-issp Rung 0b, hw-bitstream-confirm
  -- is Xilinx-only). The full word is ALSO routed to the clkSys REA (rea_probe).
  signal ddrCsrW            : rr.ddr_stream_pkg.fifo_csr_t;   -- clkSys (registered in IP)
  -- ddrDbgResetStatus is the clkDdr raw {pipeBusy,pipeBusyDdr,uploader_cs,downloader_cs}
  signal ddrDbgResetStatus : std_logic_vector(3 downto 0);
  -- DS-P2.498: the rr_ddr_stream version_o (C_DDR_STREAM_VERSION) of the body this image elaborates;
  -- 0 when G_DDR_BACKEND elaborates no DDR stream body.
  signal ddrStreamVersion  : std_logic_vector(31 downto 0);
  -- clkDdr sticky "seen since rstDdr" arming latches (set-once, hold to reset)
  signal awValidSeenDdr_r    : std_logic := '0';   -- axiH2c.AWVALID ever '1'  ("first-write arm")
  signal awHsSeenDdr_r       : std_logic := '0';   -- AWVALID & AWREADY ever (first AW accepted)
  signal wValidSeenDdr_r     : std_logic := '0';   -- axiH2c.WVALID ever '1'
  signal bValidSeenDdr_r     : std_logic := '0';   -- axiC2h.BVALID ever '1' (write response returned)
  signal wrActiveSeenDdr_r   : std_logic := '0';   -- ddrWriteIdle ever '0' (DMA ever initiated)
  signal wrErrSeenDdr_r      : std_logic := '0';   -- BVALID & BRESP/=OKAY ever
  -- clkSys scalar 2-FF syncs of the (monotonic-level) stickies + raw dbg bits (DS-T1.21).
  -- Each independent diagnostic wire uses an isolated 2-flop shift register to avoid
  -- multi-bit ASYNC_REG vector hazards.
  signal awValidSeenSync_r : std_logic_vector(1 downto 0) := (others => '0');
  signal awHsSeenSync_r    : std_logic_vector(1 downto 0) := (others => '0');
  signal wValidSeenSync_r  : std_logic_vector(1 downto 0) := (others => '0');
  signal bValidSeenSync_r  : std_logic_vector(1 downto 0) := (others => '0');
  signal wrActiveSeenSync_r: std_logic_vector(1 downto 0) := (others => '0');
  signal wrErrSeenSync_r   : std_logic_vector(1 downto 0) := (others => '0');
  attribute async_reg of awValidSeenSync_r : signal is "TRUE";
  attribute altera_attribute of awValidSeenSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of awHsSeenSync_r    : signal is "TRUE";
  attribute altera_attribute of awHsSeenSync_r    : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of wValidSeenSync_r  : signal is "TRUE";
  attribute altera_attribute of wValidSeenSync_r  : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of bValidSeenSync_r  : signal is "TRUE";
  attribute altera_attribute of bValidSeenSync_r  : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of wrActiveSeenSync_r: signal is "TRUE";
  attribute altera_attribute of wrActiveSeenSync_r: signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of wrErrSeenSync_r   : signal is "TRUE";
  attribute altera_attribute of wrErrSeenSync_r   : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  signal wpSeenSync_r         : std_logic_vector(5 downto 0) := (others => '0');

  -- DS-P2.167: dbg_reset_status synchronizers into clkSys — one chain per async
  -- source to eliminate CDC-11 launch flop fan-out and Quartus CDC-50012
  -- multi-clock domain synchronizer violations:
  --   * pipeBusy (bit 3): native clkSys; 1-FF register in clkSys (no ASYNC_REG)
  --   * pipeBusyDdr (bit 2): native clkDdr; dedicated 2-FF sync chain into clkSys
  --   * CS (bits 1..0): single 2-FF chain into clkSys prevents launch flop
  --     fan-out to 2 chains.
  -- DS-P3.196: since rr_ddr_stream 0.3.4 (DDR-T2.17) the IP drives the CS bit
  -- combinationally (uploader_cs_r and not pipeBusyDdr), so it is registered once
  -- in clkDdr (wpDbgCsDdr_r) before the crossing. Without that flop the AND
  -- feeds the synchronizer's first stage directly (Vivado CDC-10).
  signal wpDbgPipeBusy_r    : std_logic := '0';
  signal wpDbgPbusyDdrMeta_r : std_logic := '0';
  signal wpDbgPbusyDdrSync_r : std_logic := '0';
  signal wpDbgCsDdr_r       : std_logic := '0';  -- clkDdr launch flop for the CS crossing
  signal wpDbgCsMeta_r        : std_logic := '0';
  signal wpDbgCsSync_r        : std_logic := '0';
  attribute async_reg of wpDbgPbusyDdrMeta_r : signal is "TRUE";
  attribute altera_attribute of wpDbgPbusyDdrMeta_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of wpDbgPbusyDdrSync_r : signal is "TRUE";
  attribute altera_attribute of wpDbgPbusyDdrSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of wpDbgCsMeta_r        : signal is "TRUE";
  attribute altera_attribute of wpDbgCsMeta_r        : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of wpDbgCsSync_r        : signal is "TRUE";
  attribute altera_attribute of wpDbgCsSync_r        : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";

  signal wpDbgSync          : std_logic_vector(3 downto 0) := (others => '0');
  signal writePlaneDbgWord : std_logic_vector(31 downto 0);  -- clkSys REA/telemetry word

  -- DS-P3.71 / DS-T1.21 CDC: 2-FF sync for the async injected-SPI source feeding the clkSys
  -- edge dataloggers (emioMuxSel bit[3] self-test path). edge_datalogger samples
  -- EDGE_IN directly, so without this the src_spi_* → edge_detector arc is an
  -- unconstrained CDC that closed only marginally (+0.011 ns). Metastability is
  -- contained here; the async crossing is declared via set_false_path in timing.xdc.
  -- Each independent SPI line uses an isolated scalar 2-flop shift register (DS-T1.21).
  signal spiEdgeSclkSync_r : std_logic_vector(1 downto 0) := (others => '0');
  signal spiEdgeMosiSync_r : std_logic_vector(1 downto 0) := (others => '0');
  signal spiEdgeMisoSync_r : std_logic_vector(1 downto 0) := (others => '0');
  signal spiEdgeSsSync_r   : std_logic_vector(1 downto 0) := (others => '0');
  signal spiEdgeSync_r      : std_logic_vector(3 downto 0) := (others => '0');
  attribute async_reg of spiEdgeSclkSync_r : signal is "TRUE";
  attribute altera_attribute of spiEdgeSclkSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of spiEdgeMosiSync_r : signal is "TRUE";
  attribute altera_attribute of spiEdgeMosiSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of spiEdgeMisoSync_r : signal is "TRUE";
  attribute altera_attribute of spiEdgeMisoSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of spiEdgeSsSync_r   : signal is "TRUE";
  attribute altera_attribute of spiEdgeSsSync_r   : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";

  -- DS-P3.69 / DS-T1.21: 2-FF ASYNC_REG sync for the injected I2C SCL/SDA feeding
  -- EDGE0/EDGE1 (emioMuxSel bit[4]) — real Edge Detector edges → RouteWave
  -- sigrok i2c decode. Bit order {sda,scl} = i2cEdgeSync_r(1..0).
  -- Each line uses an isolated scalar 2-flop shift register (DS-T1.21).
  signal i2cEdgeSel         : std_logic;
  signal i2cEdgeSclSync_r  : std_logic_vector(1 downto 0) := (others => '0');
  signal i2cEdgeSdaSync_r  : std_logic_vector(1 downto 0) := (others => '0');
  signal i2cEdgeSync_r      : std_logic_vector(1 downto 0) := (others => '0');
  attribute async_reg of i2cEdgeSclSync_r : signal is "TRUE";
  attribute altera_attribute of i2cEdgeSclSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of i2cEdgeSdaSync_r : signal is "TRUE";
  attribute altera_attribute of i2cEdgeSdaSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";

  -- DS-T3.5 dogfood: route the UART0_TX line into EDGE0 (id=1) so the edge
  -- datalogger captures the RAW UART waveform → RouteWave EdgeStreams + host-side
  -- sigrok UART decode, to inspect the real silicon edges that drive the
  -- spurious parity_error (HW-only, unmodeled by the clean BFM). emioMuxSel
  -- bit[5]=1 engages it (highest priority on EDGE0, > I2C/SPI self-test).
  signal uartEdgeSel    : std_logic;
  signal uartEdgeMeta_r : std_logic := '0';
  signal uartEdgeSync_r : std_logic := '0';
  attribute async_reg of uartEdgeMeta_r : signal is "TRUE";
  attribute altera_attribute of uartEdgeMeta_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of uartEdgeSync_r : signal is "TRUE";
  attribute altera_attribute of uartEdgeSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";

  -- DS-P3.107 / DS-T1.21 debug: dual edge-capture of the CAN-FD bus to localize the silicon-
  -- only fixed-stuff CAPTURE defect. EDGE0(id=1) ← canBusW (RX: the exact
  -- wired-AND line the protocol datalogger id20 samples); EDGE1(id=2) ← ctuATxW
  -- (TX: CTU-A's transmitter, frame1's source). Raw edges = decode-independent
  -- ground truth → offline can_ctu_oracle gives the TRUE sc/CRC to compare vs the
  -- protocol datalogger's reported sc/Cap17, splitting a front-end/sampling fault
  -- from a destuff/capture fault. emioMuxSel bit[6]=1 engages it (highest
  -- priority on EDGE0/EDGE1). Both sources are clkSys-domain (CTU aclk=clkSys,
  -- the bus is fabric) so the 2-FF is strictly belt-and-braces, kept for the
  -- uniform CDC discipline. Bit order {tx=ctu_a, rx=bus} = canEdgeSync_r(1..0).
  -- Each line uses an isolated scalar 2-flop shift register (DS-T1.21).
  signal canEdgeSel        : std_logic;
  signal canEdgeRxSync_r  : std_logic_vector(1 downto 0) := (others => '0');
  signal canEdgeTxSync_r  : std_logic_vector(1 downto 0) := (others => '0');
  signal canEdgeSync_r     : std_logic_vector(1 downto 0) := (others => '0');
  attribute async_reg of canEdgeRxSync_r : signal is "TRUE";
  attribute altera_attribute of canEdgeRxSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";
  attribute async_reg of canEdgeTxSync_r : signal is "TRUE";
  attribute altera_attribute of canEdgeTxSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";

  -- DS-P3.166 / DS-T1.21: 2-FF synchronizer for the async EMIO / PMOD pin probe
  -- word before sampling into telemetryIn(EMIO_PROBE) (Finding F5). Prevents
  -- metastability from raw JA[*], JB[*] and PS7 EMIO pins reaching the AXI-Lite
  -- regbank. The 31 probe bits are independent status lines (no word coherence
  -- is claimed), so each bit gets its own scalar 2-flop shift register.
  type t_emio_probe_sync is array (30 downto 0) of std_logic_vector(1 downto 0);
  signal emioProbeSync_r : t_emio_probe_sync := (others => (others => '0'));
  signal emioProbeSyncW : std_logic_vector(30 downto 0);
  attribute async_reg of emioProbeSync_r : signal is "TRUE";
  attribute altera_attribute of emioProbeSync_r : signal is
    "-name ALLOW_REGISTER_RETIMING OFF; -name DONT_MERGE_REGISTER ON";

  -- DS-T2.26 probe: discriminate where the in-band loss frame is lost on silicon.
  signal emitValidCnt_r : unsigned(31 downto 0) := (others => '0');  -- cycles err_fr_valid=1
  signal emitDoneCnt_r  : unsigned(31 downto 0) := (others => '0');  -- emitter→framer handshakes

  -- DDR ring write counter (DS-P3.27 Phase B). With the zs_msg_framer
  -- in the loop (DS-P3.28 v1), each datalogger message produces a 6-word
  -- frame (5 header words + 1 payload word), so the counter advances
  -- by 6 per source message. PS reads RING_WRITE_PTR, computes byte
  -- offset = (count * 4) mod RING_BYTES, and drains zs_msg frames out
  -- of the mmaped ring window.
  signal ringWriteCnt_r : unsigned(31 downto 0) := (others => '0');
  signal ddrBackpressureCnt_r : unsigned(31 downto 0) := (others => '0');  -- DS-T2.22 mech B
  -- DS-P3.91: burst arbiter grant counter. The regbank ARB_GRANT_CNT slot
  -- was undriven (read the ROM-init 0). Counts gather burst-arbiter GRANTS — the
  -- valid&&ready handshakes (doutValid & doutReq). NOT raw valid cycles:
  -- the arbiter HOLDS valid until the downstream READY accepts (datalogger_gather
  -- comment "IN_READY drops and the burst arbiter holds"), so counting valid
  -- alone would over-count one grant as many.
  signal arbGrantCnt_r : unsigned(31 downto 0) := (others => '0');

  -- ── DS-P3.60: ring-fill watermark IRQ (hysteresis, drives IRQ_F2P[0]) ──────
  -- The PoC drain is polled (DS-P2.59 SW read pointer). DS-T2.22 made the
  -- eventual ring-full loss VISIBLE after the fact; DS-P3.60 raises an
  -- out-of-band PL→PS interrupt at a HIGH watermark (75% full) so the PS
  -- drains BEFORE overflow — early warning, not a post-mortem counter.
  --
  -- Schmitt-trigger (two watermarks) to avoid interrupt thrash: the alarm
  -- LATCH sets when fill crosses HIGH (75%) and clears ONLY when the consumer
  -- has drained back below LOW (50%). So one fill excursion = exactly one
  -- interrupt episode; the line stays asserted through the whole drain and
  -- re-arms only after a deep (≥25% headroom) drain. Level-sensitive (GIC
  -- <0 29 4> = level-high) so a slow PS can never miss the edge.
  --
  -- fill = (commit_off - read_off) mod RING_BYTES, both taken as the low
  -- G_DDR_WIN_WIDTH bits (G_DDR_BASE_ADDR = 0x1000_0000 is exactly 2^28-
  -- aligned, so the low 28 bits of the absolute commit address ARE the
  -- ring-relative offset; same frame as the SW-written RING_READ_PTR). The
  -- watermark + hysteresis FSM lives in the i_ring_watermark instance below.
  signal ringAlarmW     : std_logic;                       -- live alarm level
  signal ringAlarmCntW : std_logic_vector(31 downto 0);   -- # excursions ≥ HIGH
  signal ringFillW      : std_logic_vector(G_DDR_WIN_WIDTH - 1 downto 0);
  signal ringAlarmIrq   : std_logic_vector(0 downto 0);    -- → IRQ_F2P[0]

  -- zs_msg_framer wiring (DS-P3.28 v1). Datalogger-source tagging is
  -- placeholder: datalogger_id is a per-frame counter, domain is SYS.
  -- DS-P3.29 (2026-05-17) — landed: per-source (datalogger_id, msg_type)
  -- threaded through the arbiter chain. Frames now land on
  -- per-protocol channels in RouteWave instead of the generic
  -- pl_heartbeat lane.
  signal framerInValid    : std_logic;
  signal framerInReady    : std_logic;
  signal framerOutData    : std_logic_vector(31 downto 0);
  signal framerOutValid   : std_logic;
  signal timestamp64        : std_logic_vector(63 downto 0);

  -- DS-P2.47 Phase B2 step 3: variable-payload framer + EDGE_BATCH path.
  -- The framer is now configured for up to G_PAYLOAD_WORDS_MAX = 32 words
  -- per frame. A 2:1 mux at its input picks between:
  --   * the non-EDGE single-word pass-through (datalogger_gather → framer),
  --   * the edge_batcher_aggregator's variable-N batches (DOMAIN_EDGE
  --     events accumulated by per-channel edge_batchers).
  constant C_PAYLOAD_WORDS_MAX : integer := 32;

  -- DS-P3.50: the edge aggregator no longer demuxes EV_WORD[31:27] directly as
  -- the batcher index (which forced max(edge id)+1 = 7 batchers with 0/4/5 dead,
  -- DS-T10). It now maps the SPARSE global ids (1,2,3,6) onto C_EDGE_DATALOGGERS
  -- DENSE batchers via G_CHANNEL_IDS => C_EDGE_IDS_FLAT_W — exactly 4 batchers,
  -- no dead ones, ~2.7k LUTs reclaimed, and the dead-batcher[4] WNS path gone.

  -- Gather output classifier: msg_type[11:8] = DOMAIN_EDGE (0x6) routes
  -- the event to the aggregator; everything else bypasses to the framer.
  signal gatherIsEdgeW   : std_logic;
  signal gatherToAggVW  : std_logic;   -- valid → aggregator
  signal gatherToFrVW   : std_logic;   -- valid → non-EDGE pass-through

  -- Aggregator handshake + outputs.
  signal aggEvReadyW     : std_logic;
  signal aggFrValidW     : std_logic;
  signal aggFrReadyW     : std_logic;
  signal aggFrDataloggerIdW : std_logic_vector(7  downto 0);
  signal aggFrMsgClassW  : std_logic_vector(7  downto 0);
  signal aggFrMsgTypeW   : std_logic_vector(15 downto 0);
  signal aggFrFlagsW      : std_logic_vector(15 downto 0);
  signal aggFrTimestampW  : std_logic_vector(63 downto 0);
  signal aggFrPayloadW    : std_logic_vector(C_PAYLOAD_WORDS_MAX*32 - 1 downto 0);
  signal aggFrWordsW      : std_logic_vector(7  downto 0);

  -- Non-EDGE pass-through tuple (gather output, zero-padded to the wide
  -- framer PAYLOAD width).
  signal nonedgeReadyW     : std_logic;
  signal nonedgePayloadW   : std_logic_vector(C_PAYLOAD_WORDS_MAX*32 - 1 downto 0);

  -- 2:1 arb output → framer input. Aggregator wins on tie (its batches
  -- are rarer than per-event non-EDGE traffic; a starvation guard would
  -- be a follow-up if a hostile EDGE workload monopolises the framer).
  signal framerDataloggerW    : std_logic_vector(7  downto 0);
  signal framerMsgClassW  : std_logic_vector(7  downto 0);
  signal framerMsgTypeW   : std_logic_vector(15 downto 0);
  signal framerFlagsW      : std_logic_vector(15 downto 0);
  signal framerTimestampW  : std_logic_vector(63 downto 0);
  signal framerPayloadW    : std_logic_vector(C_PAYLOAD_WORDS_MAX*32 - 1 downto 0);
  signal framerWordsLiveW : std_logic_vector(7  downto 0);

  -- DS-P3.70 piece 3: in-band error-event emitter — the 3rd (top-priority)
  -- framer input. Coalesces ERR_CNT_EDGE deltas into rate-limited SEV_ERROR
  -- frames (edge internal-FIFO-overflow lost_count) so RouteWave can mark the
  -- loss inline. Error frames are rare + important → win the framer arbitration.
  signal errFrValidW      : std_logic;
  signal errFrReadyW      : std_logic;
  signal errFrDataloggerIdW : std_logic_vector(7  downto 0);
  signal errFrMsgClassW  : std_logic_vector(7  downto 0);
  signal errFrMsgTypeW   : std_logic_vector(15 downto 0);
  signal errFrFlagsW      : std_logic_vector(15 downto 0);
  signal errFrTimestampW  : std_logic_vector(63 downto 0);
  signal errFrPayload32W  : std_logic_vector(31 downto 0);
  signal errFrWordsW      : std_logic_vector(7  downto 0);

  -- DS-T3.18: per-EDGE-instance running loss counters from the gather (channel k
  -- in bits [(k+1)*32-1 : k*32]). Each feeds a per-channel emitter inside the
  -- error_event_bank so the in-band loss frame names the overflowing channel.
  signal edgeErrCntsW     : std_logic_vector(C_EDGE_DATALOGGERS*32-1 downto 0);

  -- DS-P3.117 piece 4: in-band max-frequency bank — the 4th framer input. Per
  -- EDGE channel, watches the gather's re-exported min-interval tap and emits an
  -- INFO | DOMAIN_EDGE | EVT_EDGE_MAXFREQ frame (2-word payload) naming the
  -- channel whose min just got smaller (or was re-armed via CONFIG[2]). Mirrors
  -- the error_event_bank precedent; lowest framer priority (the running min is
  -- not loss-critical). Payload is 64 bits (word1|word0), unlike the error path's
  -- 32-bit single word.
  signal edgeMaxIvalsW    : std_logic_vector(C_EDGE_DATALOGGERS*C_EDGE_MAXFREQ_WIDTH-1 downto 0);
  signal edgeMaxNewW      : std_logic_vector(C_EDGE_DATALOGGERS-1 downto 0);
  signal mfFrValidW       : std_logic;
  signal mfFrReadyW       : std_logic;
  signal mfFrDataloggerIdW  : std_logic_vector(7  downto 0);
  signal mfFrMsgClassW   : std_logic_vector(7  downto 0);
  signal mfFrMsgTypeW    : std_logic_vector(15 downto 0);
  signal mfFrFlagsW       : std_logic_vector(15 downto 0);
  signal mfFrTimestampW   : std_logic_vector(63 downto 0);
  signal mfFrPayload64W   : std_logic_vector(63 downto 0);
  signal mfFrWordsW       : std_logic_vector(7  downto 0);

  -- Pack the per-EDGE-channel device ids into the flat generic the
  -- error_event_bank expects (channel k id → bits [(k+1)*8-1 : k*8]).
  function f_edge_ids_flat return std_logic_vector is
    variable v : std_logic_vector(C_EDGE_DATALOGGERS*8-1 downto 0) := (others => '0');
  begin
    for k in 0 to C_EDGE_DATALOGGERS-1 loop
      v((k+1)*8-1 downto k*8) := std_logic_vector(to_unsigned(C_EDGE_IDS(k), 8));
    end loop;
    return v;
  end function f_edge_ids_flat;
  constant C_EDGE_IDS_FLAT_W : std_logic_vector(C_EDGE_DATALOGGERS*8-1 downto 0)
                             := f_edge_ids_flat;

  -- Compile-time ring locator constants exposed to PS firmware via the
  -- regbank RO slots (RING_BASE_LOW/HIGH, RING_BYTES). Derived from
  -- generics; SW doesn't need a recompile when the ring moves or
  -- resizes — it just re-reads these slots after a bitstream load.
  constant C_RING_BASE_LOW  : std_logic_vector(31 downto 0)
    := std_logic_vector(G_DDR_BASE_ADDR);
  constant C_RING_BASE_HIGH : std_logic_vector(31 downto 0)
    := (others => '0');  -- Zynq-7: 32-bit physical address space
  constant C_RING_BYTES     : std_logic_vector(31 downto 0)
    := std_logic_vector(to_unsigned(2**G_DDR_WIN_WIDTH, 32));

begin

  ---------------------------------------------------------------------------
  -- Clock / reset distribution. fclk_clk0 is the single fabric clock;
  -- fclk_aresetn is the active-low synchronous reset out of the BD's
  -- proc_sys_reset. rr-ddr-stream uses a single clock (sys==ddr).
  ---------------------------------------------------------------------------
  clkSys <= CLK_SYS_I;
  -- DS-P2.153 (PF-F0 100 MHz): rstSys is consumed SYNCHRONOUSLY by ~20k
  -- fabric loads, and on the PolarFire fit the single upstream reset flop's
  -- fan-out net was the measured −2.70 ns worst class (the late reset sat
  -- inside every sync-reset data mux from the batchers' payload_buf to the
  -- gather FIFOs and the framer). Register the incoming reset ONCE here —
  -- inside the hierarchy that owns the loads, so synthesis CAN replicate it
  -- (syn_maxfan; a hint outside the core cannot replicate across the port
  -- boundary) — and fan the whole core from the registered copy. The entire
  -- core sees reset assert/deassert uniformly one clkSys cycle later;
  -- replica skew is irrelevant for a synchronous reset. Init '1' = core
  -- powers up in reset. Behaviour-guarded by the DE25/Zynq baselines.
  pr_rst_sys_reg : process(CLK_SYS_I)
  begin
    if rising_edge(CLK_SYS_I) then
      rstSysQ_r <= RST_SYS_I;
    end if;
  end process pr_rst_sys_reg;
  rstSys <= rstSysQ_r;
  clkDdr <= CLK_DDR_I;
  rstDdr <= RST_DDR_I;

  gp0Awaddr <= S_AXIL_AWADDR_I;
  gp0Awprot <= S_AXIL_AWPROT_I;
  gp0Awvalid <= S_AXIL_AWVALID_I;
  S_AXIL_AWREADY_O <= gp0Awready;
  gp0Wdata <= S_AXIL_WDATA_I;
  gp0Wstrb <= S_AXIL_WSTRB_I;
  gp0Wvalid <= S_AXIL_WVALID_I;
  S_AXIL_WREADY_O <= gp0Wready;
  S_AXIL_BRESP_O <= gp0Bresp;
  S_AXIL_BVALID_O <= gp0Bvalid;
  gp0Bready <= S_AXIL_BREADY_I;
  gp0Araddr <= S_AXIL_ARADDR_I;
  gp0Arprot <= S_AXIL_ARPROT_I;
  gp0Arvalid <= S_AXIL_ARVALID_I;
  S_AXIL_ARREADY_O <= gp0Arready;
  S_AXIL_RDATA_O <= gp0Rdata;
  S_AXIL_RRESP_O <= gp0Rresp;
  S_AXIL_RVALID_O <= gp0Rvalid;
  gp0Rready <= S_AXIL_RREADY_I;

  canfd0ApbPaddrW <= CANFD0_APB_PADDR_I;
  canfd0ApbPenableW <= CANFD0_APB_PENABLE_I;
  canfd0ApbPselW(0) <= CANFD0_APB_PSEL_I;
  canfd0ApbPwriteW <= CANFD0_APB_PWRITE_I;
  canfd0ApbPwdataW <= CANFD0_APB_PWDATA_I;
  CANFD0_APB_PRDATA_O <= canfd0ApbPrdataW;
  CANFD0_APB_PREADY_O <= canfd0ApbPreadyW(0);
  CANFD0_APB_PSLVERR_O <= canfd0ApbPslverrW(0);
  canfd1ApbPaddrW <= CANFD1_APB_PADDR_I;
  canfd1ApbPenableW <= CANFD1_APB_PENABLE_I;
  canfd1ApbPselW(0) <= CANFD1_APB_PSEL_I;
  canfd1ApbPwriteW <= CANFD1_APB_PWRITE_I;
  canfd1ApbPwdataW <= CANFD1_APB_PWDATA_I;
  CANFD1_APB_PRDATA_O <= canfd1ApbPrdataW;
  CANFD1_APB_PREADY_O <= canfd1ApbPreadyW(0);
  CANFD1_APB_PSLVERR_O <= canfd1ApbPslverrW(0);

  axiC2h <= M_AXI_C2H_I;
  M_AXI_H2C_O <= axiH2c;

  -- DS-P2.126: bits [11:8] steer the internal (non-PMOD) source from the
  -- legacy emio_* legs onto the MSS fabric peripherals. Cleared, every
  -- assignment below is the pre-DS-P2.126 connection.
  mssI2cSel  <= regsOutLocal(C_INDEX_EMIO_MUX_SEL/4).data(8);
  mssUartSel <= regsOutLocal(C_INDEX_EMIO_MUX_SEL/4).data(9);
  mssSpiSel  <= regsOutLocal(C_INDEX_EMIO_MUX_SEL/4).data(10);
  mssCanSel  <= regsOutLocal(C_INDEX_EMIO_MUX_SEL/4).data(11);
  -- MSS SPI master: OE=1 drives the pin, OE=0 parks CLK low / DO low / SS high.
  mssSpiClkW <= MSS_SPI_CLK_I when MSS_SPI_CLK_OE_I = '1' else '0';
  mssSpiDoW  <= MSS_SPI_DO_I  when MSS_SPI_DO_OE_I  = '1' else '0';
  mssSpiSsW  <= MSS_SPI_SS_I  when MSS_SPI_SS_OE_I  = '1' else '1';

  -- DS-P1.90: the EMIO legs as consumed below. A generator leg wins only while
  -- G_STIM_DRIVES_EMIO and that protocol's STIM_*_CONTROL bit[0] are both set.
  stimUartOn <= stimUartControlW(0) when G_STIM_DRIVES_EMIO else '0';
  stimI2cOn  <= stimI2cControlW(0)  when G_STIM_DRIVES_EMIO else '0';
  stimSpiOn  <= stimSpiControlW(0)  when G_STIM_DRIVES_EMIO else '0';
  emioUartTxW    <= stimUartTxW   when stimUartOn = '1' else EMIO_UART_TX_I;
  emioI2cSclOW  <= stimI2cSclOW when stimI2cOn = '1' else EMIO_I2C_SCL_O_I;
  emioI2cSclTW  <= stimI2cSclTW when stimI2cOn = '1' else EMIO_I2C_SCL_T_I;
  emioI2cSdaOW  <= stimI2cSdaOW when stimI2cOn = '1' else EMIO_I2C_SDA_O_I;
  emioI2cSdaTW  <= stimI2cSdaTW when stimI2cOn = '1' else EMIO_I2C_SDA_T_I;
  emioSpiSclkOW <= stimSpiSclkW  when stimSpiOn = '1' else EMIO_SPI_SCLK_O_I;
  emioSpiMosiOW <= stimSpiMosiW  when stimSpiOn = '1' else EMIO_SPI_MOSI_O_I;
  emioSpiSsOW   <= stimSpiSsW    when stimSpiOn = '1' else EMIO_SPI_SS_O_I;
  -- The SPI datalogger frames on the GPIO chip-select (DS-T2.18), so the
  -- generator's SS drives it too, as the DE25 top's loopback does.
  emioGpioOW     <= stimSpiSsW    when stimSpiOn = '1' else EMIO_GPIO_O_I;
  emioGpioTW     <= '0'              when stimSpiOn = '1' else EMIO_GPIO_T_I;

  uart0TxW <= MSS_UART_TX_I when mssUartSel = '1' else emioUartTxW;
  EMIO_UART_RX_O <= uart0RxW;
  MSS_UART_RX_O <= uart0RxW;
  i2c0SclOW <= '0' when mssI2cSel = '1' else emioI2cSclOW;
  i2c0SclTW <= (not MSS_I2C_SCL_OE_I) when mssI2cSel = '1' else emioI2cSclTW;
  i2c0SdaOW <= '0' when mssI2cSel = '1' else emioI2cSdaOW;
  i2c0SdaTW <= (not MSS_I2C_SDA_OE_I) when mssI2cSel = '1' else emioI2cSdaTW;
  EMIO_I2C_SCL_I_O <= i2c0BusSclW;
  EMIO_I2C_SDA_I_O <= i2c0BusSdaW;
  MSS_I2C_SCL_O <= i2c0BusSclW;
  MSS_I2C_SDA_O <= i2c0BusSdaW;
  spi0SclkOW <= mssSpiClkW when mssSpiSel = '1' else emioSpiSclkOW;
  spi0MosiOW <= mssSpiDoW when mssSpiSel = '1' else emioSpiMosiOW;
  spi0SsOW <= mssSpiSsW when mssSpiSel = '1' else emioSpiSsOW;
  EMIO_SPI_SCLK_I_O <= spi0BusSclkW;
  EMIO_SPI_MOSI_I_O <= spi0BusMosiW;
  EMIO_SPI_MISO_I_O <= spi0BusMisoW;
  EMIO_SPI_SS_I_O <= spi0BusSsW;
  MSS_SPI_DI_O <= spi0BusMisoW;
  -- DS-T2.18: the SPI datalogger frames on the GPIO chip-select, not native SS.
  gpioOW(0) <= mssSpiSsW when mssSpiSel = '1' else emioGpioOW;
  gpioTW(0) <= '0' when mssSpiSel = '1' else emioGpioTW;
  EMIO_GPIO_I_O <= gpioIW(0);
  can0PhyTxW <= MSS_CAN_TX_I when mssCanSel = '1' else EMIO_CAN0_TX_I;
  can1PhyTxW <= EMIO_CAN1_TX_I;
  EMIO_CAN_RX_O <= canBusW;
  MSS_CAN_RX_O <= canBusW;
  IRQ_O <= irqF2pW;

  ---------------------------------------------------------------------------
  -- Datalogger input matrix (DS-P2.51 Phase 1)
  --
  -- Per-protocol 2:1 mux: external PMOD pin vs PS EMIO bus, selected
  -- by emioMuxSel bits 0/1/2 (I2C / UART / SPI). Default = external
  -- (PMOD); set the regbank bit to flip to the EMIO internal-loop.
  -- See header §1 for the slot table.
  --
  -- EMIO bus model (resolved in this block, just below the mux):
  --
  --   * I2C0 — open-drain.  bus = '0' iff the master is actively
  --     pulling the line low (_T='0' AND _O='0'); else '1' (pulled up).
  --     No PL slave in Phase 1, so the only puller is the master itself;
  --     SDA goes back high once master releases. The master's _I leg is
  --     fed from the same bus level so START / addr / NAK timing is real.
  --
  --   * SPI0 — master mode, push-pull. SCLK / MOSI / SS come from the
  --     master; MISO has no driver in Phase 1 (no echo slave), so the
  --     line sits at '0'. The master's MISO_I is wired to '0' too —
  --     spidev reads all zeros, which is the honest answer.
  --
  --   * UART0 — no slave needed (passive datalogger). RX line into PS is
  --     held at idle '1' so the UART controller doesn't see a permanent
  --     break condition.
  ---------------------------------------------------------------------------

  -- ── emioMuxSel tap (low 3 bits of the regbank slot) ────────────────
  emioMuxSel <= regsOutLocal(C_INDEX_EMIO_MUX_SEL/4).data(2 downto 0);

  -- ── EMIO bus resolution + per-protocol source select ─────────────────
  -- Carved into tich.ds_emio_mux (DS-T2.11) so the self-validation loop is
  -- simulatable standalone. The resolved *_bus_w levels feed BOTH the PS
  -- master `_I` legs (u_bd, below) and the injector bus inputs; the src_*_w
  -- muxed sources feed the capturePin assembly. See ds_emio_mux.vhd header.
  i_emio_mux : entity tich.ds_emio_mux
    port map (
      EMIO_MUX_SEL   => emioMuxSel,
      -- external PMOD sources
      PMOD_I2C_SCL   => JA(0),
      PMOD_I2C_SDA   => JA(1),
      PMOD_UART_TX   => JB(0),
      PMOD_SPI_SS    => JA(4),
      PMOD_SPI_MOSI  => JA(5),
      PMOD_SPI_MISO  => JA(6),
      PMOD_SPI_SCLK  => JA(7),
      -- PS EMIO master legs (from the BD)
      UART0_TX       => uart0TxW,
      I2C0_SCL_O     => i2c0SclOW,
      I2C0_SCL_T     => i2c0SclTW,
      I2C0_SDA_O     => i2c0SdaOW,
      I2C0_SDA_T     => i2c0SdaTW,
      SPI0_SCLK_O    => spi0SclkOW,
      SPI0_MOSI_O    => spi0MosiOW,
      SPI0_SS_O      => spi0SsOW,
      SPI0_CS_GPIO   => spi0CsGpio_r,  -- DS-T2.18: SPI datalogger CS = registered GPIO CS (timing)
      -- injector responder drives
      I2C_INJ_SDA_O  => i2cInjSdaOW,
      I2C_INJ_SDA_T  => i2cInjSdaTW,
      SPI_INJ_MISO_O => spiInjMisoOW,
      SPI_INJ_MISO_T => spiInjMisoTW,
      -- resolved bus levels (→ u_bd `_I` legs + injector bus inputs)
      I2C0_BUS_SCL   => i2c0BusSclW,
      I2C0_BUS_SDA   => i2c0BusSdaW,
      SPI0_BUS_SCLK  => spi0BusSclkW,
      SPI0_BUS_MOSI  => spi0BusMosiW,
      SPI0_BUS_MISO  => spi0BusMisoW,
      SPI0_BUS_SS    => spi0BusSsW,
      UART0_RX       => uart0RxW,
      -- muxed datalogger sources (→ capturePin assembly)
      SRC_I2C_SCL    => srcI2cSclW,
      SRC_I2C_SDA    => srcI2cSdaW,
      SRC_UART_TX    => srcUartTxW,
      SRC_SPI_SS     => srcSpiSsW,
      SRC_SPI_MOSI   => srcSpiMosiW,
      SRC_SPI_MISO   => srcSpiMisoW,
      SRC_SPI_SCLK   => srcSpiSclkW
    );

  -- ── boardPin assembly ──────────────────────────────────────────────────
  -- DS-P1.66: the core no longer decides which logical capture pin a source
  -- lands on. It offers each source once, here, and the generated
  -- C_CAPTURE_BOARD_PIN (datalogger_config_pkg) routes it (gen_capture_pin).
  -- JA0/JA1 (I2C mux), JA4-7 (SPI mux), JB0 (UART mux) carry the EMIO
  -- self-test sources; JB2-5 the EDGE self-test chains; the default mix lands
  -- I2C #4/#5, SPI #8, UART #12/#13 and EDGE x4 on exactly these.
  boardPin(C_BOARD_PIN_JA0) <= srcI2cSclW;     -- PMOD JA(0) / EMIO I2C SCL
  boardPin(C_BOARD_PIN_JA1) <= srcI2cSdaW;     -- PMOD JA(1) / EMIO I2C SDA
  boardPin(C_BOARD_PIN_JA2) <= JA(2);
  boardPin(C_BOARD_PIN_JA3) <= JA(3);
  boardPin(C_BOARD_PIN_JA4) <= srcSpiSsW;      -- PMOD JA(4) / EMIO SPI SS
  boardPin(C_BOARD_PIN_JA5) <= srcSpiMosiW;    -- PMOD JA(5) / EMIO SPI MOSI
  boardPin(C_BOARD_PIN_JA6) <= srcSpiMisoW;    -- PMOD JA(6) / EMIO SPI MISO
  boardPin(C_BOARD_PIN_JA7) <= srcSpiSclkW;    -- PMOD JA(7) / EMIO SPI SCLK
  -- DS-P2.10: the UART line is conditioned by the gather's system-wide per-pin
  -- glitch_filter (one conditioner per datalogger input, same as every other line),
  -- so NO separate top-level UART filter here — that would double-condition the
  -- UART and is redundant. The async EMIO UART0 TX (srcUartTxW) is fed raw to
  -- its capture pin; the gather's glitch_filter on that pin has its own 2-FF
  -- synchroniser for the clkSys crossing and the debounce that kills the
  -- spurious 1-clk edges (the DS-T3.5 fix, now applied uniformly system-wide).
  boardPin(C_BOARD_PIN_JB0) <= srcUartTxW;     -- PMOD JB(0) / EMIO UART0 TX
  boardPin(C_BOARD_PIN_JB1) <= JB(1);
  -- EDGE ×4. DS-P3.71 self-test: when emioMuxSel bit[3]=1, the four edge
  -- dataloggers observe the FULL injected SPI signal set (EDGE#1←SCLK, #2←MOSI,
  -- #3←MISO, #4←CS) instead of the unconnected PMOD JB[5:2]. A single SPI
  -- injection then (a) overflows EDGE#1 via the fast SCLK edges → the DS-P3.70
  -- in-band loss path (ERR_CNT_EDGE climbs, emitter reports lost_count), AND
  -- (b) gives a fully DECODABLE SPI capture across the 4 logic-analyzer channels
  -- for RouteWave protocol decode — SCLK alone can't be decoded (no data/CS).
  emioEdgeSel <= regsOutLocal(C_INDEX_EMIO_MUX_SEL/4).data(3);
  i2cEdgeSel  <= regsOutLocal(C_INDEX_EMIO_MUX_SEL/4).data(4);   -- DS-P3.69
  uartEdgeSel <= regsOutLocal(C_INDEX_EMIO_MUX_SEL/4).data(5);   -- DS-T3.5 dogfood
  canEdgeSel  <= regsOutLocal(C_INDEX_EMIO_MUX_SEL/4).data(6);   -- DS-P3.107 CAN dual edge-capture
  stimEdgeSel <= regsOutLocal(C_INDEX_EMIO_MUX_SEL/4).data(7);   -- DS-P2.100 stimulus edge/pulse source
  -- DS-P3.71/P3.69 CDC: 2-FF sync the async injected SPI/I2C sources into clkSys
  -- before they feed the edge dataloggers. The PMOD JB path stays raw — it's a
  -- package-pin async input STA already treats as I/O.
  pr_spi_edge_cdc : process(clkSys)
  begin
    if rising_edge(clkSys) then
      spiEdgeSclkSync_r <= spiEdgeSclkSync_r(0) & srcSpiSclkW;
      spiEdgeMosiSync_r <= spiEdgeMosiSync_r(0) & srcSpiMosiW;
      spiEdgeMisoSync_r <= spiEdgeMisoSync_r(0) & srcSpiMisoW;
      spiEdgeSsSync_r   <= spiEdgeSsSync_r(0)   & srcSpiSsW;
      spiEdgeSync_r      <= spiEdgeSsSync_r(1) & spiEdgeMisoSync_r(1)
                            & spiEdgeMosiSync_r(1) & spiEdgeSclkSync_r(1);

      i2cEdgeSclSync_r  <= i2cEdgeSclSync_r(0)  & srcI2cSclW;
      i2cEdgeSdaSync_r  <= i2cEdgeSdaSync_r(0)  & srcI2cSdaW;
      i2cEdgeSync_r      <= i2cEdgeSdaSync_r(1) & i2cEdgeSclSync_r(1);

      uartEdgeMeta_r     <= srcUartTxW;                  -- DS-T3.5 dogfood
      uartEdgeSync_r     <= uartEdgeMeta_r;

      canEdgeRxSync_r   <= canEdgeRxSync_r(0)   & canBusW;
      canEdgeTxSync_r   <= canEdgeTxSync_r(0)   & ctuATxW;
      canEdgeSync_r      <= canEdgeTxSync_r(1) & canEdgeRxSync_r(1);
    end if;
  end process pr_spi_edge_cdc;
  -- EDGE0/EDGE1: UART dogfood (bit[5]) > I2C self-test (bit[4]) > SPI self-test
  -- (bit[3]) > PMOD. DS-P3.69 device_id contract: EDGE0(id=1)←SCL, EDGE1(id=2)←SDA.
  -- DS-T3.5: when bit[5]=1, EDGE0 ← UART0_TX so the edge datalogger streams the raw
  -- UART waveform (host-side sigrok UART decode + visual compare vs the PL decode).
  boardPin(C_BOARD_PIN_JB2) <= canEdgeSync_r(0) when canEdgeSel  = '1'  -- EDGE#1 ← CAN bus RX (DS-P3.107)
                                else uartEdgeSync_r when uartEdgeSel = '1'        --         or UART0 TX (dogfood)
                                else i2cEdgeSync_r(0) when i2cEdgeSel  = '1'      --         or I2C SCL
                                else spiEdgeSync_r(0) when emioEdgeSel = '1'      --         or SPI SCLK
                                else stimEdgeW when stimEdgeSel = '1'            --         or DS-P2.100 stim edge/pulse
                                else JB(2);
  boardPin(C_BOARD_PIN_JB3) <= canEdgeSync_r(1) when canEdgeSel  = '1'  -- EDGE#2 ← CTU-A TX (DS-P3.107)
                                else i2cEdgeSync_r(1) when i2cEdgeSel  = '1'      --         or I2C SDA
                                else spiEdgeSync_r(1) when emioEdgeSel = '1'      --         or SPI MOSI
                                else JB(3);
  boardPin(C_BOARD_PIN_JB4) <= spiEdgeSync_r(2) when emioEdgeSel = '1' else JB(4);  -- EDGE#3 ← MISO
  boardPin(C_BOARD_PIN_JB5) <= spiEdgeSync_r(3) when emioEdgeSel = '1' else JB(5);  -- EDGE#4 ← CS
  boardPin(C_BOARD_PIN_JB6) <= JB(6);
  boardPin(C_BOARD_PIN_JB7) <= JB(7);
  -- JTAG #16 (DS-P3.56 P3): fed from the DDR-commit REA's BSCANE2 tap, NOT a
  -- package pin — the datalogger watches the live USER1 scan under the hood. The
  -- tap is JTAG-TCK-domain; the datalogger's 2-FF input syncs handle the async
  -- crossing (slow TCK vs 100 MHz clkSys, so oversampling is exact).
  boardPin(C_BOARD_PIN_REA_TCK) <= reaTapTck;
  boardPin(C_BOARD_PIN_REA_TMS) <= reaTapTms;
  boardPin(C_BOARD_PIN_REA_TDI) <= reaTapTdi;
  boardPin(C_BOARD_PIN_REA_TDO) <= reaTapTdo;
  -- DS-P3.102: CAN0 RX (datalogger id 20) ← the PS-EMIO 2-node fabric CAN bus.
  -- Two PS CAN controllers talk to each other over the fabric wired-AND; the
  -- passive datalogger decodes the live bus. Was idle '1' (recessive) — still idles
  -- recessive when the controllers are down, so no behavioural change to the PoC.
  boardPin(C_BOARD_PIN_CAN_BUS) <= canBusW;

  -- ── capturePin assembly (DS-P1.66) ─────────────────────────────────────
  -- Each logical pin the config uses takes the board pin the generator
  -- allocated to it; an unused logical pin keeps its '0' default.
  gen_capture_pin : for i in capturePin'range generate
    gen_wired : if C_CAPTURE_BOARD_PIN(i) /= C_BOARD_PIN_NONE generate
      capturePin(i) <= boardPin(C_CAPTURE_BOARD_PIN(i));
    end generate gen_wired;
  end generate gen_capture_pin;

  ---------------------------------------------------------------------------
  -- Free-running timestamp
  ---------------------------------------------------------------------------
  pr_timestamp : process(clkSys)
  begin
    if rising_edge(clkSys) then
      if rstSys = '1' then
        timestamp_r <= (others => '0');
      else
        timestamp_r <= timestamp_r + 1;
      end if;
    end if;
  end process pr_timestamp;
  timestamp <= std_logic_vector(timestamp_r(C_TIMESTAMP_WIDTH-1 downto 0));

  -- DS-P3.109: assemble the 3-bit IRQ_F2P bus. LSB-first to match the GIC SPI
  -- mapping in the DT (IRQ_F2P[0]=SPI29, [1]=SPI30, [2]=SPI31).
  irqF2pW <= ctuBIrqW & ctuAIrqW & ringAlarmIrq(0);

  -- DS-P3.102: the CAN bus IS one wired-AND. Dominant '0' from either controller
  -- pulls the bus low; recessive '1' only when BOTH release. The datalogger is
  -- passive (reads the bus, never drives) so it is NOT a term in the AND.
  -- DS-P3.109: classic PS-CAN legs AND the 2× CTU CAN-FD legs share the wired-AND
  -- bus (dominant '0' wins; an idle/disabled node holds its TX recessive '1').
  canBusW <= can0PhyTxW and can1PhyTxW and ctuATxW and ctuBTxW;

  -- ── DS-P3.109: 2× CTU CAN FD soft cores (FD traffic nodes on the fabric bus) ──
  -- Stage-2 (live): cores driven by Linux via M_AXI_GP1 → axi_apb_bridge → s_apb
  -- (validated reachable on silicon, DS-T1.6 — devmem reads DEVICE_ID 0xCAFD),
  -- with each core's irq routed to IRQ_F2P[1]/[2] so the mainline ctucanfd driver
  -- binds the ctu,ctucanfd DT nodes and brings up can2/can3. CAN_tx/rx sit on the
  -- shared fabric wired-AND bus alongside the classic PS-CAN legs.
  ctuArstnW <= not rstSys;

  i_ctu_can_fd_a : entity ctu_can_fd_rtl.can_top_apb
    generic map (txt_buffer_count => G_CTU_TXT_BUFFERS)  -- DS-P2.67
    port map (
      aclk          => clkSys,
      arstn         => ctuArstnW,
      scan_enable   => '0',
      res_n_out     => open,
      irq           => ctuAIrqW,                       -- → IRQ_F2P[1] (GIC SPI #30, can2)
      CAN_tx        => ctuATxW,
      CAN_rx        => canBusW,
      timestamp     => std_logic_vector(timestamp_r),
      s_apb_paddr   => canfd0ApbPaddrW,                -- ← M_AXI_GP1 / axi_apb_bridge_canfd0
      s_apb_penable => canfd0ApbPenableW,
      s_apb_pprot   => "000",                             -- bridge is APB3 (no pprot)
      s_apb_prdata  => canfd0ApbPrdataW,
      s_apb_pready  => canfd0ApbPreadyW(0),
      s_apb_psel    => canfd0ApbPselW(0),
      s_apb_pslverr => canfd0ApbPslverrW(0),
      s_apb_pstrb   => "1111",                            -- bridge is APB3 (no pstrb) → full-word
      s_apb_pwdata  => canfd0ApbPwdataW,
      s_apb_pwrite  => canfd0ApbPwriteW);

  i_ctu_can_fd_b : entity ctu_can_fd_rtl.can_top_apb
    generic map (txt_buffer_count => G_CTU_TXT_BUFFERS)  -- DS-P2.67
    port map (
      aclk          => clkSys,
      arstn         => ctuArstnW,
      scan_enable   => '0',
      res_n_out     => open,
      irq           => ctuBIrqW,                       -- → IRQ_F2P[2] (GIC SPI #31, can3)
      CAN_tx        => ctuBTxW,
      CAN_rx        => canBusW,
      timestamp     => std_logic_vector(timestamp_r),
      s_apb_paddr   => canfd1ApbPaddrW,                -- ← M_AXI_GP1 / axi_apb_bridge_canfd1
      s_apb_penable => canfd1ApbPenableW,
      s_apb_pprot   => "000",                             -- bridge is APB3 (no pprot)
      s_apb_prdata  => canfd1ApbPrdataW,
      s_apb_pready  => canfd1ApbPreadyW(0),
      s_apb_psel    => canfd1ApbPselW(0),
      s_apb_pslverr => canfd1ApbPslverrW(0),
      s_apb_pstrb   => "1111",                            -- bridge is APB3 (no pstrb) → full-word
      s_apb_pwdata  => canfd1ApbPwdataW,
      s_apb_pwrite  => canfd1ApbPwriteW);

  -- DS-T2.16: resolve EMIO GPIO bit 0 into the SPI chip-select the injector
  -- watches. The Linux gpio framework drives it as an output (GPIO_T(0)='0')
  -- around each spidev transfer; when released (T='1') the line idles high
  -- (deasserted, active-low CS). GPIO_I loops the driven value back so a PS
  -- read-back of the GPIO returns what it drove.
  spi0CsGpioW <= gpioOW(0) when gpioTW(0) = '0' else '1';
  gpioIW(0)    <= spi0CsGpioW;

  -- DS-T2.18 timing: register the GPIO CS for the datalogger path (see signal decl).
  pr_spi_cs_gpio_reg : process(clkSys)
  begin
    if rising_edge(clkSys) then
      if rstSys = '1' then
        spi0CsGpio_r <= '1';            -- idle high = CS deasserted (active-low)
      else
        spi0CsGpio_r <= spi0CsGpioW;
      end if;
    end if;
  end process pr_spi_cs_gpio_reg;

  ---------------------------------------------------------------------------
  -- Datalogger aggregator (PoC config: I2C×2, UART×2, SPI×1, Edge×4)
  ---------------------------------------------------------------------------
  i_datalogger_gather : entity tich.datalogger_gather
    generic map (
      -- DS-T1.10: parametrized (100M Zynq default / 50M DE25); datalogger_baud math depends on this
      G_SYS_CLK => G_SYS_CLK_HZ
    )
    port map (
      CLK              => clkSys,
      RST              => rstSys,
      CAPTURE_PINS       => capturePin,
      CONFIG           => configWord,
      TIMESTAMP        => timestamp,
      DOUT_PAYLOAD    => doutPayload,
      DOUT_DATALOGGER_ID => doutDataloggerId,
      DOUT_MSG_TYPE   => doutMsgType,
      DOUT_VALID      => doutValid,
      DOUT_REQ        => doutReq,
      FIFO_CSR   => fifoCsr,
      PROTO_COUNTERS   => protoCounters,
      EDGE_ERR_CNTS    => edgeErrCntsW,
      -- DS-P3.117: per-channel max-frequency taps → maxfreq_event_bank.
      EDGE_MAX_IVALS   => edgeMaxIvalsW,
      EDGE_MAX_NEW     => edgeMaxNewW
    );

  ---------------------------------------------------------------------------
  -- DDR streaming DMA — burst path. rr-ddr-stream's master record
  -- bundle wires straight to the BD's S_AXI_HP0 slave port (see u_bd
  -- port map above).
  ---------------------------------------------------------------------------
  ---------------------------------------------------------------------------
  -- zs_msg framer — wraps every 32-bit burst-path payload into a
  -- 6-word zs_msg frame (5 header + 1 payload). PS-side
  -- DdrRingDataSource walks the resulting ring with valid framing.
  --
  -- DS-P3.29 (2026-05-17): datalogger_id + msg_type are now driven from
  -- the gather chain. The gather extracts:
  --   datalogger_id from payload[31:27] (zero-extended to 8 bits)
  --   msg_type   = SEV_INFO | DOMAIN_<PROTO> | payload[26:24]
  -- per-protocol — see datalogger_gather.vhd auto-gen body. The mod-256
  -- counter placeholder is gone.
  --
  -- Remaining placeholders for now (own tickets):
  --   flags:     0 (no error condition propagation yet).
  --
  -- DS-P3.30 (2026-05-17) — timestamp_r is now 64-bit; the framer
  -- gets the full counter. Per-protocol datalogger slicing keeps the
  -- low 32 bits via `timestamp` (see signal declaration).
  ---------------------------------------------------------------------------
  timestamp64 <= std_logic_vector(timestamp_r);

  -- ── EDGE-domain classifier (DS-P2.47 Phase B2 step 3) ──────────────────
  -- msg_type[11:8] = DOMAIN_EDGE → route to aggregator; else → bypass.
  -- DS-T2.84: except the edge lifecycle frame (event_id EVT_EDGE_LIFECYCLE),
  -- which bypasses to the framer as its own 0x0608 zs_msg. Batched, it kept only
  -- S/F/E and reached EDGE_EVENTS as an S=1/E=0 "line is low" readback.
  -- DS-P2.16: a Stream-RLE word (EVT_EDGE_RLE) bypasses the same way, as 0x0609.
  gatherIsEdgeW  <= is_edge_batch_word(doutMsgType);
  gatherToAggVW <= doutValid and gatherIsEdgeW;
  gatherToFrVW  <= doutValid and (not gatherIsEdgeW);

  -- Zero-pad the gather's 32-bit payload up to the framer's wide port.
  nonedgePayloadW(31 downto 0) <= doutPayload;
  nonedgePayloadW(C_PAYLOAD_WORDS_MAX*32 - 1 downto 32) <= (others => '0');

  -- Aggregator instance. DS-P3.50: the aggregator now maps the SPARSE global
  -- edge ids (1,2,3,6) onto C_EDGE_DATALOGGERS DENSE batchers via G_CHANNEL_IDS —
  -- exactly 4 batchers, no dead ones. Previously G_NUM_CHANNELS=C_EDGE_AGG_CHANNELS
  -- = max(edge id)+1 = 7 demuxed EV_WORD[31:27] directly as the batcher index,
  -- so batchers 0/4/5 were instantiated but DEAD (~2.7k wasted LUTs, and the
  -- post-route WNS=-0.011ns path sat on dead batcher[4]/id 4). The dense map
  -- decouples the batcher count from the global-id span; each batcher still
  -- stamps its GLOBAL id, so FR_DATALOGGER_ID (1/2/3/6) is unchanged. Unmapped ids
  -- drop-and-consume (no deadlock). Reuses C_EDGE_IDS_FLAT_W (= C_EDGE_IDS).
  gen_edge_pipeline : if C_EDGE_DATALOGGERS > 0 generate
    i_edge_agg : entity tich.edge_batcher_aggregator
      generic map (
        G_NUM_CHANNELS   => C_EDGE_DATALOGGERS,
        G_N_MAX          => C_PAYLOAD_WORDS_MAX,
        G_T_FLUSH_CYCLES => 10_000,
        G_USE_EVENT_TIMESTAMP => true,
        G_CHANNEL_IDS    => C_EDGE_IDS_FLAT_W
      )
      port map (
        CLK              => clkSys,
        RST              => rstSys,
        EV_VALID         => gatherToAggVW,
        EV_READY         => aggEvReadyW,
        EV_WORD          => doutPayload,
        TIMESTAMP_64     => timestamp64,
        FR_VALID         => aggFrValidW,
        FR_READY         => aggFrReadyW,
        FR_DATALOGGER_ID => aggFrDataloggerIdW,
        FR_MSG_CLASS     => aggFrMsgClassW,
        FR_MSG_TYPE      => aggFrMsgTypeW,
        FR_FLAGS         => aggFrFlagsW,
        FR_TIMESTAMP     => aggFrTimestampW,
        FR_PAYLOAD       => aggFrPayloadW,
        FR_PAYLOAD_WORDS => aggFrWordsW
      );

    i_error_bank : entity tich.error_event_bank
      generic map (
        G_NUM_CH       => C_EDGE_DATALOGGERS,
        G_DOMAIN       => C_ZS_DOMAIN_EDGE,
        G_EVENT_ID     => C_ZS_ERR_EVT_INTERNAL_FIFO_OVERFLOW,
        G_DATALOGGER_IDS => C_EDGE_IDS_FLAT_W,
        G_FLUSH_CYCLES => 100_000          -- ~1 ms @ 100 MHz: rate-limit reports
      )
      port map (
        CLK           => clkSys,
        RST           => rstSys,
        ERR_CNTS      => edgeErrCntsW,
        TIMESTAMP     => timestamp64,
        FR_VALID      => errFrValidW,
        FR_READY      => errFrReadyW,
        FR_DATALOGGER_ID => errFrDataloggerIdW,
        FR_MSG_CLASS  => errFrMsgClassW,
        FR_MSG_TYPE   => errFrMsgTypeW,
        FR_FLAGS      => errFrFlagsW,
        FR_TIMESTAMP  => errFrTimestampW,
        FR_PAYLOAD    => errFrPayload32W,
        FR_WORDS      => errFrWordsW
      );

    i_maxfreq_bank : entity tich.maxfreq_event_bank
      generic map (
        G_NUM_CH      => C_EDGE_DATALOGGERS,
        G_DOMAIN      => C_ZS_DOMAIN_EDGE,
        G_EVENT_ID    => C_ZS_EVT_EDGE_MAXFREQ,
        G_DATALOGGER_IDS => C_EDGE_IDS_FLAT_W,
        G_IVAL_WIDTH  => C_EDGE_MAXFREQ_WIDTH,
        G_REARM_BIT   => 2                       -- CONFIG[2] = host re-ping
      )
      port map (
        CLK           => clkSys,
        RST           => rstSys,
        MAX_IVALS     => edgeMaxIvalsW,
        MAX_NEW       => edgeMaxNewW,
        CONFIG        => configWord,
        TIMESTAMP     => timestamp64,
        FR_VALID      => mfFrValidW,
        FR_READY      => mfFrReadyW,
        FR_DATALOGGER_ID => mfFrDataloggerIdW,
        FR_MSG_CLASS  => mfFrMsgClassW,
        FR_MSG_TYPE   => mfFrMsgTypeW,
        FR_FLAGS      => mfFrFlagsW,
        FR_TIMESTAMP  => mfFrTimestampW,
        FR_PAYLOAD    => mfFrPayload64W,
        FR_WORDS      => mfFrWordsW
      );
  else generate
    aggEvReadyW         <= '1';
    aggFrValidW         <= '0';
    aggFrDataloggerIdW <= (others => '0');
    aggFrMsgClassW     <= (others => '0');
    aggFrMsgTypeW      <= (others => '0');
    aggFrFlagsW         <= (others => '0');
    aggFrTimestampW     <= (others => '0');
    aggFrPayloadW       <= (others => '0');
    aggFrWordsW         <= (others => '0');

    errFrValidW         <= '0';
    errFrDataloggerIdW <= (others => '0');
    errFrMsgClassW     <= (others => '0');
    errFrMsgTypeW      <= (others => '0');
    errFrFlagsW         <= (others => '0');
    errFrTimestampW     <= (others => '0');
    errFrPayload32W     <= (others => '0');
    errFrWordsW         <= (others => '0');

    mfFrValidW          <= '0';
    mfFrDataloggerIdW  <= (others => '0');
    mfFrMsgClassW      <= (others => '0');
    mfFrMsgTypeW       <= (others => '0');
    mfFrFlagsW          <= (others => '0');
    mfFrTimestampW      <= (others => '0');
    mfFrPayload64W      <= (others => '0');
    mfFrWordsW          <= (others => '0');
  end generate gen_edge_pipeline;

  -- 4:1 arb at framer input. Priority: ERROR > aggregator > MAX-FREQ > non-EDGE.
  -- Error frames are rare (coalesced, ~1/ms max) + important, so they win — and
  -- the loss they report is UPSTREAM of the ring, so the report still traverses
  -- it. The MAX-FREQ frame sits ABOVE the non-EDGE bypass but BELOW the EDGE
  -- batch/error paths: it is a low-rate running-minimum update, never loss- or
  -- ordering-critical, so it must not displace a batch or an error frame; it only
  -- borrows otherwise-idle framer cycles. A pending MF frame holds its snapshot
  -- (the emitter refreshes to the latest min while pending) until it wins.
  framerInValid     <= errFrValidW or aggFrValidW or mfFrValidW or gatherToFrVW;
  framerDataloggerW    <= errFrDataloggerIdW when errFrValidW = '1'
                                      else aggFrDataloggerIdW when aggFrValidW = '1'
                                      else mfFrDataloggerIdW  when mfFrValidW = '1'
                                      else doutDataloggerId;
  framerMsgClassW  <= errFrMsgClassW  when errFrValidW = '1'
                                      else aggFrMsgClassW  when aggFrValidW = '1'
                                      else mfFrMsgClassW   when mfFrValidW = '1'
                                      else C_ZS_CLASS_DATA;
  framerMsgTypeW   <= errFrMsgTypeW   when errFrValidW = '1'
                                      else aggFrMsgTypeW   when aggFrValidW = '1'
                                      else mfFrMsgTypeW    when mfFrValidW = '1'
                                      else doutMsgType;
  framerFlagsW      <= errFrFlagsW      when errFrValidW = '1'
                                      else aggFrFlagsW      when aggFrValidW = '1'
                                      else mfFrFlagsW       when mfFrValidW = '1'
                                      else (others => '0');
  framerTimestampW  <= errFrTimestampW  when errFrValidW = '1'
                                      else aggFrTimestampW  when aggFrValidW = '1'
                                      else mfFrTimestampW   when mfFrValidW = '1'
                                      else timestamp64;
  framerPayloadW    <= std_logic_vector(resize(unsigned(errFrPayload32W),
                                                 framerPayloadW'length))
                                            when errFrValidW = '1'
                                      else aggFrPayloadW    when aggFrValidW = '1'
                                      else std_logic_vector(resize(unsigned(mfFrPayload64W),
                                                 framerPayloadW'length))
                                            when mfFrValidW = '1'
                                      else nonedgePayloadW;
  framerWordsLiveW <= errFrWordsW      when errFrValidW = '1'
                                      else aggFrWordsW      when aggFrValidW = '1'
                                      else mfFrWordsW       when mfFrValidW = '1'
                                      else std_logic_vector(to_unsigned(1, 8));

  -- Route framer's IN_READY back to the winning input (priority order).
  errFrReadyW  <= framerInReady when errFrValidW = '1' else '0';
  aggFrReadyW  <= framerInReady when (errFrValidW = '0' and aggFrValidW = '1') else '0';
  mfFrReadyW   <= framerInReady when (errFrValidW = '0' and aggFrValidW = '0'
                                           and mfFrValidW = '1') else '0';
  nonedgeReadyW <= framerInReady when (errFrValidW = '0' and aggFrValidW = '0'
                                           and mfFrValidW = '0') else '0';

  -- DS-T2.26 probe: count cycles the emitter holds a pending loss frame
  -- (err_fr_valid) and how many it hands off to the framer (valid & ready).
  -- Saturating. EMIT_VALID_CNT>0 & EMIT_DONE_CNT=0 ⇒ framer never accepted (mux/
  -- idle starvation); both >0 ⇒ loss is DOWNSTREAM in the uploader; both 0 ⇒
  -- emitter never latched a report on silicon.
  pr_emit_probe : process(clkSys)
  begin
    if rising_edge(clkSys) then
      if rstSys = '1' then
        emitValidCnt_r <= (others => '0');
        emitDoneCnt_r  <= (others => '0');
      else
        if errFrValidW = '1' then
          emitValidCnt_r <= emitValidCnt_r + 1;   -- free-running (wraps at 2^32)
        end if;
        if errFrValidW = '1' and errFrReadyW = '1' then
          emitDoneCnt_r <= emitDoneCnt_r + 1;
        end if;
      end if;
    end if;
  end process pr_emit_probe;

  i_zs_framer : entity tich.zs_msg_framer
    generic map (
      G_PAYLOAD_WORDS => C_PAYLOAD_WORDS_MAX
    )
    port map (
      CLK                 => clkSys,
      RST                 => rstSys,
      IN_VALID            => framerInValid,
      IN_READY            => framerInReady,
      DATALOGGER_ID          => framerDataloggerW,
      MSG_CLASS           => framerMsgClassW,
      MSG_TYPE            => framerMsgTypeW,
      FLAGS               => framerFlagsW,
      TIMESTAMP           => framerTimestampW,
      PAYLOAD             => framerPayloadW,
      PAYLOAD_WORDS_LIVE  => framerWordsLiveW,
      OUT_DATA            => framerOutData,
      OUT_VALID           => framerOutValid,
      OUT_READY           => ddrSAxisReady  -- DDR-P3.10: real back-pressure
                                                -- from rr-ddr-stream's input skid.
    );

  -- DS-P1.9 (2026-05-18): write-only configuration. PS drains DDR via its
  -- own master (Zynq PS DDR controller is directly addressable), so the
  -- read plane is elided via enable_read_plane_g=false (DDR-P1.1 generic).
  -- The else-generate inside ddr_stream_axi ties m_axis_*, AR/R record
  -- fields, and downBusBusy* to safe defaults — no need to tie m_axis_*
  -- here. m_axi4_c2h_bus_i stays wired because the write plane consumes
  -- the B-channel.
  -- PF-H0 (DS-P2.124) D3: default-off backend select. The "axi" arm below is
  -- the Zynq/DE25 body, elaborated bit-identically whenever G_DDR_BACKEND="axi"
  -- (its default). The "fic" arm (further down) is the PolarFire SoC MSS-FIC
  -- sibling and is only reachable from deepskopion_pfsoc_top. Both wrap the same
  -- ddr_stream_axi core, so the core-side contract is identical; only the
  -- vendor-facing AXI defaults differ (fic clamps bursts to 64 beats).
  gen_ddr_axi : if G_DDR_BACKEND = "axi" generate
  i_ddr_burst : entity rr.ddr_stream_axi
    generic map (
      axi_id_g            => 0,
      fifo_depth_g        => 9,
      ddr_data_width_g    => G_DDR_DATA_WIDTH,
      ddr_addr_width_g    => 32,
      -- DS-T3.32: preserve all 32 address bits. Converting x"A0000000" to
      -- INTEGER overflows during elaboration on 32-bit-signed VHDL tools.
      ddr_base_addr_g     => std_logic_vector(G_DDR_BASE_ADDR),
      buffer_width_g      => G_DDR_WIN_WIDTH,
      -- DS-T2.60: cap the write-burst to 16 beats (AWLEN<=15). The target is
      -- Zynq-7 S_AXI_HP, which is AXI3 (AWLEN is 4-bit, 16-beat max). Left at
      -- the AXI4 default (256) the burstw_setter clamps to 255, so under
      -- sustained AW->W back-pressure (DRAM refresh / HP interconnect arb) the
      -- FIFO fills and AWLEN climbs past 15 -> SmartConnect must split-or-drop
      -- the oversized burst -> silent data loss. 16 is the AXI3 ceiling.
      max_burst_len_g     => G_AXI_MAX_BURST,  -- DS-T2.60/T2.65 (single-sourced, axi_pkg)
      enable_read_plane_g => false
    )
    port map (
      CLK_SYS_I        => clkSys,
      CLK_DDR_I        => clkDdr,
      RST_SYS_I        => rstSys,
      RST_DDR_I        => rstDdr,
      -- DDR-P3.10: AXI-Stream handshake. Producer side wired from the
      -- zs_msg_framer (now back-pressurable via OUT_READY).
      s_axis_data_i    => framerOutData,
      s_axis_valid_i   => framerOutValid,
      s_axis_ready_o   => ddrSAxisReady,
      -- m_axis_data_o / m_axis_valid_o are driven low by the read-plane
      -- else-generate and left unassociated (mode 'out'). m_axis_ready_i
      -- is mode 'in' without a default, so VHDL still requires an
      -- association; tie low (its consumer in the else-generate is dead).
      m_axis_ready_i   => '0',
      -- DS-P2.59: software-managed ring DRAIN pointer. With the read plane
      -- elided there is no HW downloader, so the PS drives the ring's read
      -- side: it writes the byte offset it has consumed (RING_READ_PTR, 0x154).
      -- The slot's .data holds the value (clkSys), and .valid is the regbank's
      -- per-slot ONE-CYCLE write strobe — exactly the pulse the IP's mux_cdc_er
      -- MCP CDC needs to capture the multi-bit pointer coherently (a held level
      -- would defeat the toggle synchronizer). Defaults to 0 / no-pulse until
      -- the PS starts advancing it → legacy fill-once.
      csr_rd_ptr_addr_i => regsOutLocal(C_INDEX_RING_READ_PTR / 4).data,
      csr_rd_ptr_load_i => regsOutLocal(C_INDEX_RING_READ_PTR / 4).valid,
      -- DS-T2.20: DMA commit-progress taps (PS-LOOP-REQ-9).
      write_idle_o     => ddrWriteIdle,
      wr_commit_addr_o => ddrWrCommitAddr,
      -- DS-T1.13: bring the write-plane arming taps out of the IP. ddr_csr_o is
      -- registered in clkSys (safe for the clkSys REA + regbank); the CDC
      -- empty/full flags here are what the uploader uses to decide there is data
      -- to write. dbg_reset_status_o is a raw clkDdr tap — synced below.
      ddr_csr_o          => ddrCsrW,
      dbg_reset_status_o => ddrDbgResetStatus,
      version_o          => ddrStreamVersion,
      m_axi4_h2c_bus_o => axiH2c,
      m_axi4_c2h_bus_i => axiC2h
    );
  end generate gen_ddr_axi;

  -- PF-H0 (DS-P2.124) D3 — PolarFire SoC MSS-FIC arm. ddr_stream_fic
  -- (DDR-P2.15) presents the IDENTICAL core-side contract as ddr_stream_axi
  -- (write-plane arming, commit/wrap at 2**buffer_width_g, ddr_csr status,
  -- reset-status, the AXI4 h2c/c2h master records) because it wraps the same
  -- ddr_stream_axi core; it differs only in its PolarFire FIC defaults (64-bit
  -- native, 64-beat cap with an elaboration clamp assertion). The port/generic
  -- associations therefore mirror the "axi" arm exactly — deepskopion_pfsoc_top
  -- drives G_DDR_DATA_WIDTH=>64 / G_AXI_MAX_BURST=>64 so the clamp never fires.
  -- Same write-only shape as Zynq/DE25 (enable_read_plane_g=false); the CPU
  -- drains the ring through the MSS DDR controller.
  gen_ddr_fic : if G_DDR_BACKEND = "fic" generate
  i_ddr_burst_fic : entity rr.ddr_stream_fic
    generic map (
      axi_id_g            => 0,
      fifo_depth_g        => 9,
      ddr_data_width_g    => G_DDR_DATA_WIDTH,
      ddr_addr_width_g    => 32,
      ddr_base_addr_g     => std_logic_vector(G_DDR_BASE_ADDR),
      buffer_width_g      => G_DDR_WIN_WIDTH,
      max_burst_len_g     => G_AXI_MAX_BURST,
      enable_read_plane_g => false
    )
    port map (
      CLK_SYS_I        => clkSys,
      CLK_DDR_I        => clkDdr,
      RST_SYS_I        => rstSys,
      RST_DDR_I        => rstDdr,
      s_axis_data_i    => framerOutData,
      s_axis_valid_i   => framerOutValid,
      s_axis_ready_o   => ddrSAxisReady,
      m_axis_ready_i   => '0',
      csr_rd_ptr_addr_i => regsOutLocal(C_INDEX_RING_READ_PTR / 4).data,
      csr_rd_ptr_load_i => regsOutLocal(C_INDEX_RING_READ_PTR / 4).valid,
      write_idle_o     => ddrWriteIdle,
      wr_commit_addr_o => ddrWrCommitAddr,
      ddr_csr_o          => ddrCsrW,
      dbg_reset_status_o => ddrDbgResetStatus,
      version_o          => ddrStreamVersion,
      m_axi4_h2c_bus_o => axiH2c,
      m_axi4_c2h_bus_i => axiC2h
    );
  end generate gen_ddr_fic;

  -- DS-P2.498: no DDR stream body ("none", testbench-only), so no version to report.
  gen_ddr_version_none : if G_DDR_BACKEND /= "axi" and G_DDR_BACKEND /= "fic" generate
    ddrStreamVersion <= (others => '0');
  end generate gen_ddr_version_none;

  -- Gather back-pressure: doutReq is the gather's downstream READY.
  -- It depends on which path the current event takes:
  --   * EDGE-domain event  → must be accepted by the aggregator
  --   * non-EDGE event     → must win the 2:1 arb at the framer input
  -- Combinational mux — no loop because gatherIsEdgeW depends only on
  -- gather outputs (msg_type), not on doutReq.
  doutReq <= aggEvReadyW  when gatherIsEdgeW = '1'
               else nonedgeReadyW;

  ---------------------------------------------------------------------------
  -- AXI-Lite regbank — slices BD GP0's 32-bit address into the
  -- regbank's 11-bit window. PS firmware reads/writes at 0x4000_0000.
  ---------------------------------------------------------------------------
  i_regbank : entity tich.system_regbank_wrapper
    port map (
      CLK            => clkSys,
      RST            => rstSys,
      S_AXI_AWADDR   => gp0Awaddr(10 downto 0),
      S_AXI_AWPROT   => gp0Awprot,
      S_AXI_AWVALID  => gp0Awvalid,
      S_AXI_AWREADY  => gp0Awready,
      S_AXI_WDATA    => gp0Wdata,
      S_AXI_WSTRB    => gp0Wstrb,
      S_AXI_WVALID   => gp0Wvalid,
      S_AXI_WREADY   => gp0Wready,
      S_AXI_BRESP    => gp0Bresp,
      S_AXI_BVALID   => gp0Bvalid,
      S_AXI_BREADY   => gp0Bready,
      S_AXI_ARADDR   => gp0Araddr(10 downto 0),
      S_AXI_ARPROT   => gp0Arprot,
      S_AXI_ARVALID  => gp0Arvalid,
      S_AXI_ARREADY  => gp0Arready,
      S_AXI_RDATA    => gp0Rdata,
      S_AXI_RRESP    => gp0Rresp,
      S_AXI_RVALID   => gp0Rvalid,
      S_AXI_RREADY   => gp0Rready,
      DATALOGGER_CONFIG => configWord,
      TELEMETRY_IN   => telemetryIn,
      REGS_OUT       => regsOutLocal  -- DS-P2.51: tap emioMuxSel + INJ_* slots
    );

  ---------------------------------------------------------------------------
  -- DS-P2.51 Phase 2 — I2C / SPI injector responders.
  --
  -- Each injector reads its CONTROL + DATAIN slots from regsOutLocal
  -- and drives its STATUS back into telemetryIn for the regbank to
  -- expose as RO. DATAIN_VLD = the regbank's per-slot one-cycle valid
  -- pulse — pushes one byte into the TX FIFO per PS write.
  ---------------------------------------------------------------------------
  i2cInjControlW  <= regsOutLocal(C_INDEX_I2C_INJ_CONTROL / 4).data;
  i2cInjDatainW   <= regsOutLocal(C_INDEX_I2C_INJ_DATAIN  / 4).data;
  i2cInjDatainVld <= regsOutLocal(C_INDEX_I2C_INJ_DATAIN  / 4).valid;

  spiInjControlW  <= regsOutLocal(C_INDEX_SPI_INJ_CONTROL / 4).data;
  spiInjDatainW   <= regsOutLocal(C_INDEX_SPI_INJ_DATAIN  / 4).data;
  spiInjDatainVld <= regsOutLocal(C_INDEX_SPI_INJ_DATAIN  / 4).valid;

  i_i2c_injector : entity tich.i2c_injector
    generic map (
      -- DS-T1.10: parametrized (100M Zynq default / 50M DE25); scales the SCL-stuck-low timeout
      G_CLK_FREQ_HZ => G_SYS_CLK_HZ
    )
    port map (
      CLK        => clkSys,
      RST        => rstSys,
      TIMESTAMP  => timestamp,
      ENABLE     => '1',
      CONTROL    => i2cInjControlW,
      DATAIN     => i2cInjDatainW,
      DATAIN_VLD => i2cInjDatainVld,
      STATUS     => i2cInjStatusW,
      SCL        => i2c0BusSclW,
      SDA_I      => i2c0BusSdaW,
      SDA_O      => i2cInjSdaOW,
      SDA_T      => i2cInjSdaTW,
      DBG        => i2cSlaveDbgW,    -- DS-T2.34 REA probe
      DBG_FIFO   => i2cDbgFifoW,     -- DS-T2.34 FIFO internals
      DBG_SHIFT  => i2cDbgShiftW,    -- DS-T2.34 slave latched byte
      DBG2       => i2cDbg2W          -- DS-T2.34 bail-decision conds
    );

  i_spi_injector : entity tich.spi_injector
    port map (
      CLK        => clkSys,
      RST        => rstSys,
      ENABLE     => '1',
      CONTROL    => spiInjControlW,
      DATAIN     => spiInjDatainW,
      DATAIN_VLD => spiInjDatainVld,
      STATUS     => spiInjStatusW,
      SCLK       => spi0BusSclkW,
      MOSI       => spi0BusMosiW,
      -- DS-T2.16: CS now from the EMIO-GPIO line (cs-gpios), NOT the dead
      -- native SPI0_SS_O (spi0BusSsW never asserts at the seam).
      CS_N       => spi0CsGpioW,
      MISO_O     => spiInjMisoOW,
      MISO_T     => spiInjMisoTW
    );

  ---------------------------------------------------------------------------
  -- DS-P2.100 / DS-D.38 option a — fabric-side stimulus generator.
  --
  -- Replaces the DS-P2.95 tied-off DE25 EMIO seam: the stim_*_o ports feed
  -- back into this entity's own emio_*_i legs at the DE25 top level (a
  -- loopback the top wires, not this file — deepskopion_core stays
  -- platform-portable per its DE-H0 header). CONTROL/DATA come straight
  -- from regbank, same idiom as the injectors above.
  ---------------------------------------------------------------------------
  stimUartControlW  <= regsOutLocal(C_INDEX_STIM_UART_CONTROL / 4).data;
  stimUartBaudW     <= regsOutLocal(C_INDEX_STIM_UART_BAUD_DIV / 4).data;
  stimUartDataW     <= regsOutLocal(C_INDEX_STIM_UART_DATA / 4).data;
  stimUartDataVldW <= regsOutLocal(C_INDEX_STIM_UART_DATA / 4).valid;

  stimI2cControlW  <= regsOutLocal(C_INDEX_STIM_I2C_CONTROL / 4).data;
  stimI2cClkDivW  <= regsOutLocal(C_INDEX_STIM_I2C_CLK_DIV / 4).data;
  stimI2cDataW     <= regsOutLocal(C_INDEX_STIM_I2C_DATA / 4).data;
  stimI2cDataVldW <= regsOutLocal(C_INDEX_STIM_I2C_DATA / 4).valid;

  stimSpiControlW  <= regsOutLocal(C_INDEX_STIM_SPI_CONTROL / 4).data;
  stimSpiClkDivW  <= regsOutLocal(C_INDEX_STIM_SPI_CLK_DIV / 4).data;
  stimSpiDataW     <= regsOutLocal(C_INDEX_STIM_SPI_DATA / 4).data;
  stimSpiDataVldW <= regsOutLocal(C_INDEX_STIM_SPI_DATA / 4).valid;

  stimEdgeControlW <= regsOutLocal(C_INDEX_STIM_EDGE_CONTROL / 4).data;

  i_stim_gen : entity tich.ds_stimulus_gen
    generic map (G_CLK_HZ => G_SYS_CLK_HZ)
    port map (
      CLK           => clkSys,
      RST           => rstSys,
      UART_CONTROL  => stimUartControlW,
      UART_BAUD_DIV => stimUartBaudW,
      UART_DATA     => stimUartDataW,
      UART_DATA_VLD => stimUartDataVldW,
      UART_TX_O     => stimUartTxW,
      I2C_CONTROL   => stimI2cControlW,
      I2C_CLK_DIV   => stimI2cClkDivW,
      I2C_DATA      => stimI2cDataW,
      I2C_DATA_VLD  => stimI2cDataVldW,
      I2C_SCL_O     => stimI2cSclOW,
      I2C_SCL_T     => stimI2cSclTW,
      I2C_SDA_O     => stimI2cSdaOW,
      I2C_SDA_T     => stimI2cSdaTW,
      SPI_CONTROL   => stimSpiControlW,
      SPI_CLK_DIV   => stimSpiClkDivW,
      SPI_DATA      => stimSpiDataW,
      SPI_DATA_VLD  => stimSpiDataVldW,
      SPI_SCLK_O    => stimSpiSclkW,
      SPI_MOSI_O    => stimSpiMosiW,
      SPI_SS_O      => stimSpiSsW,
      EDGE_CONTROL  => stimEdgeControlW,
      EDGE_O        => stimEdgeW
    );
  STIM_UART_TX_O    <= stimUartTxW;
  STIM_I2C_SCL_O_O  <= stimI2cSclOW;  STIM_I2C_SCL_T_O <= stimI2cSclTW;
  STIM_I2C_SDA_O_O  <= stimI2cSdaOW;  STIM_I2C_SDA_T_O <= stimI2cSdaTW;
  STIM_SPI_SCLK_O_O <= stimSpiSclkW;
  STIM_SPI_MOSI_O_O <= stimSpiMosiW;
  STIM_SPI_SS_O_O   <= stimSpiSsW;

  ---------------------------------------------------------------------------
  -- Telemetry accumulators (heartbeat + FIFO overflow stickies).
  ---------------------------------------------------------------------------
  pr_heartbeat_cnt : process(clkSys)
  begin
    if rising_edge(clkSys) then
      if rstSys = '1' then
        heartbeatCnt_r <= (others => '0');
      else
        heartbeatCnt_r <= heartbeatCnt_r + 1;
      end if;
    end if;
  end process pr_heartbeat_cnt;

  pr_burst_ovf_cnt : process(clkSys)
    variable v_prev : std_logic := '0';
  begin
    if rising_edge(clkSys) then
      if rstSys = '1' then
        fifoOverflowCnt_r <= (others => '0');
        v_prev := '0';
      else
        if fifoCsr.fifoStatus.overflow = '1' and v_prev = '0' then
          fifoOverflowCnt_r <= fifoOverflowCnt_r + 1;
        end if;
        v_prev := fifoCsr.fifoStatus.overflow;
      end if;
    end if;
  end process pr_burst_ovf_cnt;

  -- Ring write counter — increments on every 32-bit word the DDR stream
  -- ACCEPTS from the framer (valid and ready). With G_PAYLOAD_WORDS=1 this is
  -- +6 per source message (5 header + 1 payload). DS-P3.27/3.28.
  -- DS-T2.101: counting framerOutValid alone also counted every cycle the
  -- framer held a word while the stream was full, so the register ran ahead of
  -- the words handed over (simulated: 93129 read against 4100 accepted). Those
  -- stalled cycles are counted in DDR_BACKPRESSURE_CNT below, not here.
  pr_ring_write_cnt : process(clkSys)
  begin
    if rising_edge(clkSys) then
      if rstSys = '1' then
        ringWriteCnt_r <= (others => '0');
      elsif framerOutValid = '1' and ddrSAxisReady = '1' then
        ringWriteCnt_r <= ringWriteCnt_r + 1;
      end if;
    end if;
  end process pr_ring_write_cnt;

  -- DS-T2.22 mechanism B: DDR backpressure-active counter. Counts clkSys
  -- cycles where the framer has a frame to write but the DMA can't accept it
  -- (framerOutValid && !ddrSAxisReady) — i.e. the ring is FULL and
  -- incoming real-time datalogger traffic is being silently lost UPSTREAM of the
  -- per-protocol DROP_CNT (which can't see it: the datalogger can't even form a
  -- frame). This is the out-of-band 'consumer fell behind, losing data NOW'
  -- signal. Stays 0 while a consumer keeps the ring draining (commit wraps).
  pr_ddr_backpressure_cnt : process(clkSys)
  begin
    if rising_edge(clkSys) then
      if rstSys = '1' then
        ddrBackpressureCnt_r <= (others => '0');
      elsif framerOutValid = '1' and ddrSAxisReady = '0' then
        ddrBackpressureCnt_r <= ddrBackpressureCnt_r + 1;
      end if;
    end if;
  end process pr_ddr_backpressure_cnt;

  -- DS-P3.91: burst arbiter grant counter. Increments once per granted message
  -- handoff out of the gather's burst arbiter (valid & ready). Drives the
  -- ARB_GRANT_CNT regbank slot (was undriven -> always 0).
  pr_arb_grant_cnt : process(clkSys)
  begin
    if rising_edge(clkSys) then
      if rstSys = '1' then
        arbGrantCnt_r <= (others => '0');
      elsif doutValid = '1' and doutReq = '1' then
        arbGrantCnt_r <= arbGrantCnt_r + 1;
      end if;
    end if;
  end process pr_arb_grant_cnt;

  -- DS-P3.60: ring-fill watermark + hysteresis alarm (clkSys). Drives
  -- IRQ_F2P[0] at 75% so the PS drains BEFORE overflow; the Schmitt trigger
  -- (set@75% / clear@50%) gives one interrupt episode per fill excursion, not
  -- a 75%↔drain thrash loop. alarm_cnt is the silicon-observable proof of the
  -- FSM via the RING_ALARM_CNT regbank slot, independent of the Linux IRQ path.
  -- Offsets are the low G_DDR_WIN_WIDTH bits of the absolute commit address and
  -- the SW read pointer (base is 2^28-aligned → low bits are ring-relative).
  i_ring_watermark : entity tich.ring_watermark
    generic map (
      G_ADDR_WIDTH => G_DDR_WIN_WIDTH,
      G_HIGH_NUM   => 3,   -- HIGH = 75%
      G_LOW_NUM    => 2,   -- LOW  = 50%
      G_DEN        => 4
    )
    port map (
      clk        => clkSys,
      rst        => rstSys,
      commit_off => ddrCommitAddrSys_r(G_DDR_WIN_WIDTH - 1 downto 0),
      read_off   => regsOutLocal(C_INDEX_RING_READ_PTR / 4).data(G_DDR_WIN_WIDTH - 1 downto 0),
      fill       => ringFillW,
      alarm      => ringAlarmW,
      alarm_cnt  => ringAlarmCntW
    );
  ringAlarmIrq(0) <= ringAlarmW;

  -- Stream-tier overflow counter dropped post-D.4 (single-tier arbiter;
  -- the regbank slot C_INDEX_FIFO_OVERFLOW_CNT_RSVD now reads zero
  -- through the default-init telemetryIn slot until the regbank.yml
  -- catches up with the strip).

  telemetryIn(C_INDEX_HEARTBEAT_CNT            / 4).data  <= std_logic_vector(heartbeatCnt_r);
  telemetryIn(C_INDEX_HEARTBEAT_CNT            / 4).valid <= '1';
  telemetryIn(C_INDEX_FIFO_OVERFLOW_CNT  / 4).data  <= std_logic_vector(fifoOverflowCnt_r);
  telemetryIn(C_INDEX_FIFO_OVERFLOW_CNT  / 4).valid <= '1';

  -- DS-P3.91: arbiter grant counters (were undriven -> always 0). BURST counts
  -- gather burst-arbiter grants. STREAM is driven to 0 BY DESIGN — the stream
  -- tier was dropped post-D.4 (single-tier arbiter; no stream arbiter exists to
  -- grant), same rationale as C_INDEX_FIFO_OVERFLOW_CNT_RSVD. Driving it (not
  -- leaving it ROM-default) makes the 0 explicit + intentional, not forgotten.
  telemetryIn(C_INDEX_ARB_GRANT_CNT      / 4).data  <= std_logic_vector(arbGrantCnt_r);
  telemetryIn(C_INDEX_ARB_GRANT_CNT      / 4).valid <= '1';
  telemetryIn(C_INDEX_ARB_GRANT_CNT_RSVD     / 4).data  <= (others => '0');
  telemetryIn(C_INDEX_ARB_GRANT_CNT_RSVD     / 4).valid <= '1';

  -- RTL<->PS-software contract ABI version (RTL-P2.654). Mirror of
  -- sw.stream.testbench.provenance.CONTRACT_ABI_VER (0x0002_0000 = v0.2.0).
  -- run_self_test reads this regbank slot and ERRORs (exit 2, harness-broken)
  -- if it disagrees with the testbench constant — so a bitstream/testbench
  -- version skew can never again be mis-read as a DUT FAIL. BUMP THIS AND
  -- provenance.CONTRACT_ABI_VER TOGETHER on any breaking change to the EMIO
  -- injector load/edge-detect contract.
  -- v0.2.0 (DS-T9, 2026-05-31): EMIO-seam REA probe widened 31->32 bits (added
  -- bit 31 = SPI SS read-in; capped at 32 by the rr_rea trigger width, RTL-P2.658).
  -- Regbank EMIO_PROBE slot is still wire-compatible (low 31 bits unchanged), but
  -- emio_seam.yml must be in lockstep with this build to decode the wider capture
  -- — hence a minor bump.
  telemetryIn(C_INDEX_CONTRACT_ABI_VER         / 4).data  <= x"00020000";
  telemetryIn(C_INDEX_CONTRACT_ABI_VER         / 4).valid <= '1';

  -- ── DS-T2.18/DS-T2.20 DDR-commit observers (RO) ──────────────────────────
  -- CLK_DDR_TICKS: clkDdr liveness edge-count (read twice; nonzero delta =>
  -- clkDdr is running). DDR_RESET_STATUS: bit0 = rstDdr live (1=asserted),
  -- bit1 = rstDdr ever-deasserted (sticky), bit2 = ddrWriteIdle (DMA caught
  -- up — all enqueued frames committed). RING_COMMIT_PTR: the DMA write/commit
  -- DDR address (PS-LOOP-REQ-9 — walk the ring up to THIS, not RING_WRITE_PTR).
  telemetryIn(C_INDEX_CLK_DDR_TICKS    / 4).data  <= std_logic_vector(clkDdrLiveCnt_r);
  telemetryIn(C_INDEX_CLK_DDR_TICKS    / 4).valid <= '1';
  -- DS-T1.13: bits[2:0] preserved (write_idle / ever-deassert / live rstDdr).
  -- The reserved upper bits now carry the write-plane ARMING word so the
  -- 0.3.2-vs-0.3.1 A/B is a single devmem read of 0x50 (the register that proved
  -- the wedge). Decode: [6:3]=dbg_reset_status
  -- {downloader_cs,uploader_cs,pipeBusyDdr,pipeBusy}; [7]=chip_empty (CDC empty,
  -- uploader-sees-no-data — KEY); [8]=empty; [9]=full; [10]=write_error;
  -- [16:11]=seen {aw_valid,aw_hs,wvalid,bvalid,wr_active,wr_err}; [31:17]=0.
  telemetryIn(C_INDEX_DDR_RESET_STATUS / 4).data  <=
      (31 downto 17 => '0')
    & wpSeenSync_r                        -- 16..11 wr_err,wr_active,bvalid,wvalid,aw_hs,aw_valid (MSB..LSB)
    & ddrCsrW.fifoStatus.write_error    -- 10
    & ddrCsrW.fifoStatus.full           --  9
    & ddrCsrW.fifoStatus.empty          --  8
    & ddrCsrW.fifoStatus.chip_empty     --  7  CDC empty (KEY divergence probe)
    & wpDbgSync                         --  6..3 dbg_reset_status (synced)
    & ddrWriteIdleSync_r(1)              --  2  (preserved)
    & rstDdrEverDeassert_r               --  1  (preserved)
    & rstDdrSync_r(1);                    --  0  (preserved)
  telemetryIn(C_INDEX_DDR_RESET_STATUS / 4).valid <= '1';
  telemetryIn(C_INDEX_RING_COMMIT_PTR  / 4).data  <= ddrCommitAddrSys_r;
  telemetryIn(C_INDEX_RING_COMMIT_PTR  / 4).valid <= '1';
  -- DS-P3.60: RING_ALARM_CNT — # times the fill crossed the 75% HIGH watermark
  -- (one per excursion thanks to the hysteresis latch). bit31 mirrors the LIVE
  -- alarm level so devmem can watch the latch set/clear directly on silicon.
  telemetryIn(C_INDEX_RING_ALARM_CNT   / 4).data  <=
      ringAlarmW & ringAlarmCntW(30 downto 0);
  telemetryIn(C_INDEX_RING_ALARM_CNT   / 4).valid <= '1';

  -- DS-T2.26 probe slots.
  telemetryIn(C_INDEX_EMIT_VALID_CNT   / 4).data  <= std_logic_vector(emitValidCnt_r);
  telemetryIn(C_INDEX_EMIT_VALID_CNT   / 4).valid <= '1';
  telemetryIn(C_INDEX_EMIT_DONE_CNT    / 4).data  <= std_logic_vector(emitDoneCnt_r);
  telemetryIn(C_INDEX_EMIT_DONE_CNT    / 4).valid <= '1';
  -- DS-P2.498: rr_ddr_stream version (constant per image), RO at 0x0178.
  telemetryIn(C_INDEX_DDR_STREAM_VERSION / 4).data  <= ddrStreamVersion;
  telemetryIn(C_INDEX_DDR_STREAM_VERSION / 4).valid <= '1';

  -- ── DS-T9 / DS-T2.11: EMIO-loop REA probe word + regbank tap ─────────────
  -- 31-bit probe_word, LSB-first — MUST match debug/emio_seam.yml order.
  emioProbeWord <=
      spi0BusSsW         &  -- 31  SPI SS read-in (resolved bus = SPI0_SS_I): CS reaches the injector?
      -- bit 30 asserts low during a transfer
      spi0CsGpio_r        &  -- 30  DS-T2.16/18: registered EMIO-GPIO SPI chip-select (what the datalogger sees)
      spiInjStatusW(0)   &  -- 29  SPI inj FIFO empty
      i2cInjStatusW(0)   &  -- 28  I2C inj FIFO empty
      framerOutValid      &  -- 27
      framerInValid       &  -- 26
      emioMuxSel          &  -- 25..23  sel(2),sel(1),sel(0)
      srcUartTxW         &  -- 22
      srcSpiSsW          &  -- 21
      srcSpiMisoW        &  -- 20
      srcSpiMosiW        &  -- 19
      srcSpiSclkW        &  -- 18
      srcI2cSdaW         &  -- 17
      srcI2cSclW         &  -- 16
      uart0TxW            &  -- 15
      spiInjControlW(0)  &  -- 14  SPI inj enable
      spiInjMisoTW      &  -- 13
      spiInjMisoOW      &  -- 12
      spi0BusMisoW       &  -- 11  resolved MISO bus (what the PS reads)
      spi0SsOW           &  -- 10
      spi0MosiOW         &  -- 9
      spi0SclkOW         &  -- 8
      i2cInjControlW(0)  &  -- 7   I2C inj enable
      i2cInjSdaTW       &  -- 6
      i2cInjSdaOW       &  -- 5
      i2c0BusSclW        &  -- 4   resolved SCL bus
      i2c0BusSdaW        &  -- 3   resolved SDA bus (what the PS reads)
      i2c0SdaTW          &  -- 2
      i2c0SdaOW          &  -- 1
      i2c0SclOW;            -- 0

  -- REA trigger sticky — latches that the core fired; Vivado optimizer anchor
  -- for reaTriggerOut (else the REA hierarchy is pruned).
  pr_rea_sticky : process(clkSys)
  begin
    if rising_edge(clkSys) then
      if rstSys = '1' then
        reaTrigSticky_r <= '0';
      elsif reaTriggerOut = '1' then
        reaTrigSticky_r <= '1';
      end if;
    end if;
  end process pr_rea_sticky;

  -- DS-P3.166 / DS-T1.21: per-bit scalar 2-FF sync of the EMIO probe word.
  pr_emio_probe_sync : process(clkSys)
  begin
    if rising_edge(clkSys) then
      for i in emioProbeSync_r'range loop
        emioProbeSync_r(i) <= emioProbeSync_r(i)(0) & emioProbeWord(i);
      end loop;
    end if;
  end process pr_emio_probe_sync;

  g_emio_probe_sync_w : for i in emioProbeSync_r'range generate
    emioProbeSyncW(i) <= emioProbeSync_r(i)(1);
  end generate;

  -- EMIO_PROBE slot: [31]=REA-triggered sticky, [30:0]=synchronized EMIO-seam snapshot.
  -- Static devmem tap takes only probe bits [30:0] (sticky&31b fits one 32-bit
  -- reg). Synchronized per bit via emioProbeSync_r (DS-P3.166 / DS-T1.21).
  -- Probe bit 31 (SPI SS read-in) is wider than this reg allows and is
  -- observable in the REA JTAG capture only (DS-T9).
  telemetryIn(C_INDEX_EMIO_PROBE / 4).data  <= reaTrigSticky_r & emioProbeSyncW;
  telemetryIn(C_INDEX_EMIO_PROBE / 4).valid <= '1';

  -- ── DS-T2.18 clkDdr liveness divider (clkDdr domain, FREE-RUNNING) ──────
  -- Deliberately has NO reset: it ticks from config (GSR release) regardless of
  -- rstDdr, so the PS can tell "clk_ddr dead" (count stuck) from "clk_ddr alive
  -- but rstDdr stuck". Divide-by-256 keeps the CDC toggle ~244 kHz — safely
  -- oversampled by clkSys (100 MHz).
  pr_clk_ddr_div : process(clkDdr)
  begin
    if rising_edge(clkDdr) then
      clkDdrDiv_r <= clkDdrDiv_r + 1;
      if clkDdrDiv_r = x"00" then
        clkDdrToggle_r <= not clkDdrToggle_r;
      end if;
    end if;
  end process pr_clk_ddr_div;

  -- clkSys side: 2-FF synchronise the toggle, count edges = clkDdr liveness.
  pr_clk_ddr_live : process(clkSys)
  begin
    if rising_edge(clkSys) then
      if rstSys = '1' then
        clkDdrTglSync_r   <= (others => '0');
        clkDdrTglSyncD_r <= '0';
        clkDdrLiveCnt_r   <= (others => '0');
      else
        clkDdrTglSync_r   <= clkDdrTglSync_r(0) & clkDdrToggle_r;
        clkDdrTglSyncD_r <= clkDdrTglSync_r(1);
        if clkDdrTglSync_r(1) /= clkDdrTglSyncD_r then
          clkDdrLiveCnt_r <= clkDdrLiveCnt_r + 1;
        end if;
      end if;
    end if;
  end process pr_clk_ddr_live;

  -- rstDdr observed in clkSys: 2-FF sync (live) + sticky ever-deasserted
  -- (init '0' at config, latches '1' the first time rstDdr is seen low; never
  -- cleared — answers "did clkDdr's reset EVER release since config?").
  pr_rst_ddr_obs : process(clkSys)
  begin
    if rising_edge(clkSys) then
      rstDdrSync_r <= rstDdrSync_r(0) & rstDdr;
      if rstDdrSync_r(1) = '0' then
        rstDdrEverDeassert_r <= '1';
      end if;
    end if;
  end process pr_rst_ddr_obs;

  -- DS-T1.21: commit address toggle handshake launch in clkDdr.
  -- Holds commitAddrHeldDdr_r stable while a toggle handshake is in flight.
  pr_commit_xfer_ddr : process(clkDdr)
  begin
    if rising_edge(clkDdr) then
      commitAckSyncDdr_r <= commitAckSyncDdr_r(0) & commitAckTglSys_r;
      if commitReqTglDdr_r = commitAckSyncDdr_r(1) then
        if ddrWrCommitAddr /= commitAddrHeldDdr_r then
          commitAddrHeldDdr_r <= ddrWrCommitAddr;
          commitReqTglDdr_r   <= not commitReqTglDdr_r;
        end if;
      end if;
    end if;
  end process pr_commit_xfer_ddr;

  -- DS-T2.20 / DS-T1.21: DMA commit observers into clkSys for the regbank. write_idle
  -- is a clean 1-bit CDC (the robust RingOracle 'caught up' signal). The commit
  -- address is sampled via toggle handshake (commitAddrHeldDdr_r held stable in
  -- clkDdr across the toggle sync window). Exposed as DDR_RESET_STATUS bit2 +
  -- RING_COMMIT_PTR.
  pr_ddr_commit_obs : process(clkSys)
  begin
    if rising_edge(clkSys) then
      ddrWriteIdleSync_r <= ddrWriteIdleSync_r(0) & ddrWriteIdle;
      commitReqSyncSys_r <= commitReqSyncSys_r(0) & commitReqTglDdr_r;
      if commitReqSyncSys_r(1) /= commitAckTglSys_r then
        ddrCommitAddrSys_r <= commitAddrHeldDdr_r;
        commitAckTglSys_r  <= commitReqSyncSys_r(1);
      end if;
    end if;
  end process pr_ddr_commit_obs;

  -- rstSys synchronised into clkDdr — benign power-on reset for the REA core
  -- (independent of the suspect rstDdr).
  pr_rst_sys_in_ddr : process(clkDdr)
  begin
    if rising_edge(clkDdr) then
      rstSysInDdr_r <= rstSysInDdr_r(0) & rstSys;
    end if;
  end process pr_rst_sys_in_ddr;

  -- DS-P2.167: ddrWriteIdle (clkSys) synchronized into clkDdr for pr_wp_sticky.
  pr_ddr_write_idle_sync_ddr : process(clkDdr)
  begin
    if rising_edge(clkDdr) then
      ddrWriteIdleDdrSync_r <= ddrWriteIdleDdrSync_r(0) & ddrWriteIdle;
    end if;
  end process pr_ddr_write_idle_sync_ddr;

  -- DS-T1.13: clkDdr sticky arming latches — set once on the first occurrence,
  -- hold until rstDdr. These make the A/B a single register read at any time
  -- after boot: "did AW ever fire", "did a write response ever return", "did the
  -- write engine ever leave idle" — the exact questions the DS-T1.12 wedge poses.
  pr_wp_sticky : process(clkDdr)
  begin
    if rising_edge(clkDdr) then
      if rstDdr = '1' then
        awValidSeenDdr_r  <= '0';
        awHsSeenDdr_r     <= '0';
        wValidSeenDdr_r   <= '0';
        bValidSeenDdr_r   <= '0';
        wrActiveSeenDdr_r <= '0';
        wrErrSeenDdr_r    <= '0';
      else
        if axiH2c.AWVALID = '1' then
          awValidSeenDdr_r <= '1';
        end if;
        if axiH2c.AWVALID = '1' and axiC2h.AWREADY = '1' then
          awHsSeenDdr_r <= '1';
        end if;
        if axiH2c.WVALID = '1' then
          wValidSeenDdr_r <= '1';
        end if;
        if axiC2h.BVALID = '1' then
          bValidSeenDdr_r <= '1';
        end if;
        -- DS-P2.167: sample 2-FF synchronized write-idle in clkDdr domain
        if ddrWriteIdleDdrSync_r(1) = '0' then
          wrActiveSeenDdr_r <= '1';
        end if;
        if axiC2h.BVALID = '1' and axiC2h.BRESP /= "00" then
          wrErrSeenDdr_r <= '1';
        end if;
      end if;
    end if;
  end process pr_wp_sticky;

  -- DS-T1.13 / DS-T1.21: scalar 2-FF sync the clkDdr sticky levels into
  -- clkSys. Each independent wire uses its own shift register. DS-P2.167's
  -- source-aware debug synchronization remains below: pipeBusy is clkSys
  -- native, pipeBusyDdr has one chain, and the merged CS source has one chain.
  -- DS-P3.196: register the combinational CS bit in clkDdr so the crossing
  -- launches from a flop (no logic ahead of wpDbgCsMeta_r).
  pr_wp_dbg_cs_ddr : process(clkDdr)
  begin
    if rising_edge(clkDdr) then
      wpDbgCsDdr_r <= ddrDbgResetStatus(1);
    end if;
  end process pr_wp_dbg_cs_ddr;

  pr_wp_sync : process(clkSys)
  begin
    if rising_edge(clkSys) then
      awValidSeenSync_r  <= awValidSeenSync_r(0)  & awValidSeenDdr_r;
      awHsSeenSync_r     <= awHsSeenSync_r(0)     & awHsSeenDdr_r;
      wValidSeenSync_r   <= wValidSeenSync_r(0)   & wValidSeenDdr_r;
      bValidSeenSync_r   <= bValidSeenSync_r(0)   & bValidSeenDdr_r;
      wrActiveSeenSync_r <= wrActiveSeenSync_r(0) & wrActiveSeenDdr_r;
      wrErrSeenSync_r    <= wrErrSeenSync_r(0)    & wrErrSeenDdr_r;
      wpSeenSync_r          <= wrErrSeenSync_r(1) & wrActiveSeenSync_r(1)
                             & bValidSeenSync_r(1) & wValidSeenSync_r(1)
                             & awHsSeenSync_r(1) & awValidSeenSync_r(1);

      -- bit 3: pipeBusy is native to clkSys (registered directly)
      wpDbgPipeBusy_r    <= ddrDbgResetStatus(3);
      -- bit 2: pipeBusyDdr is clkDdr (dedicated 2-FF sync)
      wpDbgPbusyDdrMeta_r <= ddrDbgResetStatus(2);
      wpDbgPbusyDdrSync_r <= wpDbgPbusyDdrMeta_r;
      -- bits 1..0: CS is clkDdr (single 2-FF sync chain avoids launch flop fan-out),
      -- launched from the clkDdr register wpDbgCsDdr_r (DS-P3.196)
      wpDbgCsMeta_r        <= wpDbgCsDdr_r;
      wpDbgCsSync_r        <= wpDbgCsMeta_r;
    end if;
  end process pr_wp_sync;

  wpDbgSync <= wpDbgPipeBusy_r & wpDbgPbusyDdrSync_r & wpDbgCsSync_r & wpDbgCsSync_r;

  -- DS-T1.13: clkSys write-plane observation word, LSB-first — matches
  -- debug/de25_datalogger.yml's decode note. EVERY field is clkSys (ddr_csr_o is
  -- registered in clkSys inside the IP; the *_seen / dbg bits are 2-FF synced
  -- above), so this is a coherent clkSys word safe for the clkSys REA
  -- (sample_clk => clkSys) — unlike the legacy clkDdr ddrCommitProbeWord,
  -- which a clkSys REA could only sample through an unsynchronised 32-bit CDC.
  writePlaneDbgWord <=
      wpDbgSync                        -- 31..28 dbg_reset_status {pipeBusy,pipeBusyDdr,uploader_cs,downloader_cs}
    & ddrCsrW.fifoStatus.write_error   -- 27     BRESP/=OKAY sticky (clkSys)
    & ddrCsrW.fifoStatus.full          -- 26     user FIFO full
    & ddrCsrW.fifoStatus.empty         -- 25     pipe empty
    & ddrCsrW.fifoStatus.chip_empty    -- 24     CDC empty (uploader sees no data — KEY)
    & wpSeenSync_r                       -- 23..18 seen: wr_err,wr_active,bvalid,wvalid,aw_hs,aw_valid
    & ddrWriteIdleSync_r(1)             -- 17     write-idle (DMA caught up)
    & rstDdrEverDeassert_r              -- 16     rstDdr ever deasserted
    & ddrCommitAddrSys_r(15 downto 0);  -- 15..0  commit addr low (progress trend)

  -- DS-P3.107: the DS-T1.6 GP1/APB-hang probe word is dropped — its question
  -- (does canfd0_apb_psel assert on a hung devmem read?) was resolved. The single
  -- USER1 REA is repurposed below to the CAN frame-FSM fixed-stuff trace.

  -- Vendor JTAG primitive lives in the platform top.  The portable core
  -- exports the exact probe and consumes only abstract TAP/trigger legs.
  -- DS-T1.13: the single USER1 REA is repurposed from the CAN destuff trace to
  -- the clkSys write-plane arming word so a live capture (if the Altera REA
  -- readback confirms — rea-issp Rung 0b) shows the AW/empty/write-idle history
  -- power-on→first-ingress. The same word is mirrored into DDR_RESET_STATUS[..]
  -- for the trustworthy devmem readback (the channel that proved DS-T1.12).
  REA_PROBE_O   <= writePlaneDbgWord;
  reaTriggerOut <= REA_TRIGGER_I;
  reaTapTck <= REA_TAP_TCK_I;
  reaTapTms <= REA_TAP_TMS_I;
  reaTapTdi <= REA_TAP_TDI_I;
  reaTapTdo <= REA_TAP_TDO_I;

  -- Per-protocol PKT_CNT_* / ERR_CNT_* fan-in (DS-P3.26). One pair per
  -- active protocol in datalogger_config.yml; QSPI / I2S regbank slots
  -- stay zero-valued because those protocols aren't present in this
  -- bitstream (their C_PROTO_IDX constants aren't emitted).
  gen_tel_i2c : if C_I2C_DATALOGGERS > 0 generate
    telemetryIn(C_INDEX_PKT_CNT_I2C  / 4).data  <= protoCounters(C_PROTO_IDX_I2C ).pkt_cnt;
    telemetryIn(C_INDEX_ERR_CNT_I2C  / 4).data  <= protoCounters(C_PROTO_IDX_I2C ).err_cnt;
    telemetryIn(C_INDEX_DROP_CNT_I2C / 4).data  <= protoCounters(C_PROTO_IDX_I2C ).drop_cnt;
  else generate
    telemetryIn(C_INDEX_PKT_CNT_I2C  / 4).data  <= (others => '0');
    telemetryIn(C_INDEX_ERR_CNT_I2C  / 4).data  <= (others => '0');
    telemetryIn(C_INDEX_DROP_CNT_I2C / 4).data  <= (others => '0');
  end generate gen_tel_i2c;
  telemetryIn(C_INDEX_PKT_CNT_I2C  / 4).valid <= '1';
  telemetryIn(C_INDEX_ERR_CNT_I2C  / 4).valid <= '1';
  telemetryIn(C_INDEX_DROP_CNT_I2C / 4).valid <= '1';

  gen_tel_spi : if C_SPI_DATALOGGERS > 0 generate
    telemetryIn(C_INDEX_PKT_CNT_SPI  / 4).data  <= protoCounters(C_PROTO_IDX_SPI ).pkt_cnt;
    telemetryIn(C_INDEX_ERR_CNT_SPI  / 4).data  <= protoCounters(C_PROTO_IDX_SPI ).err_cnt;
    telemetryIn(C_INDEX_DROP_CNT_SPI / 4).data  <= protoCounters(C_PROTO_IDX_SPI ).drop_cnt;
  else generate
    telemetryIn(C_INDEX_PKT_CNT_SPI  / 4).data  <= (others => '0');
    telemetryIn(C_INDEX_ERR_CNT_SPI  / 4).data  <= (others => '0');
    telemetryIn(C_INDEX_DROP_CNT_SPI / 4).data  <= (others => '0');
  end generate gen_tel_spi;
  telemetryIn(C_INDEX_PKT_CNT_SPI  / 4).valid <= '1';
  telemetryIn(C_INDEX_ERR_CNT_SPI  / 4).valid <= '1';
  telemetryIn(C_INDEX_DROP_CNT_SPI / 4).valid <= '1';

  gen_tel_uart : if C_UART_DATALOGGERS > 0 generate
    telemetryIn(C_INDEX_PKT_CNT_UART / 4).data  <= protoCounters(C_PROTO_IDX_UART).pkt_cnt;
    telemetryIn(C_INDEX_ERR_CNT_UART / 4).data  <= protoCounters(C_PROTO_IDX_UART).err_cnt;
    telemetryIn(C_INDEX_DROP_CNT_UART / 4).data  <= protoCounters(C_PROTO_IDX_UART).drop_cnt;
    -- DS-T3.54: capture-FIFO entries the UART dataloggers refused while FULL (EDGE_OVF_CNT_UART, 0x012C).
    telemetryIn(C_INDEX_EDGE_OVF_CNT_UART / 4).data <= protoCounters(C_PROTO_IDX_UART).ovf_cnt;
  else generate
    telemetryIn(C_INDEX_PKT_CNT_UART / 4).data  <= (others => '0');
    telemetryIn(C_INDEX_ERR_CNT_UART / 4).data  <= (others => '0');
    telemetryIn(C_INDEX_DROP_CNT_UART / 4).data  <= (others => '0');
    telemetryIn(C_INDEX_EDGE_OVF_CNT_UART / 4).data <= (others => '0');
  end generate gen_tel_uart;
  telemetryIn(C_INDEX_PKT_CNT_UART / 4).valid <= '1';
  telemetryIn(C_INDEX_ERR_CNT_UART / 4).valid <= '1';
  telemetryIn(C_INDEX_DROP_CNT_UART / 4).valid <= '1';
  telemetryIn(C_INDEX_EDGE_OVF_CNT_UART / 4).valid <= '1';

  gen_tel_edge : if C_EDGE_DATALOGGERS > 0 generate
    telemetryIn(C_INDEX_PKT_CNT_EDGE / 4).data  <= protoCounters(C_PROTO_IDX_EDGE).pkt_cnt;
    telemetryIn(C_INDEX_ERR_CNT_EDGE / 4).data  <= protoCounters(C_PROTO_IDX_EDGE).err_cnt;
  else generate
    telemetryIn(C_INDEX_PKT_CNT_EDGE / 4).data  <= (others => '0');
    telemetryIn(C_INDEX_ERR_CNT_EDGE / 4).data  <= (others => '0');
  end generate gen_tel_edge;
  telemetryIn(C_INDEX_PKT_CNT_EDGE / 4).valid <= '1';
  telemetryIn(C_INDEX_ERR_CNT_EDGE / 4).valid <= '1';

  -- DS-T2.56: CAN (DS-P3.100, DS-P2.121: tied off when CAN is not in the active mix) + JTAG (DS-P3.56)
  -- PKT/ERR counters.
  telemetryIn(C_INDEX_PKT_CNT_CAN  / 4).data  <= (others => '0');
  telemetryIn(C_INDEX_PKT_CNT_CAN  / 4).valid <= '1';
  telemetryIn(C_INDEX_ERR_CNT_CAN  / 4).data  <= (others => '0');
  telemetryIn(C_INDEX_ERR_CNT_CAN  / 4).valid <= '1';

  gen_tel_jtag : if C_JTAG_DATALOGGERS > 0 generate
    telemetryIn(C_INDEX_PKT_CNT_JTAG / 4).data  <= protoCounters(C_PROTO_IDX_JTAG).pkt_cnt;
    telemetryIn(C_INDEX_ERR_CNT_JTAG / 4).data  <= protoCounters(C_PROTO_IDX_JTAG).err_cnt;
  else generate
    telemetryIn(C_INDEX_PKT_CNT_JTAG / 4).data  <= (others => '0');
    telemetryIn(C_INDEX_ERR_CNT_JTAG / 4).data  <= (others => '0');
  end generate gen_tel_jtag;
  telemetryIn(C_INDEX_PKT_CNT_JTAG / 4).valid <= '1';
  telemetryIn(C_INDEX_ERR_CNT_JTAG / 4).valid <= '1';

  -- DS-T2.22 mechanism B: DDR ring-full backpressure-active cycle count — the
  -- only counter that sees the upstream real-time loss when the consumer falls
  -- behind (the per-protocol DROP_CNT can't: no frame even forms).
  telemetryIn(C_INDEX_DDR_BACKPRESSURE_CNT / 4).data  <= std_logic_vector(ddrBackpressureCnt_r);
  telemetryIn(C_INDEX_DDR_BACKPRESSURE_CNT / 4).valid <= '1';

  -- DS-P2.51 Phase 2: injector STATUS slots (RO).
  telemetryIn(C_INDEX_I2C_INJ_STATUS / 4).data  <= i2cInjStatusW;
  telemetryIn(C_INDEX_I2C_INJ_STATUS / 4).valid <= '1';
  telemetryIn(C_INDEX_SPI_INJ_STATUS / 4).data  <= spiInjStatusW;
  telemetryIn(C_INDEX_SPI_INJ_STATUS / 4).valid <= '1';

  -- DDR ring locator + write pointer (DS-P3.27 Phase B). RING_READ_PTR is RW:
  -- SW writes it, and the PL now CONSUMES it as the ring drain pointer (read
  -- via regsOutLocal → i_ddr_burst.csr_rd_ptr_addr_i, DS-P2.59) — so it is
  -- not injected on the telemetryIn (RO read-back) path.
  telemetryIn(C_INDEX_RING_WRITE_PTR / 4).data  <= std_logic_vector(ringWriteCnt_r);
  telemetryIn(C_INDEX_RING_WRITE_PTR / 4).valid <= '1';
  telemetryIn(C_INDEX_RING_BASE_LOW  / 4).data  <= C_RING_BASE_LOW;
  telemetryIn(C_INDEX_RING_BASE_LOW  / 4).valid <= '1';
  telemetryIn(C_INDEX_RING_BASE_HIGH / 4).data  <= C_RING_BASE_HIGH;
  telemetryIn(C_INDEX_RING_BASE_HIGH / 4).valid <= '1';
  telemetryIn(C_INDEX_RING_BYTES     / 4).data  <= C_RING_BYTES;
  telemetryIn(C_INDEX_RING_BYTES     / 4).valid <= '1';

  -- DS-T5: identity / build-metadata slots. These are static constants
  -- from rom_info_pkg.vhd (regenerated by gen_build_metadata.py at synth
  -- time). The inner regbank's reset-time C_INIT_REGBANK only seeds the
  -- underlying RAM at reset, but the read path goes through telemetryIn
  -- → regs_in → reg_bank. Without these drivers the slots read zero,
  -- which is what PS-LOOP-REQ-1 + REQ-2 (run_self_test) caught.
  telemetryIn(C_INDEX_GIT_HASH          / 4).data  <= C_GIT_HASH;
  telemetryIn(C_INDEX_GIT_HASH          / 4).valid <= '1';
  telemetryIn(C_INDEX_SYSTEM_VERSION    / 4).data  <= C_SYSTEM_VERSION;
  telemetryIn(C_INDEX_SYSTEM_VERSION    / 4).valid <= '1';
  telemetryIn(C_INDEX_BUILD_DATE        / 4).data  <= C_BUILD_DATE;
  telemetryIn(C_INDEX_BUILD_DATE        / 4).valid <= '1';
  telemetryIn(C_INDEX_REGBANK_VERSION   / 4).data  <= C_REGBANK_VERSION;
  telemetryIn(C_INDEX_REGBANK_VERSION   / 4).valid <= '1';
  -- REGBANK_NUM_WORDS / CONFIG_NUM_WORDS are driven inside
  -- system_regbank_wrapper from the generated rom_info_pkg word counts of
  -- the hex files it loads (DS-P1.82, DS-P2.249).

  ---------------------------------------------------------------------------
  -- LEDs: heartbeat + activity mirrors.
  ---------------------------------------------------------------------------
  pr_heartbeat : process(clkSys)
  begin
    if rising_edge(clkSys) then
      hbDiv_r <= hbDiv_r + 1;
    end if;
  end process pr_heartbeat;

  LED(0) <= hbDiv_r(hbDiv_r'high);                -- ~1 Hz blink (~0.75 Hz at 100 MHz)
  LED(1) <= fifoCsr.fifoStatus.full;     -- burst FIFO full warning
  LED(2) <= fifoCsr.fifoStatus.overflow; -- burst overflow sticky
  -- DDR-P3.10: LED reflects input-side back-pressure (skid full →
  -- pipe is consuming as fast as producer; ready=0 means stalling).
  ddrBusy <= not ddrSAxisReady;
  LED(3)   <= ddrBusy;                         -- DDR DMA back-pressured

end architecture rtl;
