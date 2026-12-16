<!-- rr:fdd v1 ip=uart_datalogger -->
# uart_datalogger — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:7a1691682fdda69c -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `uart_datalogger` v0.2

## Canonical References

- **Requirements** — `requirements.yml`: UART-REQ-1 (behavioral), UART-REQ-2 (behavioral), UART-REQ-3 (behavioral), UART-REQ-4 (behavioral), UART-REQ-10 (behavioral), UART-REQ-11 (behavioral), UART-REQ-12 (behavioral), UART-REQ-13 (behavioral), … (+7 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 8 scalar port(s)
  - parameters: `G_SYSTEM_CLK_FREQ`=100000000, `G_TICK_PRESCALER`=C_TICK_PRESCALER, `G_UART_ID_WIDTH`=5, `G_UART_DEV_ID`=28, `G_TIMESTAMP_WIDTH`=16, `G_CONFIG_WIDTH`=16, `G_ERROR_WIDTH`=2, `G_ILA_EN`=1
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: `../../fifo/ip.yml`
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| UART-REQ-1 | behavioral | With CONFIG[0]=1 and a continuously-modulated UART line on UART_IN, the datalogger locks the baud rate from raw inter-edge intervals within CAL_BYTES bytes of stable traffic (dut.calibrationDone_r asserts '1'). CALIBRATION VARIETY (T2.20): the preamble MUST be BOTH enough bytes (>= CAL_BYTES; the SW self-test uses 150) AND VARIED — the detector infers baud from inter-edge-interval diversity, so a repeated constant (e.g. 0x55, uniform edges) BIASES/degenerates the estimate and may never assert calibrationDone. Drive random / high-edge-diversity bytes, not a repeated constant; a single byte never calibrates. Pair: a FLUSH tail is needed to emit the final frame (UART-REQ-13). |
| UART-REQ-2 | behavioral | Auto-detects data-bit width across the full supported range (5..9 bits) from frame-shape statistics. Proven by running the same calibration sequence across configs with G_DATA_BITS ∈ {5,6,7,8,9} and observing calibrationDone for each. |
| UART-REQ-3 | behavioral | Auto-detects parity mode (none / even / odd). Proven by running calibration across configs with each parity setting and observing calibrationDone for each. |
| UART-REQ-4 | behavioral | Auto-detects stop-bit count (1 or 2). Proven by running calibration across configs with each stop-bit setting and observing calibrationDone for each. |
| UART-REQ-10 | behavioral | Once calibrated, emits one PAYLOAD message (type=0b010) per received byte with ≤ 8 data bits. The captured byte sequence from the data bus matches the transmitted byte sequence. |
| UART-REQ-11 | behavioral | For 9-bit configurations, emits PAYLOAD_9BIT (type=0b011) for bytes where bit8=1; the host can reconstruct the 9-bit value from data[7:0] \| (type==0b011 ? 0x100 : 0). |
| UART-REQ-12 | behavioral | UART_MSG_OUT[7:0] carries the decoded byte value. Verified by comparing the captured payload sequence against the transmitted sequence (subsequence match). |
| UART-REQ-13 | behavioral | FLUSH: no trapped last byte. After the line goes idle, the LAST decoded byte of a burst MUST emit on `UART_MSG_OUT` (as a PAYLOAD frame) without any further traffic — including a burst of ONE byte, and the byte before a long gap when more traffic follows later. Mechanism: the buffer idle-timeout flush (feature) plus the synthetic idle edge regenerate the last byte's stop bit so uart_frame_gen emits it. Witnesses: test_uart_sparse_flush.single_byte_flushes and byte_gap_byte_both_flush (explicit 8N1, so calibration is out of the picture). History: this REQ first recorded the defect itself (the playback held the final frame until later edges pushed it out, and tests appended a flush tail); feature resolved it, and feature restated the REQ as the behaviour that must not regress. |
| UART-REQ-14 | behavioral | A no-parity (8N1) stream MUST NEVER be auto-detected as has-parity (so it can never emit a runtime parity_error), for ANY data; 8E1/8O1 MUST still be detected and must not spuriously error. Observable: through the FULL uart_datalogger with autoSync calibration, an 8N1 wire produces zero type-"100" status frames (no parity_error, code `C_UART_PARITY_ERROR` = 0x02, and no per-byte code-0x00 status frames from uart_frame_gen RESOLVE_PARITY) and a contiguous payload on `UART_MSG_OUT`, i.e. the latched verdict (`parityConf_r`, taken at calibration-done from the winning finder's parityMatch) stays "no parity"; an 8E1 or 8O1 wire latches has-parity and produces zero parity_error frames on clean data. Witnesses: test_uart_no_spurious_parity.no_spurious_parity_on_clean_8n1 (8N1 asserts zero status frames, zero parity_error, contiguous payload, and latched verdict bit 0 == 0) and test_uart_parity_detected.parity_detected_on_8e1_and_8o1 (8E1 and 8O1 assert parity detected in latched parityConf_r, zero parity_error, and contiguous payload). History (feature, closed): the silicon symptom (~45% of bytes flagged 0x02) was traced to the unconditioned async EMIO input, not to this logic, and was fixed by a glitch_filter at the top level; the "windowed parity voter" once planned here was never needed. |
| UART-REQ-15 | behavioral | Per-datalogger reset reachable from SW (feature). The datalogger takes its synchronous reset from config_control.CAPTURE_RST (= global RST OR latched ENABLE=0; see config_control CC-REQ-51), NOT from global RST alone. So writing ENABLE=0 for this device MUST clear ALL stale state — the calibration FSM (`calibrationDone_r` -> 0), the baud accumulator (`baudRateMin_r` -> all-1s), and flush the edge FIFO (`fifoUartEmpty` -> 1) and BRAM addresses. (feature: these are the real RTL signal names; the desc previously named non-existent `calibrationDone` / `baudRateMin`, so the coverage gate could not tie the test to them.) Re-asserting ENABLE=1 with a (possibly different) format MUST then run a FRESH calibration with no traces of the prior config. Rationale: every prior sim started from a fresh global RST and so never exercised reconfiguration; on silicon the datalogger is enabled once at boot and later switched (e.g. into autoSync), and stale calibration/FIFO/BRAM state blocked the new lock (autoSync emitted zero frames across the full baud x format sweep). Sanctioned reconfiguration procedure: ENABLE=0 (reset) then ENABLE=1 + new config. Verified by test_uart_reset_reachable.reset_reachable_from_sw (Phase B asserts the flush; Phase C asserts clean autoSync recalibration after the SW reset). |
| UART-REQ-16 | behavioral | 'Late to the party' calibration robustness (feature). A passive datalogger cannot control when bus traffic starts, so auto-calibration MUST be able to lock when ENABLE is asserted while a stream is already mid-flight: it must discard the first PARTIAL frame and synchronise to a clean idle gap (line high for > one max frame time) before measuring baud / running the stop-finder, otherwise it locks on a truncated first frame and mis-detects baud/format. INTERIM CONTRACT (self-test / HW validation, where SW owns both the EMIO driver and the datalogger): always RESET -> ENABLE the datalogger and only THEN start the traffic (enable-before-traffic), so calibration sees the stream from its first start bit. Falsifier: with the datalogger enabled mid-burst (no leading idle), assert it still recovers the payload. Planned: an idle-gap sync gate ahead of the calibration FSM. STATUS: OPEN (feature). This REQ is NOT met and has NO witness test, so coverage-map reports it "missing". Measured during feature (115200 8N1, one back-to-back stream, autoSync ENABLE written part-way into byte 10, test not landed): ENABLE 3.5 / 6.5 / 9.5 bits after the start edge calibrates and recovers the payload on `UART_MSG_OUT`; ENABLE 0.5 bit after the start edge sets `calibrationDone_r` but decodes NOTHING for the rest of the stream. The parked witness is a follow-up to feature. Openness is not recorded in a `status:` key: the schema rejects that key, and it had stopped this whole contract from loading. |
| UART-REQ-17 | characterization | Baud-precision bound from the tick prescaler (feature characterization). The timebase counts in prescaled ticks (G_TICK_PRESCALER, default 8), so the measured bit period (`baudRateMin_r`) is quantised to +/-1 tick and the error grows as ticks/bit shrinks. DATASHEET: 8N1 at 230400 and 460800 baud (>= 27 ticks/bit) MUST recover the payload on `UART_MSG_OUT` in BOTH explicit and autoSync mode. STATUS: OPEN — no witness asserts this band yet, so coverage-map reports this REQ "missing". test_uart_baud_limit.baud_limit is a characterization sweep that asserts nothing about recovery, and as written it dies at its second baud point: the first UartSource's strict line monitor stays attached and flags the next point's traffic as UART_FRAME_ERR. The per-baud split plus the band assertion is a follow-up to feature. MEASURED (characterization with that split, not landed; deepskopion f5954301, feature, one seed, 16-byte probe): explicit/autoSync recover at every point 230400..806400 (54.3..15.5 t/b) and at 1000000 (12.5 t/b); at 921600 (13.6 t/b) explicit FAILS while autoSync recovers. The ceiling is therefore non-monotonic and payload-dependent above 460.8 kbaud; do not promise more than 460.8 kbaud. (The earlier table here, FAIL from 576000 up, predates later RTL fixes and was never re-measured.) test_uart_scenarios covers the 5-8 bit x N/E/O x 1/2 format matrix at 230400. deepskopion's EMIO UART (9600) and typical captured buses (<= 115200) sit well inside. To raise the ceiling, lower G_TICK_PRESCALER (finer ticks, wider counters). |
| UART-REQ-18 | behavioral | Uniform datalogger lifecycle (feature Phase 1). The UART datalogger emits a symmetric pair of status frames via the shared datalogger_lifecycle component (SL-REQ-1..4), in the ALWAYS-ON (global RST) domain — deliberately NOT gated by dataloggerRst — so the markers survive the per-datalogger reset (H.96): exactly one ENABLED frame (event type "100", code 0x05) on the per-device ENABLE rising edge and one DISABLED frame (code 0x06) on the falling edge, for a consumer that keeps up (under back-pressure see UART-REQ-21), on `UART_MSG_OUT` (held on `UART_MSG_VLD` until `UART_MSG_RDY` takes it (UART-REQ-21),) with the standard frame layout (dev_id \| type \| timestamp \| code). The event type "100" is distinct from the UART payload types (PAYLOAD=0b010, PAYLOAD_9BIT=0b011), so a lifecycle frame never masks nor is masked by payload capture (the output mux gives the lifecycle frame top priority). Verified by test_uart_lifecycle.lifecycle_enable_disable. See the shared lifecycle contract in docs/standards/datalogger_compliance_checklist.md (§Datalogger Lifecycle). |
| UART-REQ-19 | behavioral | A failed autoSync calibration is reported (feature). When the calibration matches no format instance (calibrationFail_r = 1) the frame generator stays idle, so the data logger emits exactly one STATUS frame (event type "100", code 0x01 CALIBRATION_TIMEOUT, "no valid frames detected") on `UART_MSG_OUT`, standard layout (dev_id \| type \| timestamp \| code), and then nothing until it is re-armed. The frame is held on `UART_MSG_VLD` until `UART_MSG_RDY` takes it (one transfer under backpressure); a re-arm (dataloggerRst) clears it, so each failed calibration reports once; a calibration that locks emits none. Output priority: lifecycle frame, then this frame, then the frame generator. Verified by test_uart_calibration_fail_status (the decoder side, uart_calibration_timeout with is_error true). |
| UART-REQ-20 | behavioral | Capture-FIFO refusals are reported (feature). The edge FIFO (i_fifo_buffer) is written on every detected edge and every idle-timeout entry with no FULL gate, so it refuses a write while FULL. For each refused entry `UART_EDGE_OVF` is high for exactly one CLK, on the clock after the refusal (registered `WR_EN and FULL`); back-to-back refusals keep it high, one CLK per entry. Writes that fifo_sync drops during its RST_BUSY window (arming or disarming the logger; FULL reads 0 there) are not refusals and give no pulse. The gather sums the pulses of all UART loggers into EDGE_OVF_CNT_UART (regbank 0x012C, read-only, free-running, wraps). Verified clock by clock against the FIFO's own RAM write enable by test_edge_fifo_backlog_ds_t3_54 (edge storm after calibration; arming during a toggle), test_edge_fifo_calib_50mhz_ds_t3_54 (a dense burst during calibration at 50 MHz, a regression only) and, at 100 MHz from the capture pins to an AXI read of 0x012C on two lanes, test_edge_ovf_cnt_ds_t3_54. |
| UART-REQ-21 | behavioral | Back-pressure holds the frame (feature). Every word on `UART_MSG_OUT` (payload, status, CONFIG and lifecycle) is offered from an output register on the global reset and stays valid and unchanged until `UART_MSG_RDY` takes it; a stall of any length drops and duplicates nothing, and a disable does not withdraw a word already offered. Lifecycle frames queue in order in two entries not yet offered; they alternate, so a frame that finds both entries full forms a pair with no net effect with the second entry, and both are dropped: the delivered ENABLED/DISABLED frames still alternate and end in the logger's current state. Priority: the queued lifecycle frame, then the calibration-failure frame, then the frame generator. While the register is full and the consumer is not ready, the frame generator holds its frame and the replay of captured edges pauses on the same cycles, so the replayed line keeps its timing; the line itself is still captured: the replay FIFO takes edges until it is FULL (1018 of 1024 entries), then the edge FIFO (1024), and an edge refused while the edge FIFO is FULL is reported (UART-REQ-20). Verified by test_uart_backpressure_hold_ds_t2_103 (consumer stalls of 0 to 3137 cycles: every byte once and unchanged, no refused edge; DISABLED, CONFIG and ENABLED frames held for a consumer that is not ready; enable toggles during a stall deliver the offered word, then the queued markers in order, including the full-queue case), test_edge_fifo_backlog_ds_t3_54 case B (500 bytes with the consumer not ready: the presented frame stays unchanged, both FIFOs fill in order, each refused edge is counted, and every byte before the first refused edge arrives byte-exact) and, through the gather, test_datalogger_gather_uart_backpressure_ds_t2_103 (1700 bytes at 1 Mbaud with DOUT_REQ low for the whole burst: all delivered, no refused edge). |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  uart_datalogger["uart_datalogger"]
  uart_datalogger --> ______fifo_ip_yml["../../fifo/ip.yml"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `0adfa226` on 2026-11-26.

- `uart_datalogger` samples one input, `UART_IN` (uart_datalogger.vhd:48).
- The entity has no output to the UART line (uart_datalogger.vhd:45-70).
- It emits 32-bit messages on `UART_MSG_OUT` with `UART_MSG_VLD` and `UART_MSG_RDY` (uart_datalogger.vhd:65-67; ../../pkg_ip/datalogger/datalogger_pkg.vhd:42).
- The bit period is measured from the line edges in every mode (uart_datalogger.vhd:590-592, 923).
- With CONFIG bit 1 (`autoSync`) at 1, data bits, parity and stop bits are detected from the line (uart_datalogger.vhd:421, 714, 899-901).
- With `autoSync` at 0, data bits are CONFIG[4:2] + 5, parity enable is CONFIG[5], parity type is CONFIG[6], and the stop-bit flag is CONFIG[7] (uart_datalogger.vhd:422-425, 899-901).
- `UART_ERRORS` is driven by `error_r`, which has no assignment other than its initial value (uart_datalogger.vhd:235, 1024).

## Theory of Operation

Edge recording:

- `UART_IN` passes through one register, `uartPin_r` (uart_datalogger.vhd:403).
- `i_edge_event` strobes on both edges of `uartPin_r` (uart_datalogger.vhd:429-439).
- `relativeDistCnt_r` counts ticks of `C_PRESCALER` CLK cycles since the last edge and stops at `2**C_DIST_WIDTH - 2` (uart_datalogger.vhd:105, 453-466).
- While the enable bit is 1, each edge writes `TIMESTAMP(15 downto 0)`, the inverted `uartPin_r` level and the tick count to the edge FIFO (uart_datalogger.vhd:517, 519-532).
- Buffer FSM: `type t_fsm_analyze_uart is (DISABLED, IDLE, WRITE_BUFFER, BUFFER_END);` (uart_datalogger.vhd:157).
- In `WRITE_BUFFER`, each edge also writes the level and tick count to the dual-port RAM (uart_datalogger.vhd:585-589, 623).
- In `WRITE_BUFFER`, `baudRateMin_r` keeps the smallest edge-to-edge tick count (uart_datalogger.vhd:590-592).
- Buffering ends after 16 × `baudRateMin_r` idle ticks with the FIFO not empty, or when the FIFO holds `2**(C_FIFO_DEPTH-3) - 1` = 127 entries (uart_datalogger.vhd:601-612; ../../pkg_ip/uart/uart_pkg.vhd:63).

Calibration, `type t_fsm_calibrate_uart is (DISABLED, IDLE, DETECT_BAUDRATE, DETECT_STOP_BIT, WAIT_FOR_DETECTION, CALIBRATION_DONE);` (uart_datalogger.vhd:158):

- With `autoSync` at 0, a finished buffer goes straight to `CALIBRATION_DONE` (uart_datalogger.vhd:704-712).
- With `autoSync` at 1, `DETECT_STOP_BIT` replays the RAM through `i_uart_playback` (uart_datalogger.vhd:714-732, 817-835).
- The replay feeds five `uart_stop_finder` instances with 5 to 9 sampled bits after the start bit (uart_datalogger.vhd:842-863; uart_stop_finder.vhd:143-150; ../../pkg_ip/uart/uart_pkg.vhd:61).
- An instance matches after 7 frames with a stop bit of 1 and no refuting frame (uart_datalogger.vhd:848; uart_stop_finder.vhd:162-176, 233-235).
- After the replay drains plus two bit-times, the lowest-index matching instance is selected (uart_datalogger.vhd:133-145, 737-747).
- If no instance matches, `calibrationFail_r` is set (uart_datalogger.vhd:745).
- `CALIBRATION_DONE` sets the data-bit count to index + 5 minus the parity flag of that instance (uart_datalogger.vhd:751-762; ../../pkg_ip/uart/uart_pkg.vhd:61).
- A failed calibration emits one STATUS frame with code 0x01, held until `UART_MSG_RDY` is 1 (uart_datalogger.vhd:309, 966-984).

Decode:

- Stream FSM: `type t_fsm_uart_stream is (IDLE, WAIT_FOR_BUFFER, STREAM);` (uart_datalogger.vhd:159).
- The edge FIFO is read into `i_uart_streamer` only after `calibrationDone_r` is 1 (uart_datalogger.vhd:990-1013).
- `uart_frame_gen` runs when `calibrationDone_r` is 1 and `calibrationFail_r` is 0 (uart_datalogger.vhd:914, 987).
- Frame FSM: `type t_fsm_uart_frame_gen is (IDLE, WAIT_START, SAMPLE_START_BIT, CHECK_START, SAMPLE_BITS, WAIT_STOP, CHECK_STOP, SAMPLE_PARITY, RESOLVE_PARITY, CHECK_PARITY, GENERATE_MSG, SEND_MSG_A, SEND_MSG_B, PAUSE);` (uart_frame_gen.vhd:99).
- In `IDLE`, the CONFIG frame is held until `UART_MSG_RDY` is 1 (uart_frame_gen.vhd:231-265; uart_datalogger.vhd:922).
- `uart_baudrate_gen` ticks at half of `BR_CYCLES` in each period of `BR_CYCLES` cycles (uart_baudrate_gen.vhd:64-71, 77-81).
- A start bit sampled as 1 emits START_ERROR (uart_frame_gen.vhd:276-294).
- Data bits are stored LSB first in bits [NBITS-1:0] (uart_frame_gen.vhd:299-311).
- One parity bit is sampled when parity is enabled (uart_frame_gen.vhd:308-310, 316-323).
- One stop bit is sampled; a 0 emits STOP_ERROR (uart_frame_gen.vhd:324-344).
- PARITY_ERROR is emitted when the even/odd result of a byte differs from that of the previous byte (uart_frame_gen.vhd:345-376).
- The parity type and stop-bit inputs appear only in the CONFIG word (uart_frame_gen.vhd:171, 252).

Message words:

- Payload: [31:27] device ID, [26:24] `010`, or `011` when NBITS > 8 and bit 8 is 1, [23:8] timestamp, [7:0] data bits 7..0 (uart_frame_gen.vhd:79-80, 379-393, 465).
- The payload timestamp is the `TIMESTAMP(15 downto 0)` value stored with the start-bit edge (uart_frame_gen.vhd:271-275; uart_datalogger.vhd:517, 881).
- Status: [31:27] device ID, [26:24] `100`, [23:8] timestamp, [7:0] code (uart_frame_gen.vhd:78, 464; uart_datalogger.vhd:973-975).
- Status codes emitted: 0x01 calibration timeout, 0x02 parity error, 0x03 start error, 0x04 stop error, 0x05 enabled, 0x06 disabled (uart_frame_gen.vhd:71-74; uart_datalogger.vhd:298-299, 309).
- CONFIG: [31:27] device ID, [26:24] `001`, [3:0] NBITS, [4] parity enable, [5] parity type, [6] stop-bit flag, [7] 0, [`C_DIST_WIDTH`+3:8] `BR_CYCLES(C_DIST_WIDTH-5 downto 0)` (uart_frame_gen.vhd:81, 252, 469-470; uart_datalogger.vhd:909).

Output handshake and reset:

- `UART_MSG_OUT` and `UART_MSG_VLD` come from an output register (`outMsg_r`, `outVld_r`, global RST). Its word stays unchanged until `UART_MSG_RDY` takes it; a disable (`dataloggerRst`) does not withdraw it. It loads only when empty or being taken, by priority: the oldest queued lifecycle frame, then the calibration-failure frame, then `uart_frame_gen` (`pr_output_register`).
- Lifecycle frames (one-cycle pulses from `i_lifecycle`) wait in a two-entry queue (`lcQ0_r`, `lcQ1_r`, global RST) that the output register drains in order; the frames alternate, so a frame arriving while both entries are full is dropped together with the second (an enable/disable pair with no net effect), and the delivered frames still alternate and end in the current state (`pr_lifecycle_queue`).
- `uart_frame_gen` hands over a frame only when the output register takes it (`frameGenRdy`). Until then `msgVld_r` with `OUT_RDY` low (`holdMsg`, output `HOLD`) freezes its FSM registers, and `i_uart_streamer` takes `HOLD` on `PAUSE` and freezes the replay on the same cycles. The start detector and the baud generator are not frozen: a hold starts only in `IDLE` (CONFIG), `SEND_MSG_A` or the first `WAIT_START` cycle, where neither is in use (uart_frame_gen.vhd, comment at `holdMsg`).
- While a frame is held the line is still captured: the replay FIFO takes edges until it is FULL (1018 of 1024 entries), then the edge FIFO (1024 entries).
- `CAPTURE_RST` from `config_control` resets the FIFO, the buffer, calibration and stream FSMs, and `uart_frame_gen` (uart_datalogger.vhd:417, 546, 627-633, 797-812, 913, 1017-1020).
- `i_lifecycle` runs on the global RST (uart_datalogger.vhd:945).

## Architecture

| Instance | Entity | Role | Lines |
|---|---|---|---|
| `i_config_control` | `tich.config_control` | CONFIG latch, `CAPTURE_RST` | uart_datalogger.vhd:406-418 |
| `i_edge_event` | `tich.edge_detector` | edges of `uartPin_r` | uart_datalogger.vhd:429-439 |
| `i_timeout_dist_event` | `tich.edge_detector` | rising edge of the idle timeout | uart_datalogger.vhd:496-506 |
| `i_fifo_buffer` | `tich.fifo_sync` | edge FIFO, `G_FIFO_DEPTH` = `C_FIFO_DEPTH` | uart_datalogger.vhd:535-557 |
| `i_ram_dual_port` | `tich.ram_dual_port` | edge RAM for calibration | uart_datalogger.vhd:637-653 |
| `i_uart_playback` | `tich.uart_playback` | calibration replay | uart_datalogger.vhd:817-835 |
| `i_uart_stop_finder` (x5) | `tich.uart_stop_finder` | format match | uart_datalogger.vhd:842-863 |
| `i_uart_streamer` | `tich.uart_playback` | decode replay with timestamps | uart_datalogger.vhd:870-888 |
| `i_uart_frame_gen` | `tich.uart_frame_gen` | byte decode and message words | uart_datalogger.vhd:904-930 |
| `i_lifecycle` | `tich.datalogger_lifecycle` | ENABLED and DISABLED frames | uart_datalogger.vhd:934-950 |

- `uart_baudrate_gen` is instantiated inside `uart_frame_gen` and inside each `uart_stop_finder` (uart_frame_gen.vhd:187-198; uart_stop_finder.vhd:101-112).
- The edge FIFO stores edges, not message words; it has no connection to `UART_MSG_OUT` (uart_datalogger.vhd:548, 881-883, 956-958).

## Items to confirm

- Whether the parent synchronizes `UART_IN`; this entity has one register, `uartPin_r`, before the edge detector.
- Whether the `BUFFER_END`, `IDLE` (calibration) and `DETECT_BAUDRATE` states are reachable; they have no explicit case branch (uart_datalogger.vhd:570-615, 702-765).
