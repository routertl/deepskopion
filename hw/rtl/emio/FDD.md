<!-- rr:fdd v1 ip=emio -->
<!-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# emio — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:2292889c50b3425e -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `emio` v0.1

## Canonical References

- **Requirements** — `requirements.yml`: EMIO-LOOP-REQ-5 (behavioral), EMIO-LOOP-REQ-6 (behavioral), EMIO-LOOP-REQ-7 (behavioral)
- **Interfaces** — `requirements.yml` port_contract:
  - `PMOD_SPI` — spi slave
  - `SPI0` — spi slave
  - `SRC_SPI` — spi master
  - 24 scalar port(s)
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — no `ip.yml`: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| EMIO-LOOP-REQ-5 | behavioral | With EMIO_MUX_SEL bit[1]='1' (UART source = EMIO bus), a byte driven on the PS UART0_TX leg is reproduced bit-for-bit on the muxed datalogger source SRC_UART_TX. The mux passes UART0_TX through unmodified when the select bit is set; with bit[1]='0' SRC_UART_TX must instead follow the external PMOD_UART_TX. This proves the mux half of the UART capture path (the source the datalogger would see), independent of the framer. |
| EMIO-LOOP-REQ-6 | behavioral | Preload the i2c_injector TX FIFO with the four bytes DE AD BE EF via DATAIN/DATAIN_VLD, pin the slave address in CONTROL[7:1], and assert EMIO_MUX_SEL bit[0]. An I2C master read transaction routed through the real ds_emio_mux open-drain resolution must return exactly DE AD BE EF — NOT 0x00000000. This directly mirrors the HW failure "master ACKs + completes but reads zeros". The expected bytes are hard-coded (ROUTERTL-002), never derived from the FIFO at runtime. |
| EMIO-LOOP-REQ-7 | behavioral | Preload the spi_injector TX FIFO with a known byte sequence, assert EMIO_MUX_SEL bit[2], and drive a mode-0 SPI transfer through the real ds_emio_mux push-pull MISO resolution. The master must read back the preloaded bytes on MISO in FIFO order. This exercises the fabric path whose HW symptom is the PS SPI controller timing out (ETIMEDOUT) — a clean read here localises that timeout to the PS↔fabric boundary. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  emio["emio"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `a619c8fe` on 2026-12-04.

The `emio` directory holds two independent entities used on the input side of the dataloggers.

`ds_emio_mux` is a combinational block. It resolves the I2C, SPI and UART lines that the processing system (PS) drives through EMIO, together with the drives of the PL responders (`i2c_injector`, `spi_injector`), into one bus level per line. It then selects, per protocol, whether the datalogger sources come from the external PMOD pins or from the resolved EMIO bus. This closes an on-chip loop: the PS acts as bus master, the PL responders answer, and the dataloggers capture the traffic without external wiring.

`glitch_filter` conditions one asynchronous input line: a 2-FF synchroniser followed by a debounce that accepts a new level only after it has been stable for a window derived from the generics (`glitch_filter.vhd:74`, `:94-101`).

`requirements.yml` covers `ds_emio_mux` only (`hdl_file: ds_emio_mux.vhd`); `glitch_filter` is outside that contract.

## Theory of Operation

### ds_emio_mux

The entity has no clock, no reset and no generics. Every output is a combinational function of the inputs (`ds_emio_mux.vhd:123-162`).

#### Ports

| Port | Dir | Function |
|---|---|---|
| `EMIO_MUX_SEL(2 downto 0)` | in | Source select, one bit per protocol. |
| `PMOD_I2C_SCL`, `PMOD_I2C_SDA` | in | External I2C lines (comments: `ja[0]`, `ja[1]`). |
| `PMOD_UART_TX` | in | External UART line (comment: `jb[0]`). |
| `PMOD_SPI_SS`, `PMOD_SPI_MOSI`, `PMOD_SPI_MISO`, `PMOD_SPI_SCLK` | in | External SPI lines (comments: `ja[4]` to `ja[7]`). |
| `UART0_TX` | in | PS UART0 transmit. |
| `I2C0_SCL_O`, `I2C0_SCL_T`, `I2C0_SDA_O`, `I2C0_SDA_T` | in | PS I2C0 open-drain legs (`_T` = 0 means driving). |
| `SPI0_SCLK_O`, `SPI0_MOSI_O`, `SPI0_SS_O` | in | PS SPI0 master outputs. |
| `SPI0_CS_GPIO` | in | Chip select driven by an EMIO GPIO. |
| `I2C_INJ_SDA_O`, `I2C_INJ_SDA_T` | in | SDA drive of `i2c_injector`. |
| `SPI_INJ_MISO_O`, `SPI_INJ_MISO_T` | in | MISO drive of `spi_injector`. |
| `I2C0_BUS_SCL`, `I2C0_BUS_SDA` | out | Resolved I2C bus levels. |
| `SPI0_BUS_SCLK`, `SPI0_BUS_MOSI`, `SPI0_BUS_MISO`, `SPI0_BUS_SS` | out | Resolved SPI bus levels. |
| `UART0_RX` | out | PS UART0 receive. |
| `SRC_I2C_SCL`, `SRC_I2C_SDA`, `SRC_UART_TX`, `SRC_SPI_SS`, `SRC_SPI_MOSI`, `SRC_SPI_MISO`, `SRC_SPI_SCLK` | out | Selected datalogger sources. |

The `*_BUS_*` outputs are intended to feed both the PS master input legs and the responder bus inputs (header comment, `ds_emio_mux.vhd:31-32`).

#### Bus resolution

| Output | Equation |
|---|---|
| `I2C0_BUS_SCL` | `'0'` when `I2C0_SCL_T` = 0 and `I2C0_SCL_O` = 0, else `'1'`. |
| `I2C0_BUS_SDA` | `'0'` when (`I2C0_SDA_T` = 0 and `I2C0_SDA_O` = 0) or (`I2C_INJ_SDA_T` = 0 and `I2C_INJ_SDA_O` = 0), else `'1'`. |
| `SPI0_BUS_SCLK` | `SPI0_SCLK_O` |
| `SPI0_BUS_MOSI` | `SPI0_MOSI_O` |
| `SPI0_BUS_SS` | `SPI0_SS_O` |
| `SPI0_BUS_MISO` | `SPI_INJ_MISO_O` when `SPI_INJ_MISO_T` = 0, else `'0'`. |
| `UART0_RX` | Constant `'1'` (idle). There is no PL UART responder. |

I2C is modelled as a wired-AND with pull-up: a line is low only when a driver is enabled and drives low (`ds_emio_mux.vhd:123-127`). SCL has a single driver (the PS); there is no slave clock stretching (`ds_emio_mux.vhd:123-124`). The SPI lines are push-pull.

#### Source select

| `EMIO_MUX_SEL` bit | Protocol | Bit = 0 | Bit = 1 |
|---|---|---|---|
| 0 | I2C | `SRC_I2C_SCL` = `PMOD_I2C_SCL`, `SRC_I2C_SDA` = `PMOD_I2C_SDA` | resolved `I2C0_BUS_SCL`, `I2C0_BUS_SDA` |
| 1 | UART | `SRC_UART_TX` = `PMOD_UART_TX` | `UART0_TX` |
| 2 | SPI | `SRC_SPI_*` = `PMOD_SPI_*` | `SRC_SPI_SS` = `SPI0_CS_GPIO`; `SRC_SPI_MOSI`, `SRC_SPI_MISO`, `SRC_SPI_SCLK` = resolved SPI bus |

With bit 2 set, the SPI chip-select source is `SPI0_CS_GPIO`, not `SPI0_SS_O`. `SPI0_BUS_SS` still carries `SPI0_SS_O` (`ds_emio_mux.vhd:132,159`).

#### Combinational paths

`I2C0_BUS_SDA` depends on `I2C_INJ_SDA_O` / `I2C_INJ_SDA_T`, and the same resolved SDA feeds the injector input. The header states that the injector outputs are registered, so the loop is broken by a register outside this entity (`ds_emio_mux.vhd:39-42`). MISO has no such loop: the SPI injector has no MISO input (it receives SCLK, MOSI and the GPIO chip select and drives `MISO_O` and `MISO_T`), and the resolved MISO goes only to the master inputs (`deepskopion_core.vhd:1046-1048`), the capture source select (`ds_emio_mux.vhd:161`) and a debug probe word (`deepskopion_core.vhd:2090-2092`). The injector port map is at `deepskopion_core.vhd:1809-1825`.

### glitch_filter

#### Ports

| Port | Dir | Function |
|---|---|---|
| `CLK` | in | Sampling clock. |
| `RST` | in | Synchronous reset, active high. |
| `D_ASYNC` | in | Raw asynchronous input. |
| `Q` | out | Synchronised and filtered output (`filt_r`). |

#### Debounce window

The window `C_STABLE` is fixed at elaboration (`glitch_filter.vhd`, functions `f_min_half` and `f_window`):

- `min_half` = `G_CLK_HZ / (2 * G_MAX_FREQ_HZ)` (integer division), floored at 1.
- `C_STABLE` = min(`G_MAX_GLITCH_CLKS`, `min_half` - 1), floored at 2.

| `G_CLK_HZ` | `G_MAX_FREQ_HZ` | `G_MAX_GLITCH_CLKS` | `min_half` | `C_STABLE` |
|---|---|---|---|---|
| 100_000_000 | 1_000_000 (default) | 4 (default) | 50 | 4 |
| 100_000_000 | 12_500_000 | 4 | 4 | 3 |
| 100_000_000 | 25_000_000 | 4 | 2 | 2 |

#### Operation

| Register | Initial value | Function |
|---|---|---|
| `meta_r` | `'1'` | First synchroniser stage. `async_reg` = `"TRUE"`. |
| `sync_r` | `'1'` | Second synchroniser stage. `async_reg` = `"TRUE"`. |
| `filt_r` | `'1'` | Accepted level, drives `Q`. |
| `cnt_r` | 0 | Consecutive cycles in which `sync_r` /= `filt_r`. Range 0 to `C_STABLE` - 1. |

On each clock edge:

1. If `sync_r` = `filt_r`, `cnt_r` returns to 0.
2. Else, if `cnt_r` = `C_STABLE` - 1, `filt_r` takes `sync_r` and `cnt_r` returns to 0.
3. Else `cnt_r` increments.

A new level passes when `sync_r` holds it for `C_STABLE` consecutive clock edges. A shorter excursion is discarded. Counting the edge that loads `meta_r` as edge 1, `Q` changes on edge 2 + `C_STABLE` (edge 6 with the default generics).

#### Reset

`RST` = 1 does not stop the synchroniser: `meta_r` and `sync_r` keep sampling, `filt_r` takes `sync_r` and `cnt_r` is held at 0 (`glitch_filter.vhd:108-123`). During reset `Q` follows `D_ASYNC` three clock edges late (`meta_r`, `sync_r`, `filt_r`). `Q` matches the line level at reset release when `RST` covers at least three rising edges with `D_ASYNC` stable (`glitch_filter.vhd:119-121`); a shorter reset can release `Q` at an earlier value, initially '1' (`glitch_filter.vhd:77-80`). The entity sets no minimum reset length.

## Architecture

| File | Entity | Role |
|---|---|---|
| `ds_emio_mux.vhd` | `ds_emio_mux` | Bus resolution and per-protocol 2:1 source select. Instantiates no sub-entity. |
| `glitch_filter.vhd` | `glitch_filter` | 2-FF synchroniser plus debounce for one line. Instantiates no sub-entity. |

The directory has no `ip.yml`. `requirements.yml` names `ds_emio_mux.vhd` as the contract file.

### Instantiation sites

| Entity | Instantiated in |
|---|---|
| `ds_emio_mux` | `deepskopion_core.vhd`, instance `i_emio_mux` (`deepskopion_core.vhd:1093`). |
| `glitch_filter` | `datalogger_gather.vhd`, instance `i_cond`, one per conditioned datalogger input. |

### Generics

`ds_emio_mux` has none.

| `glitch_filter` generic | Default | Use |
|---|---|---|
| `G_CLK_HZ` | 100_000_000 | Frequency of `CLK`. |
| `G_MAX_FREQ_HZ` | 1_000_000 | Highest fundamental frequency of the captured line. Sets the upper bound of the window. |
| `G_MAX_GLITCH_CLKS` | 4 | Target window length in clocks. |

## Items to confirm

- `glitch_filter` comment on `G_MAX_GLITCH_CLKS` reads "reject glitches up to this many clks". By the code, a level that holds on `sync_r` for `C_STABLE` cycles is accepted, so the longest rejected excursion is `C_STABLE` - 1 cycles as seen on `sync_r` (3 with the defaults).
- The equivalence of the `ds_emio_mux` SPI and I2C bus model with the PS controller pin behaviour on the board (for example, `SPI0_BUS_MISO` parking at `'0'` when the injector releases MISO) is not shown by this source.
