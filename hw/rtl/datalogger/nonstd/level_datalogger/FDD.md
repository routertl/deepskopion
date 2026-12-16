<!-- rr:fdd v1 ip=level_datalogger -->
<!-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# level_datalogger — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:f557f598a36aab35 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `level_datalogger` v0.2

## Canonical References

- **Requirements** — `requirements.yml`: LEVEL-REQ-10 (behavioral), LEVEL-REQ-11 (negative), LEVEL-REQ-50 (behavioral), LEVEL-REQ-51 (behavioral), LEVEL-REQ-52 (behavioral)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 7 scalar port(s)
  - parameters: `G_LEVEL_ID_WIDTH`=5, `G_LEVEL_DEV_ID`=24, `G_TIMESTAMP_WIDTH`=16, `G_CONFIG_WIDTH`=16, `G_ERROR_WIDTH`=2, `G_SIM_EN`=0, `G_ILA_EN`=1
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| LEVEL-REQ-10 | behavioral | Capture-time stamping. A level-change payload on `LEVEL_MSG_OUT` carries the `TIMESTAMP` and `LEVEL_PINS` sampled at the CHANGE instant, not at delivery. Under `LEVEL_MSG_RDY` backpressure (the arbiter stalls acceptance) the frame must still report the change-time values, frozen in a capture latch — never the later values read at the moment the frame is finally accepted. Verified by test_level_datalogger.test_timestamp_is_change_time_not_delivery. |
| LEVEL-REQ-11 | negative | No change is lost silently. A change is any enabled clock edge whose `LEVEL_PINS` differs from the value sampled on the previous enabled edge (0 after reset or disable, so the first enabled edge reports a non-zero level). Every change is queued with its own `TIMESTAMP` and `LEVEL_PINS`; up to two changes wait for `LEVEL_MSG_RDY`, and frames leave in change order. A change seen on the edge that hands a pending change to `LEVEL_MSG_OUT` takes the freed slot. When both slots are full, the new change replaces the newer pending one (or, if its pins equal the older pending one, empties the newer slot), and `LEVEL_ERRORS(0)` is set until reset or disable. Within one enabled interval, no level frame repeats the pins of the level frame before it (a re-enable re-emits a non-zero current level, LEVEL-REQ-52). |
| LEVEL-REQ-50 | behavioral | On RST='1' (active high), `LEVEL_MSG_VLD` is held low and `LEVEL_ERRORS` reads zero; it stays zero after reset until a change is coalesced (LEVEL-REQ-11). After RST de-assert with `LEVEL_PINS` held steady, the datalogger remains quiescent on `LEVEL_MSG_VLD` during the post-reset idle window. |
| LEVEL-REQ-51 | behavioral | Uniform datalogger lifecycle. The level datalogger emits a symmetric pair of status frames via the shared datalogger_lifecycle component (always-on / global-RST domain): exactly one ENABLED frame (event type "100", code 0x03) on the per-device ENABLE rising edge and exactly one DISABLED frame (code 0x00) on the falling edge, carried on `LEVEL_MSG_OUT` (the lifecycle valid is high for one cycle; `LEVEL_MSG_VLD`, its OR with the level-frame valid, can stay high into a level frame presented in the next cycle) with the level frame layout (dev_id \| type \| timestamp \| code). It is silent between edges while enabled + pins steady. Verified by test_level_datalogger.test_lifecycle_enable_disable. See the shared lifecycle contract (datalogger_lifecycle SL-REQ-1..4) and H.96. |
| LEVEL-REQ-52 | behavioral | Per-datalogger reset reaches the decode core. The level datalogger takes its synchronous decode reset from config_control.CAPTURE_RST (= global RST OR latched ENABLE=0; CC-REQ-51), so writing ENABLE=0 for this device flushes ALL decode state — the last captured level (levelPins_r), the pending-change flag and the output-valid. A re-enable with UNCHANGED non-zero pins therefore re-emits the current level on `LEVEL_MSG_OUT` (because levelPins_r was cleared to zero); with zero pins it emits only the ENABLED frame (zero is the cleared value, so no change is seen, LEVEL-REQ-11); without the flush a non-zero level would emit nothing. The lifecycle emitter and config_control stay on global RST (H.96). Verified by test_level_datalogger.test_capture_rst_reconfig. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  level_datalogger["level_datalogger"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `a619c8fe` on 2026-12-04. The change queue, the frame registers, `LEVEL_ERRORS` and all `level_datalogger.vhd` line numbers were updated with the change queue on 2026-12-04.

`level_datalogger` observes a vector of `C_LEVEL_INJ_PINS` (8) input lines and emits one 32-bit frame on `LEVEL_MSG_OUT` when the sampled level of the vector changes. Each change is queued with its own timestamp and pins; up to two changes wait for `LEVEL_MSG_RDY` (see Change queue and delivery).

The frame carries the device id, a type field, the low 16 bits of `TIMESTAMP` and the pin snapshot, both taken at the clock edge that sees the change.

The block also emits an ENABLED frame and a DISABLED frame on the rising and falling edge of its configuration enable bit, through the shared `datalogger_lifecycle` entity.

Output handshake is valid/ready (`LEVEL_MSG_VLD` / `LEVEL_MSG_RDY`). `LEVEL_ERRORS(0)` reports that a change was coalesced under backpressure (`level_datalogger.vhd:240`).

## Theory of Operation

### Ports

| Port | Dir | Width | Function |
|---|---|---|---|
| `CLK` | in | 1 | Single clock. All registers are on its rising edge. |
| `RST` | in | 1 | Synchronous reset, active high. |
| `LEVEL_PINS` | in | `C_LEVEL_INJ_PINS` (8) | Observed lines. Sampled directly; the entity has no synchroniser. |
| `CONFIG` | in | `G_CONFIG_WIDTH` (16) | Configuration word, decoded by `config_control`. |
| `TIMESTAMP` | in | `G_TIMESTAMP_WIDTH` (16 to 32) | Time base. Bits 15..0 are used (`C_TIMESTAMP_SLICE_HIGH` = 16). |
| `LEVEL_MSG_OUT` | out | `C_DATALOGGER_MSG_WIDTH` (32) | Frame. All zero when `LEVEL_MSG_VLD` is low. |
| `LEVEL_MSG_VLD` | out | 1 | Frame valid: `lifecycleVld or msgVld_r` (`level_datalogger.vhd:236`). |
| `LEVEL_MSG_RDY` | in | 1 | Downstream ready. |
| `LEVEL_ERRORS` | out | `G_ERROR_WIDTH` (2) | Bit 0: a change was coalesced since reset or disable. Other bits zero. |

### Configuration word

`config_control` splits `CONFIG` into a device id and a payload (`config_control.vhd`).

| Bits (`G_CONFIG_WIDTH` = 16, `G_LEVEL_ID_WIDTH` = 5) | Field | Use in this block |
|---|---|---|
| 15..11 | device id | The word is taken only when this equals `G_LEVEL_DEV_ID` (default 24) (`config_control.vhd:105`, `:113`). |
| 10..1 | payload | Latched by `config_control`, not read by `level_datalogger`. |
| 0 | enable | `configEnable` (`level_datalogger.vhd:129`). 1 = capture enabled. |

A word is latched when its device id matches and it differs from the `CONFIG` value of the previous clock. The latched payload is visible two clock edges after the word is presented (`config_r`, then `devConfiguration_r`). The latched payload resets to zero on `RST`, so the block starts disabled.

`config_control` also drives `CAPTURE_RST` = `RST or not devConfiguration_r(0)` (`config_control.vhd:126`). In this block it is the signal `dataloggerRst`, the synchronous reset of the capture registers.

### Frame layout

Both frame types are 32 bits. The level frame is assembled at `level_datalogger.vhd:225-227`; the lifecycle frame in `datalogger_lifecycle.vhd:81,84`.

| Bits | Level frame | Lifecycle frame |
|---|---|---|
| 31..27 | `G_LEVEL_DEV_ID` | `G_LEVEL_DEV_ID` |
| 26..24 | `"000"` (`C_MSG_INJ_CODE`) | `"100"` (`C_LEVEL_EVENT_TYPE`) |
| 23..8 | `tsFrame_r` (`TIMESTAMP(15..0)` at the change) | `TIMESTAMP(15..0)` at the enable edge |
| 7..0 | `pinsFrame_r` (`LEVEL_PINS` at the change) | event code: `x"03"` ENABLED, `x"00"` DISABLED |

An elaboration assertion checks that 32 - `G_LEVEL_ID_WIDTH` - 16 - 3 is at least `C_LEVEL_INJ_PINS` (`level_datalogger.vhd:103`). `datalogger_lifecycle` asserts that its four fields sum to exactly 32 bits (`datalogger_lifecycle.vhd:70`).

### Capture registers

| Register | Function |
|---|---|
| `levelPins_r` | Last sample of `LEVEL_PINS`, taken on every clock edge with `configEnable` = 1 (`level_datalogger.vhd:196`); 0 after `dataloggerRst`. |
| `pinChange_r`, `tsCaptured_r`, `pinsCaptured_r` | Queue slot 0: the oldest waiting change (valid flag, `TIMESTAMP(15..0)`, `LEVEL_PINS`). |
| `nextChange_r`, `tsNext_r`, `pinsNext_r` | Queue slot 1: the next waiting change (`level_datalogger.vhd:87-89`). |
| `tsFrame_r`, `pinsFrame_r` | The level frame on `LEVEL_MSG_OUT`, loaded from slot 0 when `msgVld_r` is raised (`level_datalogger.vhd:90-91`, `:166-169`). |
| `msgVld_r` | Level frame valid. Loaded from the slot-0 valid flag on a clock edge with `LEVEL_MSG_RDY` = 1; holds otherwise (`:164-165`). |
| `coalesced_r` | `LEVEL_ERRORS(0)`. Set when a change is coalesced (`:187`); cleared only by `dataloggerRst`. |

The process `pr_capture` (`level_datalogger.vhd:153-220`) loads these registers from the inputs only while `configEnable` = 1 (`level_datalogger.vhd:159`). `dataloggerRst` = 1 clears all of them (`:206-218`), and this assignment is last in the process, so it takes priority.

### Change queue and delivery

On each clock edge with `configEnable` = 1, in this order (`level_datalogger.vhd:160-198`):

1. Hand-over, on an edge with `LEVEL_MSG_RDY` = 1: `msgVld_r` takes the slot-0 valid flag, the frame registers take slot 0 when it is valid, and the queue shifts (slot 1 to slot 0, slot 1 empty) (`:164-172`).
2. Change detection: when `LEVEL_PINS` /= `levelPins_r`, the change with this edge's `TIMESTAMP(15..0)` and `LEVEL_PINS` goes to the first empty slot, counted after the shift of step 1 (`:176-182`). A change on a hand-over edge therefore takes the slot that the hand-over freed.
3. Overflow, when both slots are full after step 1: `coalesced_r` is set. If the new pins equal the slot-0 pins, slot 1 is emptied (the net change after slot 0 is nil); otherwise slot 1 is replaced by the new change with its own timestamp (`:183-194`).
4. `levelPins_r` takes `LEVEL_PINS` (`:196`).

Frames leave in change order, each with the values of its own change. Under sustained backpressure, the oldest waiting change and the latest level are kept with their own timestamps; changes between them are coalesced and flagged. Within one enabled interval, consecutive level frames never carry the same pins; a re-enable re-emits a non-zero current level (LEVEL-REQ-52); a zero level gives only the ENABLED frame.

`msgVld_r` changes only on a clock edge with `LEVEL_MSG_RDY` = 1 (`:164-165`) or with `dataloggerRst` = 1 (`:206-209`). A level frame is delivered on the edge with `LEVEL_MSG_VLD` = 1 and `LEVEL_MSG_RDY` = 1. The frame registers are loaded only on an edge with `LEVEL_MSG_RDY` = 1 and slot 0 valid (`:164-169`), so a presented level frame (`LEVEL_MSG_OUT` and `msgVld_r`) is held on every edge with `LEVEL_MSG_RDY` = 0; only a lifecycle frame overrides the port for its one cycle.

`LEVEL_MSG_RDY` is a grant, not a ready that follows valid: a waiting level frame is presented (`msgVld_r` raised) only on a clock edge with `LEVEL_MSG_RDY` = 1. A consumer must therefore assert `LEVEL_MSG_RDY` without waiting for `LEVEL_MSG_VLD`; one that waits for `LEVEL_MSG_VLD` first never receives a waiting level frame.

The lifecycle valid is a one-cycle pulse whatever `LEVEL_MSG_RDY` is. The port `LEVEL_MSG_VLD` is `msgVld_r` OR the lifecycle valid (`level_datalogger.vhd:236`), so it is high for that cycle and stays high without a low gap when a level frame is presented in the next cycle (for example an enable with a non-zero `LEVEL_PINS` and `LEVEL_MSG_RDY` = 1: the ENABLED frame, then the level frame).

With `LEVEL_MSG_RDY` held at 1, `LEVEL_MSG_VLD` rises on the clock edge after the edge that sees a change and stays high for one cycle when no further change follows; changes on consecutive edges keep it high across consecutive transfers.

### Lifecycle frames

`datalogger_lifecycle` registers `configEnable` into `en_r`. On the first clock edge after `configEnable` rises it loads an ENABLED frame and drives `MSG_VLD` high for one cycle; on the first edge after it falls it does the same with a DISABLED frame. `RST` clears `en_r` and `vld_r`. This entity takes the global `RST`, not `dataloggerRst`, so the DISABLED frame is produced while the capture registers are held in reset.

`MSG_VLD` of `datalogger_lifecycle` is a one-cycle pulse; the entity has no ready input. When `lifecycleVld` and `msgVld_r` are both high, `LEVEL_MSG_OUT` carries the lifecycle frame (`level_datalogger.vhd:231-233`).

### Reset and disable

| Condition | Effect |
|---|---|
| `RST` = 1 | `config_control` clears the latched payload, so `configEnable` = 0 and `dataloggerRst` = 1. `datalogger_lifecycle` clears `en_r` and `vld_r`. `LEVEL_MSG_VLD` = 0. |
| enable bit written to 0 | `dataloggerRst` = 1 clears the last sample, both queue slots, the frame registers, `msgVld_r` and `coalesced_r`. One DISABLED frame is emitted. |
| enable bit written to 1 | One ENABLED frame is emitted. `levelPins_r` starts at zero, so a non-zero `LEVEL_PINS` produces a level frame with the current level. |

Reset is synchronous in all three entities.

## Architecture

| File | Entity | Role |
|---|---|---|
| `level_datalogger.vhd` | `level_datalogger` | Change detection, two-slot change queue, frame registers, frame assembly, output mux. |
| `../../infra/config_control/config_control.vhd` | `config_control` | Instance `i_config_control`. Device-id match, configuration latch, `CAPTURE_RST`. |
| `../../infra/datalogger_lifecycle/datalogger_lifecycle.vhd` | `datalogger_lifecycle` | Instance `i_lifecycle`. ENABLED / DISABLED frames. |
| `../../../pkg_ip/datalogger/datalogger_pkg.vhd` | package `datalogger_pkg` | `C_LEVEL_INJ_PINS` = 8, `C_DATALOGGER_MSG_WIDTH` = 32. |

`ip.yml` lists only `level_datalogger.vhd` under `synthesis.sources` (`ip.yml:28-31`) and declares no `ips` dependencies (`ip.yml:43`). Library: `tich`.

### Generics

| Generic | Default | Use |
|---|---|---|
| `G_LEVEL_ID_WIDTH` | 5 | Width of the device-id field in `CONFIG` and in the frame. |
| `G_LEVEL_DEV_ID` | 24 | Device id. Range 0 to `2**G_LEVEL_ID_WIDTH - 1`. |
| `G_TIMESTAMP_WIDTH` | 16 | Width of `TIMESTAMP`. Range 16 to 32. Only bits 15..0 are used (`level_datalogger.vhd:146`, `:178`, `:181`, `:191`). |
| `G_CONFIG_WIDTH` | 16 | Width of `CONFIG`. |
| `G_ERROR_WIDTH` | 2 | Width of `LEVEL_ERRORS`. |
| `G_SIM_EN` | 0 | 1 prints elaboration notes (device id, config width, timestamp width). |
| `G_ILA_EN` | 1 | Declared; not read by the architecture. |

### Generic maps of the sub-entities

| Instance | Generic | Value |
|---|---|---|
| `i_config_control` | `G_DEV_ID_WIDTH`, `G_DEV_ID`, `G_CONFIG_WIDTH` | `G_LEVEL_ID_WIDTH`, `G_LEVEL_DEV_ID`, `G_CONFIG_WIDTH` |
| `i_config_control` | `G_BANK_EN` | default 0 (no config banking) |
| `i_lifecycle` | `G_DEV_ID`, `G_DEV_ID_WIDTH` | `G_LEVEL_DEV_ID`, `G_LEVEL_ID_WIDTH` |
| `i_lifecycle` | `G_TYPE`, `G_TS_WIDTH` | `"100"`, 16 |
| `i_lifecycle` | `G_CODE_ENABLED`, `G_CODE_DISABLED` | `x"03"`, `x"00"` |

## Items to confirm

- Lifecycle frames under backpressure. A lifecycle frame is valid for one cycle regardless of `LEVEL_MSG_RDY` (`datalogger_lifecycle.vhd:79-85`, `level_datalogger.vhd:236`). Whether the downstream arbiter always accepts it in that cycle is not visible from this IP.
- `LEVEL_PINS` has no synchroniser in this entity. Whether every instantiation feeds it from a synchronised source is outside this IP.
- `ip.yml` describes the trigger as "per CONFIG semantics". The architecture reads only bit 0 of the latched payload (`level_datalogger.vhd:129`, the only read of `deviceLoadConfig`); no other configuration bit changes behaviour.
