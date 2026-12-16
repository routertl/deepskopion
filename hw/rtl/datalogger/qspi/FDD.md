<!-- rr:fdd v1 ip=qspi_datalogger -->
# qspi_datalogger — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:23461093f2b243fa -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `qspi_datalogger` v0.4

## Canonical References

- **Requirements** — `requirements.yml`: QSPI-REQ-10 (behavioral), QSPI-REQ-11 (behavioral), QSPI-REQ-12 (behavioral), QSPI-REQ-13 (behavioral), QSPI-REQ-14 (behavioral), QSPI-REQ-15 (behavioral), QSPI-REQ-22 (behavioral), QSPI-REQ-40 (behavioral), … (+5 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 7 scalar port(s)
  - parameters: `G_QSPI_ID_WIDTH`=5, `G_QSPI_DEV_ID`=28, `G_QSPI_PINS`=6, `G_TIMESTAMP_WIDTH`=16, `G_CONFIG_WIDTH`=16, `G_ERROR_WIDTH`=2, `G_ENABLE_INFILTER`=0, `G_ILA_EN`=1
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| QSPI-REQ-10 | behavioral | PAYLOAD emission on `QSPI_MSG_OUT` per captured byte. Each completed 8-bit sample emits payloadA ({Q1,Q0}) then payloadB ({Q3,Q2}) in the quad build; back-to-back bytes in one CS frame emit one A/B pair each, in order. Backpressure: `QSPI_MSG_RDY` held low holds the payload until RDY rises (no silent drop of a single held byte). 3-wire halfDuplexMode (`CONFIG` bit 2) emits payloadA only (B suppressed). 2-wire noChipSelectMode (`CONFIG` bit 3) self-starts sampling with no CS edge (feature). Verified by test_qspi_capture.{test_multibyte_backtoback_io0,test_backpressure_holds_payload, test_half_duplex_no_b_payload,test_no_cs_2wire_capture}. |
| QSPI-REQ-11 | behavioral | CS-gated framing — a falling CS on `QSPI_PINS`(1) opens a transaction (CS_DOWN event 0x09 or a new-polarity variant 0x10/0x11 on `QSPI_MSG_OUT`) and a rising CS closes it (CS_UP 0x0A). Verified by test_qspi_capture.test_cs_framing_events. |
| QSPI-REQ-12 | behavioral | MODE 0 (CPOL=0, CPHA=0) byte capture — sample `QSPI_PINS` data on the SCLK rising edge; the `QSPI_MSG_OUT` payload byte equals the MSB-first driven value. Verified by test_qspi_capture.test_mode0_single_byte_io0. |
| QSPI-REQ-13 | behavioral | MODE 1 (CPOL=0, CPHA=1) byte capture — `QSPI_PINS` data driven on the rising edge, sampled on the falling edge; byte on `QSPI_MSG_OUT`. Verified by test_qspi_capture.test_mode1_single_byte_io0. |
| QSPI-REQ-14 | behavioral | MODE 2 (CPOL=1, CPHA=0) byte capture with CPOL AUTO-DETECTED from the idle-high SCLK level on `QSPI_PINS`(0) latched at CS-assert; and CPOL re-latch across a polarity change between frames (new-polarity-high event 0x10 on `QSPI_MSG_OUT`). Verified by test_qspi_capture.{test_mode2_single_byte_io0,test_cpol_change_between_frames}. |
| QSPI-REQ-15 | behavioral | MODE 3 (CPOL=1, CPHA=1) byte capture with CPOL auto-detected; sample `QSPI_PINS` data on the SCLK rising (second) edge; byte on `QSPI_MSG_OUT`. Verified by test_qspi_capture.test_mode3_single_byte_io0. |
| QSPI-REQ-22 | behavioral | Quad data-phase decode — four independent bytes on `QSPI_PINS` IO0..IO3 (MSB-first per line) reconstruct on `QSPI_MSG_OUT` as payloadA={Q1,Q0} then payloadB={Q3,Q2}. The two payload packets share type tag 001 and are distinguished only by delivery order (A then B). Verified by test_qspi_capture.test_quad_four_lines. |
| QSPI-REQ-40 | behavioral | Protocol-violation handling — CS rises mid-byte (N<8 bits). The datalogger emits the CS_UP_INCOMPLETE event (0x0B) and a `QSPI_MSG_OUT` payload whose captured bits are LEFT-justified (MSB-aligned) + zero-padded (feature fix). Verified by test_qspi_capture.test_partial_byte_padding. |
| QSPI-REQ-100 | behavioral | Adversarial idle bus — with CS held HIGH, SCLK/data toggling on `QSPI_PINS` must NOT be sampled (the edge detectors are CE-gated by not-CSn); zero payload frames on `QSPI_MSG_OUT`. Verified by test_qspi_capture.test_idle_bus_cs_high_no_payload. |
| QSPI-REQ-31 | behavioral | Device-id filter — `CONFIG`[15:11] addresses a specific datalogger instance; only the instance whose id matches G_QSPI_DEV_ID applies the config. A `CONFIG` word addressed to a different id is ignored (no enable, no START on `QSPI_MSG_OUT`). Verified by test_qspi_capture.test_device_id_filter. |
| QSPI-REQ-41 | behavioral | Input glitch filter — with G_ENABLE_INFILTER=1 each `QSPI_PINS` bit passes through a 2-cycle agreement debouncer (tich.infilter). A clean transfer is still captured correctly (matched SCLK/data latency), and a sub-2-cycle spurious SCLK pulse is rejected (no extra sample, byte stays aligned on `QSPI_MSG_OUT`). Verified by test_qspi_infilter.{test_infilter_clean_capture,test_infilter_rejects_sclk_glitch}. |
| QSPI-REQ-50 | behavioral | On RST='1' (active high), `QSPI_MSG_VLD` is held low and `QSPI_ERRORS` is cleared. After RST de-assert, the datalogger remains quiescent until valid bus activity on `QSPI_PINS` — no spurious message emission during the post-reset idle window. |
| QSPI-REQ-51 | behavioral | Decode self-resets on disable (feature Phase 2). Unlike level/uart/i2c, the qspi datalogger does NOT take config_control.CAPTURE_RST: its decode FSM already self-resets when configEnable=0 — it returns to the STOP (idle) state and clears its sample count — and its enable/disable lifecycle (START 0x03 / STOP 0x00, event type "100") is woven INTO that FSM, so wiring CAPTURE_RST would be redundant and would risk suppressing the inline DISABLED/STOP marker (H.96). A disable -> re-enable therefore cleanly re-arms: START on enable, STOP on disable, START again on re-enable, on `QSPI_MSG_OUT` / `QSPI_MSG_VLD`. Honors the "don't generate non-necessary resets" rule. Verified by test_qspi_datalogger.test_capture_rst_reconfig. See docs/standards/datalogger_compliance_checklist.md §10. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  qspi_datalogger["qspi_datalogger"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `f5c0c1f2` on 2026-12-01.

- `QSPI_PINS` is an input; the entity has no output toward the SPI bus (qspi_datalogger.vhd:50-62).
- `QSPI_PINS(0)` is SCLK, `QSPI_PINS(1)` is CSn, `QSPI_PINS(2)` and up are data lines 0 to 3 (qspi_datalogger.vhd:178-182).
- `G_QSPI_PINS` is 3 to 6; the number of data lines is `G_QSPI_PINS - 2` (qspi_datalogger.vhd:38, 99).
- Output words on `QSPI_MSG_OUT` are 32 bits wide (qspi_datalogger.vhd:58; ../../pkg_ip/datalogger/datalogger_pkg.vhd:42).
- `CONFIG` is applied only when its upper `G_QSPI_ID_WIDTH` bits equal `G_QSPI_DEV_ID` (qspi_datalogger.vhd:291-303; ../infra/config_control/config_control.vhd:80-83, 102-112).
- Configuration bits after the device id: bit 0 enable, bit 1 `clockPhase` (CPHA), bit 2 `halfDuplexMode`, bit 3 `noChipSelectMode` (qspi_datalogger.vhd:306-309).
- `RST` is synchronous and active high (qspi_datalogger.vhd:233-235, 485-488, 548-552).

## Theory of Operation

Input sampling:

- With `G_ENABLE_INFILTER = 1`, each pin passes through a `tich.infilter` instance with `G_DEB_CYCLES => 2`; otherwise the pins are used directly (qspi_datalogger.vhd:188-204).
- Clock polarity `clockPolarity_r` is latched from SCLK on each CSn falling edge; it is not a configuration bit (qspi_datalogger.vhd:227-237).
- While CSn is low, the sample strobe `qspiCE` fires on an SCLK rising edge when `clockPhase xor clockPolarity_r` is 0, and on an SCLK falling edge when it is 1 (qspi_datalogger.vhd:240-242, 250, 261).
- On each strobe, each data line shifts one bit into its own 8-bit register at bit 0, so the first bit ends at bit 7 (qspi_datalogger.vhd:311-318).

Capture FSM (process `pr_nsl_fsm`), `type t_fsm_qspi is (STOP, WAIT_START, IDLE, SAMPLING, PAD_PACKET)` (qspi_datalogger.vhd:105):

- `STOP`: enable = 1 queues event 0x03 and moves to `WAIT_START` (qspi_datalogger.vhd:385-392).
- `WAIT_START`: moves to `IDLE` once an output word is valid, and sets the previous polarity to the inverse of the current one (qspi_datalogger.vhd:393-400).
- `IDLE`: a CSn falling edge, delayed one clock, moves to `SAMPLING` and queues event 0x09, or 0x10 / 0x11 when the latched polarity is a new high / low value (qspi_datalogger.vhd:288, 403-414).
- `IDLE` with `noChipSelectMode = 1` moves to `SAMPLING` without a CSn edge and without an event (qspi_datalogger.vhd:415-421).
- `IDLE` with enable = 0 queues event 0x00 and moves to `STOP` (qspi_datalogger.vhd:422-426).
- `SAMPLING` and `PAD_PACKET` do not read enable (qspi_datalogger.vhd:427-467).
- `SAMPLING`: each 8th strobe marks one byte per data line for output (qspi_datalogger.vhd:430-437).
- `SAMPLING`: a CSn rising edge with 0 bits counted queues event 0x0A and moves to `IDLE` (qspi_datalogger.vhd:446-450).
- `SAMPLING`: a CSn rising edge with 1 to 7 bits counted moves to `PAD_PACKET` (qspi_datalogger.vhd:451-457).
- `PAD_PACKET` shifts in 0 once per clock until 8 bits are counted, then marks the byte for output and queues event 0x0B (qspi_datalogger.vhd:325-329, 455, 459-467).
- A timeout of `G_CLK_FREQ_HZ/1000` clocks without an SCLK rising edge while CSn is low queues event 0x04 in `SAMPLING` and moves to `IDLE` (qspi_datalogger.vhd:81-82, 338-354, 439-444).
- `QSPI_ERRORS(0)` is the timeout flag; the other bits are 0 (qspi_datalogger.vhd:561).

Delivery FSM (process `pr_seq_deliver`), `type t_fsm_seq is (IDLE, GENERATE_PACKET_A, GENERATE_PACKET_B, SEND_EVENT)` (qspi_datalogger.vhd:106):

- A pending payload is sent before a pending event (qspi_datalogger.vhd:512-520).
- Payload A is sent, then payload B; B is skipped when `halfDuplexMode` or `noChipSelectMode` is 1 (qspi_datalogger.vhd:521-537).
- A word is loaded only in a clock where `QSPI_MSG_RDY` is 1; `QSPI_MSG_VLD` is then 1 for one clock (qspi_datalogger.vhd:499, 524-543, 558).
- There is one pending flag for events and one for payloads; a new event overwrites the held event code `eventPktBuff_r` (qspi_datalogger.vhd:145-149, 502-510).

## Architecture

Instances in `qspi_datalogger`:

- `tich.infilter`, one per pin, only when `G_ENABLE_INFILTER = 1` (qspi_datalogger.vhd:188-200).
- `tich.edge_detector`, four instances: SCLK rising, SCLK falling, CSn rising, CSn falling (qspi_datalogger.vhd:244-286).
- `tich.config_control`, one instance (qspi_datalogger.vhd:291-303).
- There is no FIFO; the output is the single register `msg2Send_r` (qspi_datalogger.vhd:142, 496-559).

Output words, with the default `G_QSPI_ID_WIDTH = 5`:

| Word | [31:27] | [26:24] | [23:8] | [7:0] | Source |
|---|---|---|---|---|---|
| Payload A, more than 2 data lines | `G_QSPI_DEV_ID` | 001 | 0x00 & data line 1 byte | data line 0 byte | (qspi_datalogger.vhd:361-362) |
| Payload B, more than 2 data lines | `G_QSPI_DEV_ID` | 001 | 0x00 & data line 3 byte | data line 2 byte | (qspi_datalogger.vhd:363) |
| Payload A, 2 or fewer data lines | `G_QSPI_DEV_ID` | 001 | `TIMESTAMP[15:0]` at byte capture | data line 0 byte | (qspi_datalogger.vhd:364-366, 507-509) |
| Payload B, 2 or fewer data lines | `G_QSPI_DEV_ID` | 010 | `TIMESTAMP[15:0]` at byte capture | data line 1 byte | (qspi_datalogger.vhd:367, 507-509) |
| Event | `G_QSPI_DEV_ID` | 100 | `TIMESTAMP[15:0]` at event capture | event code | (qspi_datalogger.vhd:371, 502-505) |
| Idle value, `QSPI_MSG_VLD = 0` | `G_QSPI_DEV_ID` | 010 | 0x0000 | 0x00 | (qspi_datalogger.vhd:372, 500) |

Event codes (qspi_datalogger.vhd:84-91):

| Code | Constant |
|---|---|
| 0x00 | `C_EVENT_STOP` |
| 0x03 | `C_EVENT_START` |
| 0x04 | `C_EVENT_TIMEOUT` |
| 0x09 | `C_EVENT_CS_DOWN` |
| 0x0A | `C_EVENT_CS_UP` |
| 0x0B | `C_EVENT_CS_UP_INCOMPLETE` |
| 0x10 | `C_EVENT_CS_DOWN_NEW_POL_H` |
| 0x11 | `C_EVENT_CS_DOWN_NEW_POL_L` |

## Items to confirm

- Payload B reads `qspiSrQx_r(3)` at `G_QSPI_PINS = 5` and `qspiSrQx_r(1)` at `G_QSPI_PINS = 3`, outside the `t_qspi_byte` index range; elaboration at these two values is not confirmed (qspi_datalogger.vhd:99, 108, 361-367).
- With 2 or fewer data lines, payload B type 010 equals `C_QSPI_PACKET_ERROR_TYPE`, the type of the idle value (qspi_datalogger.vhd:95, 97, 367, 372); how a consumer tells them apart is not confirmed.
- With `noChipSelectMode = 1`, sampling still requires `QSPI_PINS(1)` low (qspi_datalogger.vhd:240, 250, 261); the board wiring of that pin on a 2-wire bus is not confirmed.
