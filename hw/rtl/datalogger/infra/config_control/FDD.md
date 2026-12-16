<!-- rr:fdd v1 ip=config_control -->
<!-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# config_control — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:6939da25b5ab9986 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `config_control` v0.1

## Canonical References

- **Requirements** — `requirements.yml`: CC-REQ-50 (behavioral), CC-REQ-51 (behavioral)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 3 scalar port(s)
  - parameters: `G_DEV_ID_WIDTH`=5, `G_DEV_ID`=24, `G_CONFIG_WIDTH`=16, `G_SIM_EN`=0, `G_ILA_EN`=1
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| CC-REQ-50 | behavioral | On RST='1' (active high), `CONFIG_OUT` is cleared. After RST de-assert with `CONFIG` driven to zero (no matching device-id write), `CONFIG_OUT` remains all-zero. |
| CC-REQ-51 | behavioral | Per-datalogger reset. `CAPTURE_RST` is asserted (='1') whenever global `RST`='1' OR the latched ENABLE bit (CONFIG_OUT[0]) is '0'. It de-asserts only when this device is enabled (a matching-ID write with bit0='1' has been latched). Contract intent: a datalogger that consumes `CAPTURE_RST` as its sole synchronous reset is fully flushed (calibration FSM, accumulators, edge FIFO/BRAM) while disabled, so toggling ENABLE 0->1 from SW yields a deterministic, stale-free re-initialisation. This is the sanctioned reconfiguration path: to change a datalogger's format/mode, write ENABLE=0 (reset) then ENABLE=1 with the new config. Verified end-to-end at the UART datalogger by test_uart_reset_reachable.reset_reachable_from_sw. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  config_control["config_control"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `a619c8fe` on 2026-12-04.

`config_control` is a per-device filter and latch for the shared `CONFIG` bus.
Each datalogger instantiates one copy with its own `G_DEV_ID`.
A `CONFIG` word whose device-id field equals `G_DEV_ID` is latched, and its payload bits drive `CONFIG_OUT`.
`CONFIG_OUT` holds that value until the next matching word. Words for other device ids leave it unchanged.
Bit 0 of the latched payload is the enable bit. `CAPTURE_RST` is a per-device reset derived from that bit and from `RST`.

## Theory of Operation

### Ports

| Port | Dir | Width (default) | Description |
|---|---|---|---|
| `CLK` | in | 1 | Clock. All registers update on the rising edge. |
| `RST` | in | 1 | Synchronous reset, active high. |
| `CONFIG` | in | `G_CONFIG_WIDTH` (16) | Shared configuration bus. |
| `CONFIG_OUT` | out | `G_CONFIG_WIDTH-G_DEV_ID_WIDTH` (11) | Payload of the last latched matching word. Driven by register `devConfiguration_r` (`config_control.vhd:122`). |
| `CAPTURE_RST` | out | 1 | `RST or (not devConfiguration_r(0))` (`config_control.vhd:126`). Combinational from the `RST` input and one register bit. |

### CONFIG word layout (default generics)

| Bits | Field | Use |
|---|---|---|
| [15:11] | device id | Compared with `to_unsigned(G_DEV_ID, G_DEV_ID_WIDTH)` (`config_control.vhd:105`). Extracted by function `f_dev_id` (`config_control.vhd:83`). |
| [10:0] | payload | Copied to `CONFIG_OUT[10:0]` on a latch (`config_control.vhd:114`). |
| [10] | bank select | Used only when `G_BANK_EN=1` (`config_control.vhd:106`; `G_BANK_BIT` default 10). It stays part of the payload. |
| [0] | enable | Read back as `CONFIG_OUT(0)`. Drives `CAPTURE_RST`. |

In general form the device-id field is `CONFIG[G_CONFIG_WIDTH-1 : G_CONFIG_WIDTH-G_DEV_ID_WIDTH]`.
The meaning of payload bits 1 to 10 belongs to the owning datalogger.
With the default `G_DEV_ID` = 24, the device-id field is `11000` and an enable word is `0xC001`.

### Registers

All state is in the clocked process `pr_reg_config` (`config_control.vhd:98-120`).

| Register | Width | Next value at each rising edge of `CLK` |
|---|---|---|
| `config_r` | `G_CONFIG_WIDTH` | `CONFIG`. |
| `deviceIdMatch_r` | 1 | '1' when the device-id field of `CONFIG` equals `G_DEV_ID` and (`G_BANK_EN = 0` or `CONFIG(G_BANK_BIT) = G_BANK_VAL`). Otherwise '0'. |
| `newConfEvent_r` | 1 | '1' when `CONFIG /= config_r`. Otherwise '0'. |
| `devConfiguration_r` | `G_CONFIG_WIDTH-G_DEV_ID_WIDTH` | Payload of `config_r` when `deviceIdMatch_r = '1'` and `newConfEvent_r = '1'`. All zero when `RST = '1'`. Otherwise held. |

`deviceIdMatch_r` and `newConfEvent_r` are both computed from the same `CONFIG` sample, so they assert in the same cycle for the same word.

### Latch timing

For a `CONFIG` change that is stable at rising edge k:

| Edge | Effect |
|---|---|
| k | `config_r` takes the new word. `deviceIdMatch_r` and `newConfEvent_r` are set for that word. |
| k+1 | `devConfiguration_r` loads the payload of `config_r`. `CONFIG_OUT` shows the new value after this edge. |

- A `CONFIG` value present for one clock cycle is enough to latch, because edge k+1 reads `config_r`, not `CONFIG`.
- A latch needs a change of the bus value. A matching word equal to the value already on the bus does not latch again.
- A non-matching word sets `newConfEvent_r` but not `deviceIdMatch_r`. `devConfiguration_r` holds.

### Reset behaviour

- `RST` is synchronous and active high. It clears `devConfiguration_r` only (`config_control.vhd:116-118`), with priority over a latch in the same cycle.
- `config_r`, `deviceIdMatch_r` and `newConfEvent_r` are not reset. Their power-up value is zero, and they keep tracking `CONFIG` while `RST` is high.
- A matching word whose latch edge (k+1) falls while `RST = '1'` is discarded. The same word is not latched after `RST` de-asserts unless the bus value changes and the matching word is written again.
- `CAPTURE_RST` is '1' while `RST = '1'` and while `CONFIG_OUT(0) = '0'`. After reset it stays '1' until a matching word with bit 0 = '1' is latched.

### Per-device reset

`CAPTURE_RST` is the synchronous reset of the owning datalogger's capture logic.
Writing the device's word with enable = 0 asserts it; writing enable = 1 releases it after the latch edge.
The reconfiguration sequence in `requirements.yml` (CC-REQ-51) is: write enable = 0, then write enable = 1 with the new configuration.

### Banking

With `G_BANK_EN = 1` an instance latches a matching word only when `CONFIG(G_BANK_BIT) = G_BANK_VAL` (`config_control.vhd:106`).
Two instances with the same `G_DEV_ID` and opposite `G_BANK_VAL` each latch an independent configuration word, selected by the bank bit.
With `G_BANK_EN = 0` (default) the bank bit is ignored.

## Architecture

| File | Entity / architecture | Role |
|---|---|---|
| `config_control.vhd` | `config_control` / `rtl` | Device-id match, change detect, payload latch, `CAPTURE_RST` decode. |

- Library `tich`. Language VHDL-2008.
- No sub-entities are instantiated.
- `tich.datalogger_pkg` is imported (declared in `ip.yml` as a dependency). No item of that package is referenced in the architecture. `ieee.math_real` and `ieee.std_logic_misc` are also imported and not referenced.
- One clocked process (`pr_reg_config`) and two concurrent assignments (`CONFIG_OUT`, `CAPTURE_RST`).

### Generics

| Generic | Type | Default | Use |
|---|---|---|---|
| `G_DEV_ID_WIDTH` | integer | 5 | Width of the device-id field at the top of `CONFIG`. |
| `G_DEV_ID` | natural | 24 | Device id of this instance. No range constraint; converted with `to_unsigned(G_DEV_ID, G_DEV_ID_WIDTH)`. |
| `G_CONFIG_WIDTH` | integer | 16 | Width of `CONFIG`. |
| `G_SIM_EN` | integer | 0 | Declared, not referenced in the architecture. |
| `G_ILA_EN` | integer | 1 | Declared, not referenced in the architecture. |
| `G_BANK_EN` | integer | 0 | 1 = filter on the bank bit as well as the device id. |
| `G_BANK_BIT` | integer | 10 | Index of the bank bit in `CONFIG`. |
| `G_BANK_VAL` | std_logic | '0' | Bank bit value this instance accepts. |

## Items to confirm

- No assertion checks that `G_DEV_ID` fits in `G_DEV_ID_WIDTH` bits, or that `G_BANK_BIT` lies in the payload range. Behaviour for out-of-range values was not checked.
- `requirements.yml` lists five parameters. `G_BANK_EN`, `G_BANK_BIT` and `G_BANK_VAL` are not in its parameter list.
- The functional contract (CC-REQ-50, CC-REQ-51) covers reset and `CAPTURE_RST`. The match, latch, no-op and banking behaviour above is read from the VHDL and has no requirement entry.
- The "no re-latch of an unchanged bus value" behaviour (`config_control.vhd:110-113`) means software has to change the bus value between two identical writes for the same device (for example after a reset). Whether the register bank that drives `CONFIG` guarantees this was not checked.
