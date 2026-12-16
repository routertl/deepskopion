<!-- rr:fdd v1 ip=jtag_datalogger -->
<!-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# jtag_datalogger — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:c56afbafab19ded5 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `jtag_datalogger` v0.2

## Canonical References

- **Requirements** — `requirements.yml`: JTAG-REQ-1 (negative), JTAG-REQ-2 (behavioral), JTAG-REQ-3 (behavioral), JTAG-REQ-4 (behavioral), JTAG-REQ-5 (behavioral), JTAG-REQ-6 (behavioral), JTAG-REQ-7 (behavioral), JTAG-REQ-8 (negative), … (+3 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 7 scalar port(s)
  - parameters: `G_JTAG_DEV_ID`=16, `G_JTAG_PINS`=4
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| JTAG-REQ-1 | negative | Reset determinism: post-RST, JTAG_MSG_VLD stays low and NO message is emitted until the datalogger is enabled (CONFIG device-id match + enable bit) AND a TAP edge occurs. |
| JTAG-REQ-2 | behavioral | Identity: every emitted message carries device_id = G_JTAG_DEV_ID in bits[31:27] and domain DOMAIN_JTAG (0x8) is implied by the gather's domain stamp; enabling emits one lifecycle event (event_code 0x03), and disabling emits 0x00. Observed on `JTAG_MSG_OUT` / `JTAG_MSG_VLD`. |
| JTAG-REQ-3 | behavioral | DR capture: a Shift-DR of K bits is bracketed by dr_shift_begin (0x30) and dr_shift_end (0x40 \| valid_bits); the shifted TDI bytes are emitted as payload_tdi (type 001, LSB-first) on each completed byte. Observed on `JTAG_MSG_OUT` / `JTAG_MSG_VLD`. |
| JTAG-REQ-4 | behavioral | IR capture: a Shift-IR is bracketed by ir_shift_begin (0x10) and ir_shift_end (0x20 \| valid_bits); the IR TDI bytes are emitted as payload_tdi on `JTAG_MSG_OUT` / `JTAG_MSG_VLD`. |
| JTAG-REQ-5 | behavioral | Sub-byte length: for a partial (non-multiple-of-8) shift, the *_shift_end event low nibble equals the count of valid bits in the final byte (0 == the last byte was a full 8 bits). |
| JTAG-REQ-6 | behavioral | TDO captured alongside TDI: each shifted byte produces a distinct payload_tdi (002 master->device) AND payload_tdo (010 device->host) message, so both lanes of the exchange are recorded on `JTAG_MSG_OUT` / `JTAG_MSG_VLD`. |
| JTAG-REQ-7 | behavioral | TAP reset: five TCK edges with TMS=1 from any state reach TEST-LOGIC-RESET and emit a tap_reset event (event_code 0x0C) on `JTAG_MSG_OUT` / `JTAG_MSG_VLD`. |
| JTAG-REQ-8 | negative | Disabled silence: while the enable bit is low, the datalogger emits NO messages regardless of TAP activity on the pins. |
| JTAG-REQ-9 | negative | No silent drop: a capture-FIFO overflow under sustained downstream backpressure increments JTAG_ERRORS; lost messages are always counted, never silently discarded. |
| JTAG-REQ-10 | behavioral | Decode self-resets on disable. Unlike level/uart/i2c, the jtag datalogger does NOT take config_control.CAPTURE_RST: all capture is gated on ConfigEnable and the TAP FSM resyncs from the bus, and its enable/disable lifecycle (ENABLED 0x03 / DISABLED 0x00, event type "100") is computed from R.EnableQ inside the SAME ESA two-process block — so a blunt decode reset would risk suppressing the inline DISABLED marker (H.96). A disable -> re-enable therefore cleanly re-arms: ENABLED on enable, DISABLED on disable, ENABLED again on re-enable, on `JTAG_MSG_OUT` / `JTAG_MSG_VLD`. Honors the "don't generate non-necessary resets" rule. Disable uses an explicit matching-id word (CONFIG=0 does not disable a non-zero device-id, H.98). Verified by test_jtag_datalogger.capture_rst_reconfig. See docs/standards/datalogger_compliance_checklist.md §10. |
| JTAG-REQ-11 | behavioral | Verbose tap_state stream. When CONFIG bit[2] (verbose_tap) is set, the datalogger emits a tap_state message (type 0b011) on EVERY TAP-FSM transition (not on self-loops), with payload[3:0] = the 4-bit code of the state just entered (test_logic_reset=0x0 .. update_ir=0xF, matching jtag_datalogger_protocol.yml tap_states / StateType'pos). With verbose_tap=0 no tap_state message is ever emitted. A known TMS trajectory therefore produces an exact, deterministic tap_state code sequence. Verified by test_jtag_datalogger.verbose_tap_trajectory and verbose_tap_off_no_state. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  jtag_datalogger["jtag_datalogger"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `a619c8fe` on 2026-12-04. The per-cycle processing, the staging queue, the enable events, `JTAG_ERRORS` and all `jtag_datalogger.vhd` line numbers were updated with the staging queue on 2026-12-04.

`jtag_datalogger` is a passive IEEE 1149.1 (JTAG) observer. `TCK`, `TMS`, `TDI` and `TDO` are inputs only; the block has no output to the scan chain (`jtag_datalogger.vhd:50-61`).
It samples the four lines on `CLK`, tracks the 16-state TAP controller, and captures the IR and DR shift streams byte by byte for both `TDI` and `TDO`.
It emits 32-bit messages: payload bytes, shift begin and end events, TAP reset events, enable and disable events, and optional TAP state messages.
Messages pass through an 8-entry staging queue and a FIFO (16 entries by default) to a valid/ready output. Messages lost to a full FIFO or a full staging queue are counted on `JTAG_ERRORS`.
Enable and verbose mode come from the shared `CONFIG` bus through an instance of `config_control`.

## Theory of Operation

### Ports

| Port | Dir | Width (default) | Description |
|---|---|---|---|
| `CLK` | in | 1 | Sampling and logic clock. |
| `RST` | in | 1 | Synchronous reset, active high. |
| `JTAG_PINS` | in | `G_JTAG_PINS` (4) | [0] `TCK`, [1] `TMS`, [2] `TDI`, [3] `TDO`. Observed only. |
| `CONFIG` | in | `G_CONFIG_WIDTH` (16) | Shared configuration bus. |
| `TIMESTAMP` | in | `G_TIMESTAMP_WIDTH` (16) | Timestamp. Bits [15:0] go into each message. |
| `JTAG_MSG_OUT` | out | `C_DATALOGGER_MSG_WIDTH` (32) | FIFO head word. |
| `JTAG_MSG_VLD` | out | 1 | '1' while the FIFO is not empty. |
| `JTAG_MSG_RDY` | in | 1 | Consumer ready. A word is consumed in a cycle with `JTAG_MSG_VLD = '1'` and `JTAG_MSG_RDY = '1'`. |
| `JTAG_ERRORS` | out | `G_ERROR_WIDTH` (2) | Saturating count: one per message dropped at a full FIFO or a full staging queue. |

`C_DATALOGGER_MSG_WIDTH` is 32 (`datalogger_pkg.vhd:42`).

### Configuration

`config_control` strips the 5-bit device id from `CONFIG` and returns the payload as `deviceLoadConfig` (`jtag_datalogger.vhd:176-187`).

| `CONFIG` bit | Field | Internal signal |
|---|---|---|
| [15:11] | device id, compared with `G_JTAG_DEV_ID` | - |
| [2] | verbose_tap | `verboseTap` |
| [0] | enable | `configEnable` |

Other payload bits are not read. With the default `G_JTAG_DEV_ID` = 16: enable = `0x8001`, enable with verbose_tap = `0x8005`, disable = `0x8000`.
The latch and reset rules of `config_control` apply (two-edge latch, latch only on a change of the bus value, `config_control.vhd:109-115`).

### Message format

Built by function `MkMsg` (`jtag_datalogger.vhd:118-123`).

| Bits | Field | Source |
|---|---|---|
| [31:27] | device id | `to_unsigned(G_JTAG_DEV_ID, 5)` |
| [26:24] | type | see below |
| [23:8] | timestamp | `TIMESTAMP(15 downto 0)` in the cycle in which the synchronised `TCK` rise (`TckRise`) or the enable change is detected, not the cycle of the `TCK` pin transition (see the latency item) |
| [7:0] | payload | data byte, state code or event code |

| Type | Constant | Payload |
|---|---|---|
| `001` | `C_TYPE_TDI` | One `TDI` byte, LSB first. |
| `010` | `C_TYPE_TDO` | One `TDO` byte, LSB first. |
| `011` | `C_TYPE_TAP_STATE` | `0000` & 4-bit code of the state entered. Only with verbose_tap = 1 (`jtag_datalogger.vhd:292`). |
| `100` | `C_TYPE_EVENT` | Event code. |

| Event code | Constant | Condition |
|---|---|---|
| `0x00` | `C_EV_DISABLED` | Falling edge of `configEnable`. |
| `0x03` | `C_EV_ENABLED` | Rising edge of `configEnable`. |
| `0x0C` | `C_EV_TAP_RESET` | Transition into `S_TEST_LOGIC_RESET` from another state. |
| `0x10` | `C_EV_IR_BEGIN` | `S_CAPTURE_IR` to `S_SHIFT_IR`. |
| `0x20` to `0x27` | `C_EV_IR_END` | `S_SHIFT_IR` to `S_EXIT1_IR`. Bits [2:0] = n, the valid bits in the last byte (0 = last byte full). |
| `0x30` | `C_EV_DR_BEGIN` | `S_CAPTURE_DR` to `S_SHIFT_DR`. |
| `0x40` to `0x47` | `C_EV_DR_END` | `S_SHIFT_DR` to `S_EXIT1_DR`. Bits [2:0] = n, as for IR. |

All messages produced in one cycle carry the same timestamp.

### Input sampling

| Line | Registers | Use |
|---|---|---|
| `TCK` | `TckM`, `TckS`, `TckQ` | Two-stage synchroniser plus one delay. `TckRise` = `TckS = '1'` and `TckQ = '0'` (`jtag_datalogger.vhd:217`). |
| `TMS` | `TmsM`, `TmsS` | Two-stage synchroniser. |
| `TDI` | `TdiM`, `TdiS` | Two-stage synchroniser. |
| `TDO` | `TdoM`, `TdoS` | Two-stage synchroniser. |

`TmsS`, `TdiS` and `TdoS` have the same depth as `TckS`, so the values used at a detected rising edge are those sampled together with it.
`TckRise` is '1' for one `CLK` cycle per `TCK` rising edge.
The header comment (`jtag_datalogger.vhd:20-26`) states that `TCK` has to be well below the `CLK` frequency, about `CLK`/4 or slower. The staging queue is sized for that rate (see Staging queue).

### TAP controller

Enumeration `t_state` and function `TapNext` (`jtag_datalogger.vhd:89-115`). The code is `t_state'pos`, used in tap_state messages.

| Code | State | Next, `TMS` = 0 | Next, `TMS` = 1 |
|---|---|---|---|
| 0x0 | `S_TEST_LOGIC_RESET` | `S_RUN_TEST_IDLE` | `S_TEST_LOGIC_RESET` |
| 0x1 | `S_RUN_TEST_IDLE` | `S_RUN_TEST_IDLE` | `S_SELECT_DR_SCAN` |
| 0x2 | `S_SELECT_DR_SCAN` | `S_CAPTURE_DR` | `S_SELECT_IR_SCAN` |
| 0x3 | `S_CAPTURE_DR` | `S_SHIFT_DR` | `S_EXIT1_DR` |
| 0x4 | `S_SHIFT_DR` | `S_SHIFT_DR` | `S_EXIT1_DR` |
| 0x5 | `S_EXIT1_DR` | `S_PAUSE_DR` | `S_UPDATE_DR` |
| 0x6 | `S_PAUSE_DR` | `S_PAUSE_DR` | `S_EXIT2_DR` |
| 0x7 | `S_EXIT2_DR` | `S_SHIFT_DR` | `S_UPDATE_DR` |
| 0x8 | `S_UPDATE_DR` | `S_RUN_TEST_IDLE` | `S_SELECT_DR_SCAN` |
| 0x9 | `S_SELECT_IR_SCAN` | `S_CAPTURE_IR` | `S_TEST_LOGIC_RESET` |
| 0xA | `S_CAPTURE_IR` | `S_SHIFT_IR` | `S_EXIT1_IR` |
| 0xB | `S_SHIFT_IR` | `S_SHIFT_IR` | `S_EXIT1_IR` |
| 0xC | `S_EXIT1_IR` | `S_PAUSE_IR` | `S_UPDATE_IR` |
| 0xD | `S_PAUSE_IR` | `S_PAUSE_IR` | `S_EXIT2_IR` |
| 0xE | `S_EXIT2_IR` | `S_SHIFT_IR` | `S_UPDATE_IR` |
| 0xF | `S_UPDATE_IR` | `S_RUN_TEST_IDLE` | `S_SELECT_DR_SCAN` |

The state advances only on a detected `TCK` rising edge while `configEnable = '1'` (`jtag_datalogger.vhd:248`, `:298`). Five processed edges with `TMS` = 1 reach `S_TEST_LOGIC_RESET` from any state (`TapNext`, `jtag_datalogger.vhd:94-115`).

### Per-cycle processing

Process `pr_comb` (`jtag_datalogger.vhd:197-325`) does three things in every `CLK` cycle, in this order.

1. Push (`:226-237`). When the staging queue is not empty, its oldest message `Stg(StgRd)` is written to the message RAM at `WrPtr` and `WrPtr` increments; if the FIFO is full the message is dropped and `OverflowCnt` increments, saturating at all ones. `StgRd` increments and the queue count decrements in both cases.
2. Capture (`:239-301`). The messages of this cycle are formed, in this order:
   - an enable event, when `configEnable` differs from `EnableQ` (the previous cycle's value, `:219`): ENABLED (`x"03"`) for a change to 1, DISABLED (`x"00"`) for a change to 0 (`:243-246`);
   - a TAP step, when `configEnable = '1'` and `TckRise = '1'` (`:248-299`), see below.
3. Append (`:303-317`). The messages of step 2 are appended to the staging queue in that order. A message that finds the queue full (8 entries) is not stored and `OverflowCnt` increments, saturating.

The push does not block the capture: a `TCK` edge or an enable change is processed in the cycle it is detected, whatever the queue holds.

A TAP step produces up to four messages, in this order:

1. Shift capture. In `S_SHIFT_DR` or `S_SHIFT_IR`, `TdiS` and `TdoS` enter the top of `TdiAcc` and `TdoAcc` (right shift) and `BitCnt` increments. On the eighth bit, one `TDI` and one `TDO` message are formed and `BitCnt` returns to 0.
2. Boundary event. Begin, end or TAP reset event, per the event table. On a shift end with `BitCnt /= 0` and no full byte formed in step 1, the partial `TDI` and `TDO` bytes come first. Begin and end events clear `BitCnt`.
3. tap_state message, when verbose_tap = 1 and the next state differs from the current state.
4. The TAP state register takes the next state.

### Staging queue

| Item | Value |
|---|---|
| Storage | `Stg`, 8 words of 32 bits (`C_STG_DEPTH`, `jtag_datalogger.vhd:125-136`) |
| Indices | `StgWr`, `StgRd`, 3 bits, wrapping; `StgCnt`, 0 to 8 |
| Input | up to 5 messages per cycle (one enable event and four TAP-step messages) |
| Output | one message per cycle to the FIFO |

Depth. The peak queue occupancy was computed by exhaustive enumeration of every `TMS` sequence of 10 `TCK` edges from every TAP state and bit count, with verbose_tap on and the message rules above:

| `TCK` period | Enable changes | Peak occupancy |
|---|---|---|
| 4, 5 or 8 `CLK` cycles | none | 4 |
| 4, 5 or 8 `CLK` cycles | one every 4 cycles, any phase | 5 |
| 4, 5 or 8 `CLK` cycles | one every 2 cycles, any phase | 5 |
| 4 `CLK` cycles | one every cycle | grows without bound (21 after 10 edges) |

Example of a dense pattern: one-bit DR scans, `S_EXIT1_DR` (partial `TDI`, partial `TDO`, end event and tap_state: four messages on one edge), `S_UPDATE_DR`, `S_SELECT_DR_SCAN`, `S_CAPTURE_DR` (one tap_state each), then `S_SHIFT_DR` (begin event and tap_state): 9 messages in 5 edges, that is 20 cycles at `TCK` = `CLK`/4, against 20 pushes. The occupancy bound in the table comes from the enumeration, not from this example. With `TCK` at `CLK`/4 or slower and enable changes at least two cycles apart, the 8-entry queue never fills (margin of 3 over the peak of 5). Outside these conditions a message that finds the queue full is counted in `JTAG_ERRORS`, not dropped silently. The enumeration counts enable events in every cycle and ignores that `configEnable = '0'` stops TAP messages, so it overestimates the load.

Shift details:

- The bit present at the `S_SHIFT_*` to `S_EXIT1_*` edge is shifted in, as the last bit of the shift.
- A begin event is staged only on the `S_CAPTURE_*` to `S_SHIFT_*` transition (`jtag_datalogger.vhd:265`, `:274`). A shift that passes through `S_PAUSE_*` and returns through `S_EXIT2_*` produces an end event at each exit from the shift state and no new begin event.
- For a partial last byte with n valid bits, the bits sit in byte positions [7:8-n] (`jtag_datalogger.vhd:28-31`). Software right-aligns the byte by 8 - n.
- `TdiAcc` and `TdoAcc` are not cleared by begin or end events. The low 8 - n bits of a partial byte hold earlier accumulator contents.

### Message FIFO

| Item | Value |
|---|---|
| Depth | `2**G_FIFO_DEPTH_LOG2` = 16 words of 32 bits (`msgRam_r`) |
| Pointers | `WrPtr`, `RdPtr`, `G_FIFO_DEPTH_LOG2 + 1` = 5 bits, including a wrap bit |
| Empty | `WrPtr = RdPtr` |
| Full | low bits equal and wrap bits different (`jtag_datalogger.vhd:189-190`) |
| Write | synchronous, in `pr_seq`, when `ramWe = '1'` |
| Read | `JTAG_MSG_OUT = msgRam_r(RdPtr)`, combinational from the RAM and `RdPtr` (`jtag_datalogger.vhd:345`) |
| Pop | `RdPtr` increments when the FIFO is not empty and `JTAG_MSG_RDY = '1'` |

`JTAG_MSG_OUT` holds the head word until it is accepted. `JTAG_ERRORS` = `OverflowCnt` (`jtag_datalogger.vhd:347`). It is written only by a drop at a full FIFO (`:232-234`) and a drop at a full staging queue (`:312-314`), and cleared only by `RST` (`:333-334`).

### Enable and disable

- While `configEnable = '0'`, no `TCK` edge is processed. The TAP state, `BitCnt` and the accumulators are frozen. Words already staged or in the FIFO still drain.
- Disable and re-enable clear no capture state. After re-enable, the TAP state tracks the bus from the frozen value; a TAP reset sequence (five `TMS` = 1 edges) realigns it.
- The `CAPTURE_RST` output of `config_control` is left open (`jtag_datalogger.vhd:185`). The enable and disable events are produced inline in `pr_comb`.

### Reset behaviour

- `RST` is synchronous and active high. `pr_seq` loads `C_REG_INIT` (`jtag_datalogger.vhd:155-161`, `:333-334`): TAP state `S_TEST_LOGIC_RESET`, synchroniser and delay registers '0', `EnableQ` '0', accumulators, `BitCnt`, the staging queue, pointers and `OverflowCnt` zero.
- `msgRam_r` is not reset. The FIFO is empty after reset because both pointers are zero.
- `RST` also resets the `config_control` instance, so `configEnable` is '0' after reset. The first message after reset is the enable event, staged once a matching enable word is latched.

## Architecture

| File | Content |
|---|---|
| `jtag_datalogger.vhd` | Entity `jtag_datalogger`, architecture `rtl`. |
| `jtag_datalogger_protocol.yml` | Message, event, TAP state and configuration vocabulary. |

Structure of `rtl`:

| Item | Kind | Role |
|---|---|---|
| `i_config_control` | instance of `tich.config_control` | Device-id filter and latch for `CONFIG`. |
| `pr_comb` | combinational process, `process(all)` | Synchroniser next-state, TAP step, staging, push, read handshake. Next state in record variable `V`. |
| `pr_seq` | clocked process | Registers record `reg_r` with synchronous reset; writes `msgRam_r`. |
| `TapNext` | function | TAP next-state table. |
| `MkMsg` | function | Message assembly. |
| `t_reg` / `C_REG_INIT` | record type / constant | All registered state except the RAM. |
| `t_stage_array` | array 0 to 4 of 32-bit words | The messages formed in one cycle. |
| `t_stage_ring` | array 0 to 7 of 32-bit words | Staging queue. |
| `t_msg_ram` | array of `C_FIFO_DEPTH` 32-bit words | Message FIFO storage. |

`i_config_control` generic map: `G_DEV_ID => G_JTAG_DEV_ID`, `G_CONFIG_WIDTH => G_CONFIG_WIDTH`. All other `config_control` generics keep their defaults (`G_DEV_ID_WIDTH` = 5, `G_BANK_EN` = 0).

The package `tich.datalogger_pkg` supplies `C_DATALOGGER_MSG_WIDTH`. The block does not instantiate `datalogger_lifecycle`.

### Generics

| Generic | Type | Default | Use |
|---|---|---|---|
| `G_JTAG_ID_WIDTH` | integer | 5 | Sizes `deviceLoadConfig` (`G_CONFIG_WIDTH - G_JTAG_ID_WIDTH`). |
| `G_JTAG_DEV_ID` | natural range 0 to 31 | 16 | Device id for `CONFIG` matching and message bits [31:27]. |
| `G_JTAG_PINS` | natural range 4 to 4 | 4 | Width of `JTAG_PINS`. |
| `G_TIMESTAMP_WIDTH` | natural range 16 to 32 | 16 | Width of `TIMESTAMP`. |
| `G_CONFIG_WIDTH` | integer | 16 | Width of `CONFIG`. |
| `G_ERROR_WIDTH` | integer | 2 | Width of `OverflowCnt` and `JTAG_ERRORS`. |
| `G_FIFO_DEPTH_LOG2` | integer | 4 | FIFO depth = `2**G_FIFO_DEPTH_LOG2`. |

## Items to confirm

- `G_JTAG_ID_WIDTH` is not passed to `config_control`, which uses its default `G_DEV_ID_WIDTH` = 5, and `MkMsg` uses a fixed 5-bit id. The port widths agree only when `G_JTAG_ID_WIDTH` = 5 (`jtag_datalogger.vhd:170`, `:184`; `config_control.vhd:61`).
- `G_TIMESTAMP_WIDTH` accepts 16 to 32, but `MkMsg` uses `TIMESTAMP(15 downto 0)` only (`jtag_datalogger.vhd:122`).
- Minimum `TCK` high and low times. A `TCK` edge is processed in the cycle it is detected whatever the staging queue holds (Per-cycle processing), so the edge rate is limited only by the synchroniser and by the queue bound above (`TCK` at `CLK`/4 or slower). The header comment gives about `CLK`/4. Not measured on a board.
- Latency derived from the register stages, not measured: the third `CLK` rising edge, counted from the first edge that samples `TCK` high, appends the step's messages to the staging queue (`jtag_datalogger.vhd:213`, `:217`, `:303-317`); each message reaches the FIFO one edge after the messages queued ahead of it (`:226-237`, `:338`). It is on `JTAG_MSG_OUT` with `JTAG_MSG_VLD = '1'` once the FIFO holds no older word; an older word with a stalled consumer stays on the output, and a full FIFO drops the new word and counts it.
- `jtag_datalogger_protocol.yml` differs from the VHDL in these points: it defines `CONFIG` bit 1 as capture_tdo, but the VHDL always captures `TDO` (`jtag_datalogger.vhd:254`, `:257`); it defines `JTAG_ERRORS` as two flags (overflow, TAP desync), but the VHDL drives a saturating overflow count; it lists event `0x05` (overflow_error), which the VHDL never emits (event constants, `jtag_datalogger.vhd:73-79`); it describes a front end in the `TCK` clock domain with a CDC FIFO, while the VHDL samples on `CLK`.
- `requirements.yml` JTAG-REQ-6 names type "002" for payload_tdi. The VHDL constant `C_TYPE_TDI` is `001` (`jtag_datalogger.vhd:67`).
- `requirements.yml` JTAG-REQ-1 says no message is emitted until the datalogger is enabled and a TAP edge occurs. The VHDL emits the enable event on enable, without a TAP edge.
