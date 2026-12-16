<!-- rr:fdd v1 ip=stimulus -->
<!-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# stimulus — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:0606c3db8b57ac34 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `stimulus` v0.3

## Canonical References

- **Requirements** — `requirements.yml`: STIM-REQ-1 (behavioral), STIM-REQ-13 (behavioral), STIM-REQ-2 (behavioral), STIM-REQ-3 (behavioral), STIM-REQ-4 (behavioral), STIM-REQ-9 (behavioral), STIM-REQ-10 (negative), STIM-REQ-5 (behavioral), … (+12 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - `SPI` — spi master
  - clocks: `CLK`
  - resets: `RST`
  - 19 scalar port(s)
  - parameters: `G_CLK_HZ`=100_000_000
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| STIM-REQ-1 | behavioral | With CONTROL[0]=1 and UART_DATA written while idle, UART_TX_O emits a correct 8N1 LSB-first frame (start=0, 8 data bits matching the written byte, stop=1) at the configured BAUD_DIV bit period. Observed at `SRC_UART_TX`: hw/sim/tb_stimulus_gen_loop.vhd:146 wires UART_TX_O to stim_uart_tx_w, :182 feeds it to ds_emio_mux UART0_TX, and ds_emio_mux.vhd:150 gives SRC_UART_TX = UART0_TX when EMIO_MUX_SEL(1) = '1' (the tests set it, _stim_common.py:81). |
| STIM-REQ-13 | behavioral | Break pattern. With CONTROL[0]=1 and CONTROL[1]=1, a UART_DATA write while idle sends DATA[15:0] breaks (0 = 1): each holds UART_TX_O low for CONTROL[15:8] bit-times (0 = 1), then high for one bit-time, at the configured BAUD_DIV; the line idles high afterwards. With CONTROL[1]=0 the generator sends 8N1 frames exactly as before. Purpose: with 13 or more low bit-times no UART format fits, so an autoSync calibration of the UART datalogger fails and reports CALIBRATION_TIMEOUT on silicon. Observed at the UART datalogger's `UART_IN` on the Zybo core seam (tb_stimulus_core_seam_zybo.vhd, G_STIM_DRIVES_EMIO true): UART_TX_O => stim_uart_tx_w (deepskopion_core.vhd:1862); emio_uart_tx_w = stim_uart_tx_w when STIM_UART_CONTROL(0) = '1' (:928, :931); uart0TxW = emio_uart_tx_w when EMIO_MUX_SEL(9) = '0' (:947); ds_emio_mux SRC_UART_TX = UART0_TX when EMIO_MUX_SEL(1) = '1' (ds_emio_mux.vhd:150) => src_uart_tx_w (:1052); board_pin(JB0) = src_uart_tx_w (:1081) = capture_pin(36) (:1157, datalogger_config_pkg.vhd:102); UART_IN = mappedUART(0), its glitch-filtered copy (datalogger_gather.vhd:372, :389). |
| STIM-REQ-2 | behavioral | With CONTROL[0]=0 (disabled), UART_TX_O idles high regardless of any pending DATA write — the disabled generator never drives a frame. Observed at `SRC_UART_TX`, the same path as STIM-REQ-1 (hw/sim/tb_stimulus_gen_loop.vhd:146, :182; ds_emio_mux.vhd:150, EMIO_MUX_SEL(1) = '1'). |
| STIM-REQ-3 | behavioral | With CONTROL[0]=1, CONTROL[7:1]=target address and I2C_DATA written while idle, the generator emits START, the 7-bit address + W(0), releases SDA for the address-ACK slot, shifts out the DATA byte MSB-first, releases SDA for the data-ACK slot, then STOP — a complete, protocol-correct I2C write transaction on the open-drain bus. Observed on the open-drain bus `I2C0_BUS_SDA` / `I2C0_BUS_SCL`: hw/sim/tb_stimulus_gen_loop.vhd:151-154 wire I2C_SCL_O/T and I2C_SDA_O/T to ds_emio_mux I2C0_SCL_O/T and I2C0_SDA_O/T (:183-186); ds_emio_mux.vhd:121-125 drive the bus low iff a driver pulls low (T = '0' and O = '0'), else high, so the bus equals the generator's drive wherever the target does not pull SDA low (the ACK slots); no mux bit gates it. |
| STIM-REQ-4 | behavioral | A full STIM-REQ-3 transaction against an ENABLED i2c_injector (matching address) is ACKed by the responder (SDA driven low by the injector on `I2C0_BUS_SDA` during both ACK slots) and the byte the generator sent is NOT interpreted as a read response — i.e. the responder's own FIFO state is unaffected by a master WRITE. |
| STIM-REQ-9 | behavioral | INPUT DOMAIN. `STIM_I2C_CONTROL`[9:8] advertises byte_count-1 in the range 0..3 and `STIM_I2C_DATA` packs that many bytes little-endian (the first wire byte in [7:0]). One DATA register write with address 0x50, count 3 and I2C_DATA=0x003ECDAB emits exactly START, address+W, AB, CD, 3E, STOP; the address and every data byte have one intervening released ACK slot. |
| STIM-REQ-10 | negative | A multi-byte I2C DATA register write NEVER inserts STOP/START between packed bytes and NEVER repeats the address. Restoring the historical one-byte-then-STOP behavior must fail the shared transaction oracle. |
| STIM-REQ-5 | behavioral | With CONTROL[0]=1 and SPI_DATA written while idle, the generator asserts SS_O low, shifts SPI_DATA out on MOSI_O MSB-first across 8 SCLK_O rising edges (mode 0: CPOL=0/CPHA=0), then releases SS_O — a complete, protocol-correct SPI transfer frame. Observed at `SPI0_BUS_SCLK`, `SPI0_BUS_MOSI` and `SPI0_CS_GPIO`: hw/sim/tb_stimulus_gen_loop.vhd:159-161 wire SPI_SCLK_O, SPI_MOSI_O and SPI_SS_O; ds_emio_mux.vhd:128-130 pass SCLK and MOSI to the bus unconditionally, and hw/sim/tb_stimulus_gen_loop.vhd:166 gives SPI0_CS_GPIO = SPI_SS_O. |
| STIM-REQ-6 | behavioral | A full STIM-REQ-5 transfer against an ENABLED spi_injector preloaded with a response byte drives that byte back on the resolved `SPI0_BUS_MISO` line while CS is asserted (spi0CsGpioW low) — the generator's CS framing is compatible with the responder's CS_N source (the EMIO-GPIO leg, not the native SPI0_SS_O). |
| STIM-REQ-7 | behavioral | With EDGE_CONTROL[0]=1, `SRC_EDGE_OUT`/`CAPTURE_EDGE0` free-runs as a 50% duty toggle whose half-period (in clk_sys cycles) matches EDGE_CONTROL[19:4]; with EDGE_CONTROL[0]=0, EDGE_O stays low regardless of prior state. |
| STIM-REQ-11 | behavioral | With EDGE_CONTROL[1:0]=11, EDGE_O emits the finite canonical vector (10000 ns,1), (10200 ns,0), (10520 ns,1), (10800 ns,0), then holds low. Every transition is on the advertised sample-clock grid at both supported 50 MHz Intel and 100 MHz Xilinx clocks. Observed at `CAPTURE_EDGE0`: hw/sim/tb_stimulus_gen_loop.vhd:163 wires EDGE_O to stim_edge_w and :166 gives CAPTURE_EDGE0 = stim_edge_w when STIM_EDGE_SEL = '1' (the test sets it). |
| STIM-REQ-12 | negative | Finite canonical EDGE mode NEVER emits a fifth transition and NEVER substitutes a free-running periodic tail. A changed level, interval, missing transition, or extra transition must fail the shared CaptureCase and Xilinx edge-to-DDR baseline binding. |
| STIM-REQ-8 | invariant | The v1 write-strobe idiom NEVER queues more than one pending transaction: a DATA write that lands while the corresponding generator is mid-frame/mid-transaction is dropped (ignored), not buffered or glitched onto the output mid-frame. |
| STIM-SEAM-REQ-1 | behavioral | The regbank -> C_INDEX_STIM_EDGE_CONTROL unpack -> ds_stimulus_gen -> DE25-top-mirrored loopback -> ds_emio_mux EMIO_MUX_SEL bit[7] priority chain reaches deepskopion_core's `PROBE_CAPTURE_EDGE0` tap (internal capture_pin(42)) when bit[7]=1, and is gated OFF (does not leak through) when bit[7]=0. |
| STIM-SEAM-REQ-2 | behavioral | The regbank -> C_INDEX_STIM_UART_* unpack -> ds_stimulus_gen UART TX -> DE25-top-mirrored loopback (stim_uart_tx_o -> emio_uart_tx_i) reaches deepskopion_core's `PROBE_CAPTURE_UART36` tap (internal capture_pin(36)) as a correct 8N1 frame, end to end through the real regbank on the real core. |
| STIM-SEAM-REQ-3 | behavioral | The regbank -> C_INDEX_STIM_I2C_* unpack (including the stim_i2c_data_vld_w write-strobe tap) -> ds_stimulus_gen I2C master -> DE25-top-mirrored loopback reaches deepskopion_core's own `PROBE_CAPTURE_I2C_SCL`/`PROBE_CAPTURE_I2C_SDA` taps (internal capture_pin(12)/(13)) as a real START condition, end to end through the real regbank on the real core. |
| STIM-SEAM-REQ-4 | behavioral | The regbank -> C_INDEX_STIM_SPI_* unpack -> ds_stimulus_gen SPI master -> DE25-top-mirrored loopback reaches deepskopion_core's `PROBE_CAPTURE_SPI_CS` tap (internal capture_pin(20)) via the REAL GPIO-CS decode chain (spi0CsGpioW <= gpio_o_w(0) when gpio_t_w(0)='0' else '1', deepskopion_core.vhd:1322 — STIM-REQ-6's actual silicon CS source), asserting for the duration of the transfer — not just the dead native SPI0_SS_O. |
| STIM-SEAM-REQ-5 | behavioral | With G_STIM_DRIVES_EMIO true, while a protocol's STIM_*_CONTROL bit[0] is set the generator drives that protocol's EMIO legs inside the core (UART TX; I2C SCL/SDA output and tristate; SPI SCLK, MOSI, SS and the GPIO chip-select), and the PS EMIO level on those legs does not reach the capture pins. |
| STIM-SEAM-REQ-6 | behavioral | With G_STIM_DRIVES_EMIO true and a protocol's STIM_*_CONTROL bit[0] clear, that protocol's capture pins follow the PS EMIO legs exactly as before, including after the bit has been set and cleared again. |
| STIM-SEAM-REQ-7 | behavioral | With G_STIM_DRIVES_EMIO true, the finite canonical edge vector (STIM_EDGE_CONTROL 0x3, EMIO_MUX_SEL bit[7]) reaches deepskopion_core's `PROBE_CAPTURE_EDGE0` tap (internal capture_pin(42)) with the levels 1,0,1,0 and the inter-transition deltas 200, 320 and 280 ns of de_c0_stimulus_contract.EDGE_TRANSITIONS, and no periodic tail. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  stimulus["stimulus"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `a619c8fe` on 2026-12-04.

`ds_stimulus_gen` is a fabric-side traffic source for the datalogger self-validation loop. It contains four independent generators: a UART transmitter, an I2C write master, an SPI master and an edge source (`ds_stimulus_gen.vhd:13-53`).

Every byte the block puts on a bus is built from its `*_CONTROL` and `*_DATA` inputs (the I2C address byte from `I2C_CONTROL[7:1]`, `ds_stimulus_gen.vhd:338`). The entity has no bus input (`ds_stimulus_gen.vhd:74-107`), and no processor peripheral is in the path (`ip.yml` description).

A protocol generator runs one frame or transaction per write to its `*_DATA` register while its `*_CONTROL[0]` enable bit is set and the generator is idle. The edge source runs continuously or plays one fixed four-transition vector, selected by `EDGE_CONTROL`.

| Item | Value | Source |
|---|---|---|
| Entity | `ds_stimulus_gen`, architecture `rtl` | `ds_stimulus_gen.vhd:68`, `:110` |
| Language | VHDL-2008 | `ds_stimulus_gen.vhd:9` |
| Library | `tich` | `ip.yml` |
| IP version | 0.3 | `requirements.yml:23` |
| IP dependencies | none | `ip.yml` (no `build.ips`) |

## Theory of Operation

### Clock, reset and generic

| Item | Behaviour | Source |
|---|---|---|
| `CLK` | Single clock. Every process is `rising_edge(CLK)`. | `ds_stimulus_gen.vhd:181-589` |
| `RST` | Active high, synchronous (sampled inside the clocked processes). | `:202`, `:316`, `:467`, `:547` |
| Per-generator reset | Each generator is held in reset while `RST = '1'` or its `*_CONTROL(0) = '0'`. Clearing the enable bit aborts a frame in progress. | `:202`, `:316`, `:467`, `:547` |
| `G_CLK_HZ` | `positive`, default `100_000_000`. Sets `C_EDGE_QUANTUM_CYCLES`, used only by the finite edge mode (`:170`, `:559-571`); the concurrent assertion checks it in all modes. | `:72` |
| Concurrent assertion | `G_CLK_HZ >= 50_000_000` and `G_CLK_HZ mod 50_000_000 = 0`, else `severity failure`. | `:174-176` |
| `C_EDGE_QUANTUM_CYCLES` | `G_CLK_HZ / 50_000_000` cycles = 20 ns. | `:170` |

State held in reset (enable clear or `RST` high):

| Generator | Reset values |
|---|---|
| UART | state `S_IDLE`, `UART_TX_O` = '1', bit-time counter 0 |
| I2C | state `S_I2C_IDLE`, phase `P_LOW`, SCL and SDA released (`*_T` = '1'), phase counter 0 |
| SPI | state `S_SPI_IDLE`, `SPI_SCLK_O` = '0', `SPI_SS_O` = '1', counter 0. `SPI_MOSI_O` keeps its last value. |
| Edge | counter 0, `EDGE_O` = '0', finite-vector step 0 |

The three write-strobe delay registers (`uartVldD_r`, `i2cVldD_r`, `spiVldD_r`) have no reset (`:181-188`).

### Ports

| Port | Dir | Width | Function |
|---|---|---|---|
| `CLK` | in | 1 | clock |
| `RST` | in | 1 | synchronous reset, active high |
| `UART_CONTROL` | in | 32 | [0] enable, [1] break pattern, [15:8] low bit-times per break |
| `UART_BAUD_DIV` | in | 32 | clock cycles per UART bit |
| `UART_DATA` | in | 32 | [7:0] byte to send; [15:0] break count in break mode |
| `UART_DATA_VLD` | in | 1 | write strobe, triggers one frame or break sequence |
| `UART_TX_O` | out | 1 | UART line, idles high |
| `I2C_CONTROL` | in | 32 | [0] enable, [7:1] 7-bit target address, [9:8] byte count minus 1 |
| `I2C_CLK_DIV` | in | 32 | clock cycles per SCL quarter period |
| `I2C_DATA` | in | 32 | packed data bytes, first wire byte in [7:0] |
| `I2C_DATA_VLD` | in | 1 | write strobe, triggers one transaction |
| `I2C_SCL_O`, `I2C_SDA_O` | out | 1 | constant '0' |
| `I2C_SCL_T`, `I2C_SDA_T` | out | 1 | '0' pulls the line low, '1' releases it |
| `SPI_CONTROL` | in | 32 | [0] enable |
| `SPI_CLK_DIV` | in | 32 | clock cycles per SCLK half period |
| `SPI_DATA` | in | 32 | [7:0] byte to shift out |
| `SPI_DATA_VLD` | in | 1 | write strobe, triggers one transfer |
| `SPI_SCLK_O` | out | 1 | SCLK, idles low |
| `SPI_MOSI_O` | out | 1 | MOSI |
| `SPI_SS_O` | out | 1 | chip select, active low, idles high |
| `EDGE_CONTROL` | in | 32 | [0] enable, [1] finite mode, [19:4] half period in clock cycles |
| `EDGE_O` | out | 1 | edge output |

Source: `ds_stimulus_gen.vhd:74-107`, `requirements.yml:31-62`. Unlisted `*_CONTROL` and `*_DATA` bits are not read.

### Write strobe and trigger rule

Each `*_DATA_VLD` input is registered once and edge-detected: `pulse = VLD and not VLD_delayed` (`:181-191`). One rising edge of `*_DATA_VLD` gives one single-cycle trigger, however long the strobe stays high.

A trigger is used only in the idle state of its generator (`:213-233`, `:334-344`, `:479-487`). A trigger that arrives while the generator is mid-frame, or while it is disabled, is dropped. There is no queue (requirement STIM-REQ-8).

At the trigger the generator latches its payload and its per-transaction configuration:

| Generator | Latched at trigger | Read every cycle |
|---|---|---|
| UART | `UART_DATA[7:0]`, or in break mode `UART_CONTROL[15:8]` and `UART_DATA[15:0]`; `UART_CONTROL(1)` selects the mode | `UART_BAUD_DIV` |
| I2C | `I2C_CONTROL[7:1]`, `I2C_CONTROL[9:8]`, `I2C_DATA[31:0]` | `I2C_CLK_DIV` |
| SPI | `SPI_DATA[7:0]` | `SPI_CLK_DIV` |

The dividers are not latched: a divider change during a frame changes the remaining bit timing (`:207`, `:323`, `:473`).

### UART transmitter

Bit time: `max(UART_BAUD_DIV, 2)` clock cycles (`:207-210`). `UART_TX_O` is a register written in each state, so the line follows a state change one clock later.

| State | `UART_TX_O` | Duration | Next |
|---|---|---|---|
| `S_IDLE` | '1' | until trigger | `S_BRK_LOW` if `UART_CONTROL(1) = '1'`, else `S_START` |
| `S_START` | '0' | 1 bit time | `S_DATA` |
| `S_DATA` | `shift(0)` | 8 bit times, LSB first, register shifts right | `S_STOP` |
| `S_STOP` | '1' | 1 bit time | `S_IDLE` |
| `S_BRK_LOW` | '0' | low count bit times | `S_BRK_HIGH` |
| `S_BRK_HIGH` | '1' | 1 bit time | `S_IDLE` after the last break, else `S_BRK_LOW` |

Normal mode sends one 8N1 frame (start bit, 8 data bits LSB first, one stop bit) per trigger (`:235-266`).

Break mode (`UART_CONTROL(1) = '1'`) sends a sequence of breaks (`:213-228`, `:268-294`):

| Parameter | Source | Value 0 means |
|---|---|---|
| Low bit times per break | `UART_CONTROL[15:8]` | 1 |
| Number of breaks | `UART_DATA[15:0]` | 1 |

Each break is the low time followed by one high bit time. The line idles high afterwards. With 13 or more low bit times no UART frame format fits the line, which makes an auto-synchronising UART datalogger fail its calibration (requirement STIM-REQ-13).

### I2C write master

The master is open drain: `I2C_SCL_O` and `I2C_SDA_O` are constant '0', and `I2C_SCL_T` / `I2C_SDA_T` select between pulling low ('0') and releasing ('1') (`:307-310`). The entity has no SCL or SDA input, so the master does not observe ACK, NACK or clock stretching.

Each bit has four phases (`t_i2c_phase`: `P_LOW`, `P_RISE`, `P_HIGH`, `P_FALL`). Each phase lasts `max(I2C_CLK_DIV, 2)` clock cycles (`:323-331`). One SCL period is therefore 4 × divider cycles.

The action of a phase takes effect at the end of that phase. Within a bit, SDA changes one phase after SCL falls and one phase before SCL is released; SCL is high for two phases and low for two phases.

| State | Action per phase | Next |
|---|---|---|
| `S_I2C_IDLE` | SCL and SDA released. On trigger: latch address, first byte, data word, byte count. | `S_I2C_START` |
| `S_I2C_START` | `P_LOW` release both, `P_RISE` pull SDA low, `P_HIGH` pull SCL low | `S_I2C_ADDR` |
| `S_I2C_ADDR` | 8 bits: 7 address bits MSB first, then R/W = 0 (write). SDA set in `P_LOW`, SCL released in `P_RISE`, SCL pulled low in `P_FALL`. | `S_I2C_ADDR_ACK` |
| `S_I2C_ADDR_ACK` | SDA released for one bit (ACK slot) | `S_I2C_DATA` |
| `S_I2C_DATA` | 8 data bits MSB first, same phase pattern | `S_I2C_DATA_ACK` |
| `S_I2C_DATA_ACK` | SDA released for one bit. If bytes remain, the data word shifts right by 8 and the next byte loads. | `S_I2C_DATA` or `S_I2C_STOP` |
| `S_I2C_STOP` | SDA held low, SCL released in `P_RISE`, SDA released in `P_HIGH` | `S_I2C_IDLE` |

Source: `ds_stimulus_gen.vhd:333-447`.

| Transaction parameter | Value |
|---|---|
| Data bytes per trigger | `I2C_CONTROL[9:8] + 1`, 1 to 4 (`:341`) |
| Byte order on the wire | `I2C_DATA[7:0]` first, then [15:8], [23:16], [31:24] (`:424-425`) |
| Address phase | once per transaction; no repeated START or STOP between bytes (STIM-REQ-10) |
| Length | 4 START phases + 36 address and ACK phases + 36 phases per data byte + 4 STOP phases |

Example from STIM-REQ-9: address 0x50, `I2C_CONTROL[9:8]` = 2, `I2C_DATA` = 0x003ECDAB gives START, 0xA0, ACK slot, 0xAB, ACK slot, 0xCD, ACK slot, 0x3E, ACK slot, STOP.

### SPI master

Mode 0 (CPOL = 0, CPHA = 0), 8 bits, MSB first, push-pull outputs. The half period is `SPI_CLK_DIV` clock cycles, with 0 treated as 1 (`:473-476`).

| State | Action | Duration | Next |
|---|---|---|---|
| `S_SPI_IDLE` | SCLK low. On trigger: latch `SPI_DATA[7:0]`, drive `SPI_SS_O` low. | until trigger | `S_SPI_CS_SETUP` |
| `S_SPI_CS_SETUP` | at the end: MOSI = bit 7 | 1 half period | `S_SPI_LOW` |
| `S_SPI_LOW` | at the end: SCLK rises | 1 half period | `S_SPI_HIGH` |
| `S_SPI_HIGH` | at the end: SCLK falls; next bit on MOSI unless 8 bits are done | 1 half period | `S_SPI_LOW` or `S_SPI_CS_HOLD` |
| `S_SPI_CS_HOLD` | at the end: `SPI_SS_O` high | 1 half period | `S_SPI_IDLE` |

Source: `ds_stimulus_gen.vhd:478-531`.

| Timing (in half periods) | Value |
|---|---|
| `SPI_SS_O` fall to first SCLK rise | 2 |
| MOSI setup before each SCLK rise | 1 |
| Last SCLK fall to `SPI_SS_O` rise | 1 |
| `SPI_SS_O` low time per transfer | 18 |

MOSI changes only at the end of `S_SPI_CS_SETUP` and on the clock edge that drives SCLK low (`:492`, `:510-515`), so a mode-0 slave samples it on the SCLK rising edge. After a transfer MOSI keeps the last bit shifted.

### Edge source

The edge source has no write strobe; `EDGE_CONTROL` acts directly (`:543-589`).

| `EDGE_CONTROL[1:0]` | Mode | `EDGE_O` |
|---|---|---|
| `x0` | disabled | '0', counter and step cleared |
| `01` | free running | toggles every `EDGE_CONTROL[19:4]` clock cycles at a fixed divider (0 treated as 1), 50 % duty, starts low after a disabled cycle (`:547-550`, `:577-586`) |
| `11` | finite vector | four transitions, then held low |

Finite vector, counted in 20 ns quanta from the cycle the enable takes effect (`:557-575`):

| Step | Wait | Time after enable | `EDGE_O` after the step |
|---|---|---|---|
| 0 | 500 quanta | 10 000 ns | 1 |
| 1 | 10 quanta | 10 200 ns | 0 |
| 2 | 16 quanta | 10 520 ns | 1 |
| 3 | 14 quanta | 10 800 ns | 0 |
| 4 | none | hold | 0 |

The process has no edge detector on the enable bit. A clock edge with `EDGE_CONTROL(0)` = 0 clears the counter, the level and the step (`ds_stimulus_gen.vhd:547-550`); only from that state does the finite vector start with the full 10 us interval at level 0. Free-running mode never changes the step, so switching `EDGE_CONTROL(1)` from 0 to 1 while enabled enters step 0 with the 16-bit counter and the level left by free-running mode (`:166`, `:551-560`, `:576-587`). Step 0 ends when the counter equals its terminal count (500 quanta minus one, compared for equality), so the first interval is shorter than 10 us when the inherited count is below it, and lasts until the counter wraps past 65535 and reaches it when the inherited count is above it. The line can be 1 during step 0. Switching back to free-running and then to finite again keeps the step, so a finished vector does not replay. Writing the finite value while the register already holds it does not replay the vector either; the canonical sequence is a write of 0, then the finite value. With `G_CLK_HZ` = 50 MHz a quantum is 1 cycle; with 100 MHz it is 2 cycles. The edge counter is 16 bits wide.

## Architecture

One entity with five clocked processes and concurrent output assignments. No sub-components are instantiated.

| Process | Function | Lines |
|---|---|---|
| `pr_vld_edge` | registers the three `*_DATA_VLD` strobes for edge detection | `:181-191` |
| `pr_uart` | UART 8N1 and break-pattern FSM | `:198-299` |
| `pr_i2c` | I2C phase counter and transaction FSM | `:312-451` |
| `pr_spi` | SPI mode-0 FSM | `:463-534` |
| `pr_edge` | free-running toggle and finite vector | `:543-589` |

The four generators share only `CLK` and `RST` (`:198-299`, `:312-451`, `:463-534`, `:543-589`). Each has its own enable bit, counters and state, so all four can run at the same time.

The control interface follows the injector idiom of the responder IPs: `*_CONTROL` holds the enable and per-protocol configuration, and a write to `*_DATA` both supplies the payload and triggers one transaction (`:55-61`). In the integrated design the `*_CONTROL`, `*_DIV` and `*_DATA` ports are driven from the regbank `STIM_*` slots, and the `*_DATA_VLD` strobes from the regbank write-valid taps (requirements STIM-SEAM-REQ-1 to STIM-SEAM-REQ-4).

| Integration path | Described by |
|---|---|
| Generator outputs into the EMIO capture mux and the datalogger capture pins | STIM-REQ-1, STIM-REQ-3, STIM-REQ-5, STIM-REQ-11 |
| I2C and SPI outputs against the on-chip responders | STIM-REQ-4, STIM-REQ-6 |
| Core with generic `G_STIM_DRIVES_EMIO` true: the generator drives a protocol's EMIO legs while its enable bit is set; with the bit clear the legs follow the processor EMIO | STIM-SEAM-REQ-5, STIM-SEAM-REQ-6 |

Verification setup (`ip.yml`):

| Item | Value |
|---|---|
| Test directory | `hw/sim/cocotb/tests/stimulus` (one test per file; core-level tests in `core_seam/`) |
| Simulator | nvc |
| Waveform format | fst |
| Synthesis source | `ds_stimulus_gen.vhd`, mode `rtl` |

## Items to confirm

- The generic is named `G_CLK_HZ` but only the finite edge mode uses its value (`:170`, `:559-571`); the assertion at `:174-176` applies to all modes. The other three generators are timed purely in clock cycles from their divider inputs. Confirm that this is the intended scope.
- At the end of the last data ACK slot, SCL and SDA are pulled low in the same clock cycle (`:422`, `:430`). When the target acknowledged, SDA is already low. When it did not, both lines fall together; whether a receiver can read this as a START condition is not covered by the sources.
- Setup and hold times against the I2C standard bus modes are not stated in the sources.
- Divider values are read every cycle, not latched at the trigger (`:207`, `:323`, `:473`, `:577`). Whether register writes to `*_DIV` during a frame are excluded by the software is not stated in this IP.
- The `S_SPI_CS_HOLD` state does not clear its counter on exit; the next trigger clears it in `S_SPI_IDLE`. No functional effect was found.
