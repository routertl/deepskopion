<!-- rr:fdd v1 ip=i2c_datalogger -->
# i2c_datalogger — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:10ea8004e46b6971 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `i2c_datalogger` v0.2

## Canonical References

- **Requirements** — `requirements.yml`: I2C-REQ-1 (behavioral), I2C-REQ-2 (behavioral), I2C-REQ-3 (behavioral), I2C-REQ-4 (behavioral), I2C-REQ-5 (behavioral), I2C-REQ-10 (behavioral), I2C-REQ-11 (behavioral), I2C-REQ-12 (behavioral), … (+3 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 7 scalar port(s)
  - parameters: `G_I2C_ID_WIDTH`=5, `G_I2C_DEV_ID`=28, `G_TIMESTAMP_WIDTH`=16, `G_CONFIG_WIDTH`=16, `G_ERROR_WIDTH`=2, `G_ILA_EN`=1
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| I2C-REQ-1 | behavioral | On CONFIG[0]=1 with addressed device_id, emits an ENABLED event message (event_code=0x03) marking the start of capture. |
| I2C-REQ-2 | behavioral | On CONFIG[0]=0 with addressed device_id, emits a DISABLED event message (event_code=0x00) marking the end of capture. |
| I2C-REQ-3 | behavioral | Detects a START condition (SDA falling while SCL is high) and emits a START event message (event_code=0x09) with the timestamp of the edge. |
| I2C-REQ-4 | behavioral | Detects a STOP condition (SDA rising while SCL is high) and emits a STOP event message (event_code=0x0A) with the timestamp of the edge. |
| I2C-REQ-5 | behavioral | Detects a REPEATED_START (a START condition occurring before a STOP in an active transaction) and emits a REPEATED_START event message (event_code=0x0B). |
| I2C-REQ-10 | behavioral | For a complete write transaction (START, address byte + direction, N data bytes, STOP) the datalogger emits — in order — the START event, the address/data PAYLOAD messages, and the STOP event over `I2C_MSG_VLD` / `I2C_MSG_OUT`. Verified end-to-end via i2c_master driver + scoreboard (signal access is bundled in the cocotb VIP collector). |
| I2C-REQ-11 | behavioral | Per-datalogger reset reaches the decode core (feature Phase 2). The i2c datalogger takes its synchronous decode reset from config_control.CAPTURE_RST (= global RST OR latched ENABLE=0; CC-REQ-51), so writing ENABLE=0 flushes the decode FSM (back to I2C_DISABLED), the output-valids and the persistent accumulators (shift register, sample count, ack, repeated-start). A disable -> re-enable therefore yields a CLEAN transaction on `I2C_MSG_VLD` / `I2C_MSG_OUT` — ENABLED + START with no spurious error events from stale decode state. The lifecycle emitter and config_control stay on global RST, so the DISABLED frame is never suppressed (H.96). Impact is smaller than UART's (no calibration to flush) but uniform across the family. Verified by test_i2c_datalogger.test_capture_rst_reconfig. |
| I2C-REQ-12 | behavioral | Payload (data/address byte) frames MUST survive downstream back-pressure. The byte PAYLOAD valid (`I2C_MSG_VLD` for a C_I2C_TYPE_PAYLOAD message) is asserted once the ACK bit has been sampled and MUST be HELD asserted, with `I2C_MSG_OUT` stable, until `I2C_MSG_RDY = '1'` accepts it (the standard valid/ready handshake the START/STOP events already rely on). The decode FSM MUST NOT advance past the ACK-wait phase until the byte has been accepted. If the downstream gather/FIFO is busy on the cycle the ACK bit is sampled, the byte frame must still be delivered exactly once (no drop). Verified by test_i2c_datalogger.test_payload_backpressure_hold (feature): the address-byte payload is captured byte-exact through a true VLD&RDY handshake monitor while `I2C_MSG_RDY` is withheld across the ACK cycle. |
| I2C-REQ-13 | behavioral | STOP and REPEATED_START event frames MUST survive downstream back-pressure when they arrive while a byte PAYLOAD frame is already held. If `I2C_MSG_RDY` is withheld across the byte ACK and subsequent STOP or REPEATED_START condition, the datalogger must deliver the held payload byte exactly once, then the event exactly once, in that order, with no duplicate payload and no lost event. Verified by test_i2c_datalogger.test_payload_event_backpressure_order (feature). |
| I2C-REQ-14 | behavioral | INPUT DOMAIN: I2C_PINS may sit LOW with nothing driving them (an undriven board input with no pull resistor reads low). With the logger enabled and SCL held low, the datalogger emits exactly one STRETCH_ERROR event per C_SCL_TIMEOUT_MS (25 ms) of SCL low, returns to waiting for a START after each one, and emits no START and no byte. With both lines idle high over the same window it emits nothing after ENABLED. DE25 C3 run 1 measured the storm on silicon at 40.5/s (1 per 25 ms). Verified by test_i2c_stuck_low (scaled G_CLK_FREQ_HZ). |
| I2C-REQ-15 | behavioral | A switch of both lines from LOW to idle HIGH in one clock cycle (the EMIO mux moving the logger from an undriven header input to the internal idle-high lines) is reported as exactly one STOP_ERROR when SDA was low, and as no event when SDA was already high (only SCL rises, which is not a STOP condition). Either way the STRETCH_ERROR storm ends. Verified by test_i2c_stuck_low. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  i2c_datalogger["i2c_datalogger"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `aa2b7faa` on 2026-12-01.

- `i2c_datalogger` samples two inputs: SDA on `I2C_PINS(1)` and SCL on `I2C_PINS(0)` (i2c_datalogger.vhd:49, 170-171).
- The entity has no output to the I2C lines (i2c_datalogger.vhd:46-58).
- It emits 32-bit messages on `I2C_MSG_OUT` with a valid/ready handshake on `I2C_MSG_VLD` and `I2C_MSG_RDY` (i2c_datalogger.vhd:52, 54-55; ../../pkg_ip/datalogger/datalogger_pkg.vhd:42).
- It decodes a 7-bit address plus R/W bit, and 8-bit data bytes (i2c_datalogger.vhd:84-87).
- `I2C_ERRORS` is declared and has no assignment in the architecture (i2c_datalogger.vhd:57, 62-527).

## Theory of Operation

Condition detection:

- `scl` and `sda` are direct copies of `I2C_PINS` (i2c_datalogger.vhd:170-171).
- START is SCL high with an SDA falling edge strobe (i2c_datalogger.vhd:263).
- STOP is SCL high with an SDA rising edge strobe (i2c_datalogger.vhd:264).

Decode FSM, declared as `type t_fsm_i2c is (I2C_DISABLED, I2C_WAIT_START, I2C_CAPTURE_ADDRESS, I2C_WAIT_ACK, I2C_CAPTURE_DATA);` (i2c_datalogger.vhd:103):

- `I2C_DISABLED` moves to `I2C_WAIT_START` when the CONFIG enable bit is 1 (i2c_datalogger.vhd:190, 300-305).
- In `I2C_WAIT_START`, a START emits the START event and moves to `I2C_CAPTURE_ADDRESS` (i2c_datalogger.vhd:306-315).
- Each SCL rising edge shifts SDA into bit 0 of an 8-bit shift register, so the first bit on the bus ends in bit 7 (i2c_datalogger.vhd:317-320, 364-367).
- After 8 address samples the FSM moves to `I2C_WAIT_ACK`; bit 0 of the shift register is the R/W bit (i2c_datalogger.vhd:321-324).
- In `I2C_WAIT_ACK`, the next SCL rising edge builds the payload word with the SDA level as the ACK bit (i2c_datalogger.vhd:354-362).
- The FSM leaves `I2C_WAIT_ACK` for `I2C_CAPTURE_DATA` only after the payload is accepted (i2c_datalogger.vhd:343-353).
- After 8 data samples the FSM returns to `I2C_WAIT_ACK` (i2c_datalogger.vhd:363-371).
- `repeatedStart_r` is set by a START in `I2C_WAIT_START` and cleared while in `I2C_WAIT_START` (i2c_datalogger.vhd:307, 314).
- A START while `repeatedStart_r` is 1 emits REPEATED_START and moves to `I2C_CAPTURE_ADDRESS` (i2c_datalogger.vhd:378-383).
- The code is REP_START_ERROR instead when `ack_r` is 1 (i2c_datalogger.vhd:384-387).
- A STOP emits the STOP event and moves to `I2C_WAIT_START` (i2c_datalogger.vhd:389-393).
- The code is STOP_ERROR instead when the sample counter is not 1 (i2c_datalogger.vhd:394-398).
- SCL low for `(G_CLK_FREQ_HZ / 1000) * 25` CLK cycles emits STRETCH_ERROR and moves to `I2C_WAIT_START` (i2c_datalogger.vhd:90, 94, 401-406).
- The SCL-low counter restarts after each timeout, so STRETCH_ERROR repeats while SCL stays low (i2c_datalogger.vhd:466-477).
- A rising edge on SCL or SDA 1 or 2 CLK cycles after the previous rising edge on either line emits GLITCH_ERROR (i2c_datalogger.vhd:97, 484-499, 408-412).
- In process `pr_nsl_fsm`, when several conditions occur in one cycle, the last assignment wins: GLITCH_ERROR, then STRETCH_ERROR, then STOP, then REPEATED_START (i2c_datalogger.vhd:378-412).
- These conditions are evaluated only while the enable bit is 1 (i2c_datalogger.vhd:377).
- Enable bit 0 holds the FSM in `I2C_DISABLED` (i2c_datalogger.vhd:417-419).
- `CAPTURE_RST` from `config_control` clears the FSM, both valids, the shift register, the sample counter, `ack_r` and `repeatedStart_r` (i2c_datalogger.vhd:187, 444-452).

Message words, for `G_I2C_ID_WIDTH` = 5:

- Event word: [31:27] device ID, [26:24] `100`, [23:8] `TIMESTAMP(15 downto 0)`, [7:0] event code (i2c_datalogger.vhd:67, 81, 173, 313, 506).
- Payload word: [31:27] device ID, [26:25] `00`, [24] SDA at the ACK clock (0 = ACK), [23:8] `TIMESTAMP(15 downto 0)`, [7:0] shift register (i2c_datalogger.vhd:82, 360, 505).
- Event codes: DISABLED 0x00, ENABLED 0x03, STOP_ERROR 0x05, STRETCH_ERROR 0x06, REP_START_ERROR 0x07, GLITCH_ERROR 0x08, START 0x09, STOP 0x0A, REPEATED_START 0x0B (i2c_datalogger.vhd:72-80).

Output handshake:

- The output mux priority is lifecycle frame, then payload, then event (i2c_datalogger.vhd:504-507).
- `I2C_MSG_VLD` is the OR of the three valids (i2c_datalogger.vhd:509, 524).
- A payload or event valid clears only when `I2C_MSG_RDY` is 1 and no lifecycle frame is present (i2c_datalogger.vhd:271-297).
- The lifecycle frame valid is a one-cycle pulse that does not depend on `I2C_MSG_RDY` (../infra/datalogger_lifecycle/datalogger_lifecycle.vhd:76-82, 92).

## Architecture

- `i_config_control : entity tich.config_control` latches CONFIG and drives `CAPTURE_RST` (i2c_datalogger.vhd:176-188).
- `config_control` accepts CONFIG only when CONFIG[15:11] equals the device ID (../infra/config_control/config_control.vhd:80-83, 102-112).
- `CAPTURE_RST` is RST or the inverted enable bit (../infra/config_control/config_control.vhd:123).
- `i_lifecycle : entity tich.datalogger_lifecycle` emits ENABLED and DISABLED frames and runs on the global RST (i2c_datalogger.vhd:198-214).
- `i_scl_rising_edge`, `i_scl_falling_edge`, `i_sda_rising_edge` and `i_sda_falling_edge` are `tich.edge_detector` instances that give the edge strobes (i2c_datalogger.vhd:218-260).
- `i2c_slave.vhd` (entity `i2c_slave`) is in the directory and is not instantiated by `i2c_datalogger` (i2c_slave.vhd:34; i2c_datalogger.vhd:176-260).

## Items to confirm

- Whether the parent synchronizes `I2C_PINS` before this entity; this entity has no two-register synchronizer on these inputs.
- Whether a new event may overwrite an event that is still waiting for `I2C_MSG_RDY`; the `if configEnable = '1'` branch of process `pr_nsl_fsm` (i2c_datalogger.vhd:378-412) assigns `msgEvent_n` without checking `msgEventVld_r`.
