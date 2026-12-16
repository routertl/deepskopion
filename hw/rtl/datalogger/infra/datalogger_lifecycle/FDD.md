<!-- rr:fdd v1 ip=datalogger_lifecycle -->
<!-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# datalogger_lifecycle — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:7722a24580cafd77 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `datalogger_lifecycle` v0.1

## Canonical References

- **Requirements** — `requirements.yml`: SL-REQ-1 (behavioral), SL-REQ-2 (behavioral), SL-REQ-3 (behavioral), SL-REQ-4 (behavioral)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 4 scalar port(s)
  - parameters: `G_DEV_ID`=0, `G_DEV_ID_WIDTH`=5, `G_TYPE`=100, `G_TS_WIDTH`=16, `G_CODE_ENABLED`=0x03, `G_CODE_DISABLED`=0x00
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| SL-REQ-1 | behavioral | On the RISING edge of CONFIG_EN the block emits exactly one frame with `MSG_VLD` high for one cycle and `MSG_OUT` = DEV_ID & G_TYPE & TIMESTAMP & G_CODE_ENABLED. On the FALLING edge it emits exactly one frame with G_CODE_DISABLED. The pair is symmetric: every DISABLED has a preceding ENABLED for the same device. Verified by test_datalogger_lifecycle.lifecycle_enable_disable. |
| SL-REQ-2 | behavioral | While CONFIG_EN is steady (either level) MSG_VLD stays low — no spurious lifecycle frames between edges. |
| SL-REQ-3 | behavioral | The emitter lives in the global-RST domain: RST='1' clears the edge memory, so the first ENABLE after a global reset still produces an ENABLED frame. It is independent of any per-datalogger CAPTURE_RST, so a decode reset never suppresses a DISABLED frame. |
| SL-REQ-4 | behavioral | The assembled frame width (G_DEV_ID_WIDTH + \|G_TYPE\| + G_TS_WIDTH + \|G_CODE\|) MUST equal C_DATALOGGER_MSG_WIDTH; a mis-sized generic fails elaboration (assert in the architecture). |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  datalogger_lifecycle["datalogger_lifecycle"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `a619c8fe` on 2026-12-04.

`datalogger_lifecycle` emits one status frame on each edge of a datalogger's enable bit.
A rising edge of `CONFIG_EN` produces one frame with code `G_CODE_ENABLED`. A falling edge produces one frame with code `G_CODE_DISABLED`.
While `CONFIG_EN` is steady, no frame is produced.
The block is reset by the global `RST` only (`datalogger_lifecycle.vhd:87-90`). It has no input for the per-datalogger `CAPTURE_RST` (`:50-57`), so a capture reset does not suppress the disable frame.
The frame layout (device id, type, timestamp, code) is set by generics so that each datalogger keeps its own message format.

## Theory of Operation

### Ports

| Port | Dir | Width (default) | Description |
|---|---|---|---|
| `CLK` | in | 1 | Clock. All registers update on the rising edge. |
| `RST` | in | 1 | Global synchronous reset, active high. |
| `CONFIG_EN` | in | 1 | Latched enable bit of the datalogger (port comment, `datalogger_lifecycle.vhd:53`). |
| `TIMESTAMP` | in | `G_TS_WIDTH` (16) | Timestamp slice placed in the frame. |
| `MSG_OUT` | out | `C_DATALOGGER_MSG_WIDTH` (32) | Last emitted frame. Registered (`msg_r`). |
| `MSG_VLD` | out | 1 | One-cycle pulse marking a new frame on `MSG_OUT`. Registered (`vld_r`). |

`C_DATALOGGER_MSG_WIDTH` is 32 (`datalogger_pkg.vhd:42`). There is no ready input; the frame is not held for a handshake.

### Frame layout (default generics)

`MSG_OUT = C_DEV & G_TYPE & TIMESTAMP & code` (`datalogger_lifecycle.vhd:81`, `:84`).

| Bits | Field | Source | Default |
|---|---|---|---|
| [31:27] | device id | `C_DEV = to_unsigned(G_DEV_ID, G_DEV_ID_WIDTH)` | `G_DEV_ID` = 0 |
| [26:24] | type | `G_TYPE` | `100` |
| [23:8] | timestamp | `TIMESTAMP` sampled at the detecting edge | - |
| [7:0] | code | `G_CODE_ENABLED` or `G_CODE_DISABLED` | `0x03` / `0x00` |

### Operation

One clocked process, `pr_lifecycle` (`datalogger_lifecycle.vhd:75-92`). `en_r` holds `CONFIG_EN` from the previous rising edge.

| `CONFIG_EN` | `en_r` | `msg_r` (next) | `vld_r` (next) |
|---|---|---|---|
| '1' | '0' | `C_DEV & G_TYPE & TIMESTAMP & G_CODE_ENABLED` | '1' |
| '0' | '1' | `C_DEV & G_TYPE & TIMESTAMP & G_CODE_DISABLED` | '1' |
| equal to `en_r` | - | held | '0' |

Timing:

- `CONFIG_EN` changes and is sampled at rising edge k with `en_r` still at the old level.
- After edge k, `MSG_VLD` is '1' for one cycle and `MSG_OUT` carries the frame with the `TIMESTAMP` value sampled at edge k.
- After edge k+1, `MSG_VLD` returns to '0' when `CONFIG_EN` is unchanged at edge k+1. `MSG_OUT` keeps the last frame; `msg_r` is not cleared.
- A `CONFIG_EN` that changes at consecutive edges produces a frame at each of them: `MSG_VLD` stays '1' across those cycles and `MSG_OUT` carries a different frame in each, alternating enable and disable codes. Each frame is valid for one cycle.

### Reset behaviour

- `RST` is synchronous and active high. It forces `en_r` and `vld_r` to '0' (`datalogger_lifecycle.vhd:87-90`), with priority over a frame in the same cycle.
- `msg_r` is not reset. Its power-up value is all zero. While `RST` = '1', `en_r` is forced to '0', so a `CONFIG_EN` of '1' loads an enable frame into `msg_r` at each edge (`:78-81`, `:87-90`): `MSG_OUT` can change during reset while `MSG_VLD` is '0'.
- `MSG_VLD` is '0' after every rising edge with `RST = '1'` (`:87-90`, `:95`).
- Because `en_r` is '0' after reset, a `CONFIG_EN` that is '1' at the first edge after `RST` de-asserts produces an enable frame.
- A falling edge of `CONFIG_EN` that occurs while `RST = '1'` produces no disable frame.

### Elaboration check

A concurrent assertion (`datalogger_lifecycle.vhd:70-73`, severity failure) requires:

`G_DEV_ID_WIDTH + G_TYPE'length + G_TS_WIDTH + G_CODE_ENABLED'length = C_DATALOGGER_MSG_WIDTH`

With the defaults: 5 + 3 + 16 + 8 = 32.

## Architecture

| File | Entity / architecture | Role |
|---|---|---|
| `datalogger_lifecycle.vhd` | `datalogger_lifecycle` / `rtl` | Enable edge detect and frame assembly. |

- Library `tich`. Language VHDL-2008.
- No sub-entities are instantiated.
- Uses `tich.datalogger_pkg` for `C_DATALOGGER_MSG_WIDTH`.
- Internal items: constant `C_DEV`, registers `en_r`, `msg_r`, `vld_r`, process `pr_lifecycle`, and the width assertion.
- `jtag_datalogger` does not instantiate this block. It produces the same enable and disable events inline (see the `jtag_datalogger` document).

### Generics

| Generic | Type | Default | Use |
|---|---|---|---|
| `G_DEV_ID` | natural | 0 | Device id placed in the frame. |
| `G_DEV_ID_WIDTH` | integer | 5 | Width of the device-id field. |
| `G_TYPE` | std_logic_vector | `"100"` | Event-type field. |
| `G_TS_WIDTH` | integer | 16 | Width of `TIMESTAMP` and of the timestamp field. |
| `G_CODE_ENABLED` | std_logic_vector | `x"03"` | Code of the enable frame. |
| `G_CODE_DISABLED` | std_logic_vector | `x"00"` | Code of the disable frame. |

## Items to confirm

- The assertion uses `G_CODE_ENABLED'length` only (`datalogger_lifecycle.vhd:70-73`). A `G_CODE_DISABLED` of a different length is not caught by it; the expected result is a width mismatch at the assignment on line 84. Not checked.
- No check that `G_DEV_ID` fits in `G_DEV_ID_WIDTH` bits.
- `MSG_VLD` is a single-cycle pulse with no ready input. The downstream logic has to accept the frame in that cycle. The downstream behaviour was not checked.
- The source of `CONFIG_EN` in each instantiating datalogger (expected: bit 0 of `config_control` `CONFIG_OUT`) was not checked.
