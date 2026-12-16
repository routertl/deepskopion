<!-- rr:fdd v1 ip=sw_stream_testbench -->
<!-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# sw_stream_testbench — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:3d91dee56dff33f7 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `sw_stream_testbench` v0.1

## Canonical References

- **Requirements** — `requirements.yml`: PS-LOOP-REQ-1 (behavioral), PS-LOOP-REQ-2 (behavioral), PS-LOOP-REQ-3 (behavioral), PS-LOOP-REQ-4 (behavioral), PS-LOOP-REQ-5 (behavioral), PS-LOOP-REQ-6 (behavioral), PS-LOOP-REQ-7 (behavioral), PS-LOOP-REQ-8 (behavioral), … (+1 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - none declared
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — no `ip.yml`: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| PS-LOOP-REQ-1 | behavioral | The identity slots (GIT_HASH, SYSTEM_VERSION, BUILD_DATE, REGBANK_VERSION) are readable from /dev/mem and all non-zero. Detects: AXI-Lite path silently dropping reads, regbank not synthesised, BD address map misconfigured. |
| PS-LOOP-REQ-2 | behavioral | Streaming-ROM read protocol works: REGBANK_NUM_WORDS returns N>0, and N successive reads of REGBANK_DATA return the same byte sequence as the `regbank_schema.hex` on disk. Detects: ROM init mismatch (stale .hex baked in), pointer drift, BD readback sequencing bugs. |
| PS-LOOP-REQ-3 | behavioral | Ring locator slots match the design generics: RING_BASE_LOW = 0x10000000, RING_BASE_HIGH = 0, RING_BYTES = 0x10000000 (256 MB). Detects: deepskopion_top G_DDR_BASE_ADDR / G_DDR_WIN_WIDTH drift, ring locator wiring broken in telemetry_in. |
| PS-LOOP-REQ-4 | behavioral | DATALOGGER_CONFIG round-trip: write 0x1234, read back 0x1234. Detects: AXI-Lite write path broken, register storage not landing. |
| PS-LOOP-REQ-5 | behavioral | With EMIO_MUX_SEL.bit1=1, a UART round-trip on the EMIO UART0 tty (base 0xE0000000, resolved with emio_uart_dev()) at 9600 8N1 produces `uart_byte` events on wave_events_v1 matching the transmitted payload, datalogger_id == UART #12, within a bounded latency. PRECONDITIONS (the gateware requires them; the old "write byte 0x55" single-byte form is UNSATISFIABLE): (1) a CALIBRATION PREAMBLE of ~150 RANDOM bytes precedes the payload — the uart_datalogger auto-cal needs varied inter-edge timing and a constant pattern (0x55) biases it (UART-REQ-1); (2) a short FLUSH burst follows the payload — the playback FIFO holds the final frame until more bytes arrive ('last byte not flushed', UART-REQ- 13). Ring-read reliability is governed by PS-LOOP-REQ-9. End-to- end: PS → EMIO → capture_pin[36] → uart_datalogger → zs_msg → daemon. |
| PS-LOOP-REQ-6 | behavioral | With EMIO_MUX_SEL.bit0=1 and I2C_INJ_CONTROL pre-configured for address 0x50 + enable, an `ioctl(I2C_SLAVE, 0x50)` + read(N) on /dev/i2c-0 — preceded by N pushes into I2C_INJ_DATAIN — produces an `i2c_frame` event with body.payload_hex matching the pushed bytes. Datalogger_id matches I2C #4. |
| PS-LOOP-REQ-7 | behavioral | With EMIO_MUX_SEL.bit2=1 and SPI_INJ_CONTROL.enable=1, a full- duplex transfer on /dev/spidev0.0 of N dummy MOSI bytes — preceded by N pushes into SPI_INJ_DATAIN — returns those N response bytes on MISO AND produces a `qspi_xact` event on wave_events_v1 with the payload. Datalogger_id matches SPI #8. |
| PS-LOOP-REQ-8 | behavioral | Negative gate: with EMIO_MUX_SEL=0 (mux disengaged), identical master traffic (UART byte, I2C read, SPI transfer) does NOT produce events on the EMIO-mux'd datalogger slots. The external PMOD slot (I2C #5 / UART #13) stays externally driven and may emit events from environmental noise — only assert ABSENCE on the mux'd slots, not on the always-external siblings. |
| PS-LOOP-REQ-9 | behavioral | DDR-RING-READ RELIABILITY — governs the RingOracle used by REQ-5/6/7. The PS reader MUST: (a) walk the ring only up to the DMA COMMIT pointer, NOT RING_WRITE_PTR — the latter is an ENQUEUE counter (+6/frame at framerOutValid) that LEADS the actual DMA commit by up to the FIFO depth, so reading it walks regions the DMA has not yet written; this requires exposing ddr_stream_axi's commit / write-idle CSR (ddr_csr_o, currently left `open` in deepskopion_top). And (b) read CACHE-COHERENTLY — /dev/mem mmap of DDR is cached on the APU while HP0 DMA writes are cache-incoherent, so a stale or re-read region returns old/zero data. FALSIFIER: drive exactly N frames, then assert the oracle recovers exactly N within a bounded latency using the commit pointer + a fresh/invalidated read. Reading the enqueue pointer or a cached mmap yields FALSE NEGATIVES — this drove the entire misdiagnosis. Until REQ-9 holds, REQ-5/6/7 verdicts are unreliable regardless of gateware correctness. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  sw_stream_testbench["sw_stream_testbench"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `a619c8fe` on 2026-12-04.

`sw_stream_testbench` (v0.1, Python package `sw.stream.testbench`) verifies the DeepSkopion capture pipeline end to end: bus traffic, datalogger, `zs_msg` framer, DDR ring, stream daemon and a `wave_stream_v1` consumer.

It has two parts:

| Part | Runs on | Judges |
|---|---|---|
| Self-test (`run_self_test.py`, `scenarios.py`) | the booted board | one scenario per requirement PS-LOOP-REQ-1 to PS-LOOP-REQ-9: regbank access, then bus traffic read back from the DDR ring |
| Capture judges (`capture_correctness.py`, `de_c0_live_witness.py`, `edge4_live_verdict.py`, `routewave_crosscheck.py` and others) | host, or board-free | decoded payloads on the daemon's wire against fixed expected values and against the `wave_stream_v1` contract |

Board-side drivers generate the traffic: Linux UART, I2C and SPI masters routed into the dataloggers through `EMIO_MUX_SEL`, or the fabric stimulus generator armed through regbank writes.

## Theory of Operation

### Self-test orchestration

`run_self_test.run_all()` (`run_self_test.py:62`) runs on the board as `python3 -m sw.stream.testbench.run_self_test`.

| Step | Action | On failure |
|---|---|---|
| 1 | Open `SelfTestBench`: regbank, UART, I2C and SPI | exit 2 |
| 2 | Compare the regbank `CONTRACT_ABI_VER` slot with `provenance.CONTRACT_ABI_VER` (0x00020000) | mismatch: write an `ERROR` verdict, exit 2; slot not versioned: warn and continue |
| 3 | Build the ring oracle from the regbank ring locator | layer-1 scenarios report `SKIP` |
| 4 | Run every scenario in registration order (`run_self_test.py:129-143`) | an exception becomes `FAIL` with the traceback in `got` |
| 5 | Write the verdict JSON and print one line per scenario | — |

| Exit code | Meaning |
|---|---|
| 0 | every scenario `PASS` (no `FAIL`, no `SKIP`; `run_self_test.py:205-207`) |
| 1 | at least one `FAIL` or `SKIP` |
| 2 | harness error: `SelfTestBench` open failed or ABI mismatch |

Verdict JSON, written under `/tmp/self_test/`:

| Key | Content |
|---|---|
| `started_at`, `finished_at`, `duration_s` | run timing (UTC) |
| `provenance` | bitstream identity, deploy stamp, testbench git revision, clock trust flag |
| `abi` | `state` (`match`, `mismatch`, `unversioned`), `hw`, `expected`, `detail` |
| `summary` | counts of `PASS`, `FAIL`, `SKIP` |
| `scenarios` | per scenario: `req_id`, `name`, `layer`, `status`, `detail`, `duration_s`, `expected`, `got` |

The file name is the UTC start time. When the system clock is not trustworthy (no RTC), `provenance.verdict_filename()` returns `nortc-<seq>-up<monotonic_ns>.json`, where `<seq>` is one above the highest existing sequence in the directory. `read_deploy_stamp()` reads the first parseable file of `/etc/deepskopion-build.json`, `/boot/deploy.json`, `/run/media/mmcblk0p1/deploy.json`, `/mnt/deploy.json` (`provenance.py:59-64`, `:145-151`).

### Scenarios

Layer 0 needs only the regbank. Layer 1 drives a bus and reads the result back from the DDR ring through `RingOracle` (`scenarios.py:103-571`).

| Requirement | Scenario | Layer | Stimulus | Pass condition |
|---|---|---|---|---|
| PS-LOOP-REQ-1 | `regbank_identity_nonzero` | 0 | read `GIT_HASH`, `SYSTEM_VERSION`, `BUILD_DATE`, `REGBANK_VERSION` | all four non-zero |
| PS-LOOP-REQ-2 | `regbank_rom_drains` | 0 | drain the regbank ROM | word count above 0 and not all bytes zero |
| PS-LOOP-REQ-3 | `ring_locator_matches_design` | 0 | read the ring locator | base low 0x10000000, base high 0, size 0x10000000 |
| PS-LOOP-REQ-4 | `datalogger_config_round_trip` | 0 | write `DATALOGGER_CONFIG` = 0x1234 | low 16 bits read back as 0x1234 |
| PS-LOOP-REQ-5 | `uart_emio_round_trip` | 1 | UART datalogger 12 enabled for explicit 8N1 with auto-sync off (`extra=6`); 150 calibration bytes, all 0x58 (a new `Random(0xC0FFEE)` is built for each byte, `scenarios.py:249`); 32-byte ASCII payload; flush `00 FF 00 FF` | the payload appears contiguous in the low bytes of the datalogger-12 frames |
| PS-LOOP-REQ-6 | `i2c_emio_round_trip` | 1 | I2C responder loaded with `DE AD BE EF` at address 0x50; 4-byte read | the master reads `DE AD BE EF`; datalogger-4 data frames contain `A1 DE AD BE EF` in order |
| PS-LOOP-REQ-7 | `spi_emio_round_trip` | 1 | SPI responder loaded with `12 34 56 78`; 4-byte full-duplex transfer | the master reads `12 34 56 78`; datalogger-8 MISO frames contain the same bytes |
| PS-LOOP-REQ-8 | `emio_mux_off_silences_loop` | 1 | `EMIO_MUX_SEL` = 0; UART byte 0x55 | no frame from datalogger 12 within 0.1 s |
| PS-LOOP-REQ-9 | `ring_oracle_exact_committed_burst` | 1 | SPI responder loaded with `6D A5 C3`; 3-byte transfer | 8 frames in total from datalogger 8, and the MISO frames and the master read both equal `6D A5 C3` (`scenarios.py:542-558`); the other frame types are not checked (expected: CS down, 3 MOSI, CS up) |

Datalogger slots behind `EMIO_MUX_SEL` (`scenarios.py:12-17`, `emio_inject.py:52-66`):

| `EMIO_MUX_SEL` bit | Bus | Datalogger ID |
|---|---|---|
| 0 | I2C | 4 |
| 1 | UART | 12 |
| 2 | SPI | 8 |
| 3 | SPI signal set (SCLK, MOSI, MISO, CS) into the four edge dataloggers | see Items to confirm |
| 4 | I2C SCL and SDA into edge dataloggers 1 and 2 | edge 1, 2 |

### Ring oracle

`RingOracle` (`ring_oracle.py:57-211`) reads the capture ring directly, without the daemon's decoders.

| Method | Function |
|---|---|
| `commit_offset()` | `RING_COMMIT_PTR` modulo the ring size: the byte offset up to which the DMA has written to DRAM |
| `write_idle()` | `DDR_RESET_STATUS` bit 2: DMA write side idle |
| `snapshot()` | latches the commit offset before a stimulus |
| `collect_new_frames(min_count, timeout_s, ...)` | walks from the snapshot to the current commit offset, parses `zs_msg` headers, resyncs by 4 bytes on a bad magic, keeps a partial frame for the next pass, advances `RING_READ_PTR`; raises `TimeoutError` below `min_count` |
| `advance_read(offset)` | writes `RING_READ_PTR` so the DMA can reuse the consumed space |

Reads go through `RealDdrMmap`, which maps the region again per read (`ring_oracle.py:138`). Walking to the commit pointer and not to `RING_WRITE_PTR` is required by PS-LOOP-REQ-9.

### Bus access library

`emio_inject.py` wraps the regbank and the Linux bus devices:

| Class | Device | Defaults |
|---|---|---|
| `RegbankExt` | regbank via `MmioRegbank` | `EMIO_MUX_SEL`, `DATALOGGER_CONFIG`, I2C and SPI responder FIFOs, stimulus-generator release |
| `UART` | tty of the PS UART at base 0xE0000000, found through `/sys/class/tty` (`emio_uart_dev()`) | 9600 baud, 8N1, no flow control |
| `I2CMaster` | `smbus2.SMBus(0)` | bus 0; refuses a transfer while `STIM_I2C_CONTROL` bit 0 holds the legs |
| `SPIMaster` | `spidev` | bus 1, chip select 0, 1 MHz, mode 0 |
| `SelfTestBench` | all four | opened together |

`DATALOGGER_CONFIG` is a 16-bit broadcast word: [15:11] device ID, [10:0] device configuration, bit 0 of that slice enables the datalogger (`emio_inject.py:57-66`). The UART datalogger is enabled with `extra=6` (configuration 0x600D, explicit 8N1) by the UART scenarios.

### Capture-correctness oracle (board-free)

`capture_correctness.py` checks that a known stimulus decodes to an exact payload on the daemon's wire and that the wire conforms to the `wave_stream_v1` contract. Chain: `zs_msg` frames built in a `FakeDdrMmap` ring, the production `DdrRingDataSource` and decoders, `serve_one` over an `AF_UNIX` socket, then the expected payload is read back from the captured `ANNOTATIONS` / `EDGE_EVENTS` frames and the session is judged by the contract's `check_session()`.

| Case | Protocol | Channel | Expected decoded payload |
|---|---|---|---|
| `uart_marker` | UART | 100 | `A3 5C 71 0E FF 42`, then `00 FF 00 FF` |
| `i2c_write` | I2C | 101 | start, (0xA0, ACK), (0xAB, ACK), (0xCD, ACK), (0x3E, ACK), stop |
| `spi_mosi` | SPI | 102 | `DE AD BE EF` |
| `edge_scl` | edge | 1 | (10 000 ns, 1), (10 200 ns, 0), (10 520 ns, 1), (10 800 ns, 0) |

Source: `capture_correctness.py:136-141`, `:361-365`, `:476-489`; edge and I2C constants from `sw/stream/stimulus_contract.py`. Exit code: 0 every case `PASS`, 1 any non-`PASS` case or no case, 2 harness error (`capture_correctness.py:692`, `:727-733`).

A live edge observation has no absolute epoch, and the arm-write time is not observable in the datalogger timebase. `compare_edge_arm_anchored()` therefore locates the vector start as the last inter-transition gap of at least `EDGE_ARM_DELAY_NS`, then requires exactly the expected number of transitions after it, the expected levels in order, and the expected inter-transition deltas to the nanosecond. The board-free oracle compares the absolute timestamps exactly (`capture_correctness.py`, `compare_edge_arm_anchored` docstring).

### Live capture and judges

A live capture is driven in three steps:

1. The board generates traffic: `de_c0_production_armer.py` arms the fabric stimulus generator with regbank writes while the daemon keeps running, or `live_capture_client --stim` asks the daemon to arm it after the live boundary.
2. `live_capture_client.py` on the host connects to the daemon over TCP (default port 7475), receives `HELO`, answers `HELO_OK`, and records every frame until `--duration` seconds pass or the daemon sends `EOF` (`live_capture_client.py:110-119`). With `--live-only` it keeps only the frames after the first `TAG_SYNC`, which ends the replayed backfill. When no `TAG_SYNC` arrives it keeps every frame and discards none, and the JSON is still labelled `live_only` (`live_capture_client.py:59-64`, `:165-170`), so the flag alone does not show that backfill was excluded. Output: `{helo, captured}` JSON.
3. A judge reads that JSON.

| Judge | Input | Checks | Verdicts |
|---|---|---|---|
| `de_c0_live_witness.py` | one capture per protocol | exact payload through the `capture_correctness` extractors; `check_session()` accepts the rebuilt session; the RouteWave CLI `stream-conformance` verdict and channel/kind counts | `PASS`, `FAIL`, `BLOCKED` (no RouteWave checker given); exit 0 only when every case passes (`de_c0_live_witness.py:288`) |
| `can_live_capture_check.py` | capture of channels 105 and 106 | per-byte CAN token sequence and reassembled frame equal the baseline parsed from the CAN datalogger simulation test (ID 0x123, data `AB CD`); optional RouteWave cross-check | exit status |
| `edge4_live_verdict.py` | `stimulus.json`, RouteWave `routewave.vcd` export, `wire.json` | four edge channels against SPI transfers rebuilt from the generator and responder RTL; only each transfer's CS fall time is taken from the capture (`edge4_live_verdict.py:14-18`, `:316-322`) | per-check table |
| `edge_wire_identity_verdict.py` | `wire.json`, `stimulus.json` | one readback word (S = 1) per armed edge logger with the real idle level; lifecycle markers sent as `edge_lifecycle` annotations; `ERR_CNT_EDGE` unchanged | per-check table |
| `routewave_crosscheck.py` | RouteWave stream summary JSON, and a `.rec`, `.wire` or capture oracle | per-channel edge and readback counts, first and last edge times, before and after SYNC; clock inputs must agree | `PASS` (exit 0), `FAIL` with one line per difference (exit 1), or refusal (exit 2) |

`routewave_crosscheck.py` places each wire edge word by the `wave_stream_v1` rule: the 16-bit `ts_us` goes in the 65.536 ms window nearest the frame `anchor_ns`, and the 8-bit `ext` adds clock cycles. The time tolerance is one clock cycle (rounded up) for a `.rec` oracle and 0 for `wire` and `capture`.

### Board-side drivers and diagnostics

| Module | Function |
|---|---|
| `de_c0_live_stimulus_driver.py` | arms the stimulus generator for one protocol and decodes the ring directly; the daemon must be stopped first |
| `de_c0_production_armer.py` | arms the stimulus generator through the regbank only (writes, plus one read of `EMIO_MUX_SEL`, `sw/stream/stimulus_armer.py:79-85`) and never reads the DDR ring; CSR base from `DS_MMIO_BASE`, else `ds_mmio_base=` on the kernel command line, else the DE25 default |
| `de_c0_stimulus_contract.py` | re-exports the production stimulus constants from `sw.stream.stimulus_contract` |
| `edge4_live_stimulus.py` | drives the four edge dataloggers from the generator SPI master and the SPI responder; `sparse` phase with `STIM_SPI_CLK_DIV` = 25 000 000, `dense` phase with 200 and 600 transfers 1 ms apart |
| `capture_drive.py` | loops UART, I2C and SPI traffic for the daemon to capture |
| `capture_session.py` | drives one UART, I2C and SPI burst and decodes the ring directly |
| `demo_config1_drive.py` | sustained per-protocol traffic for a live viewer demonstration (`mixed` or `uart-only`) |
| `ds_datalogger_health.py` | timed soak of the UART, I2C and SPI dataloggers; reports ring health (commit and read pointers, FIFO overflow, drop counters) and ID health |
| `jtag_capture_check.py` | decodes JTAG-domain frames from the ring |
| `uart_autosync_test.py`, `uart_baud_sweep_hw.py`, `uart_capture_for_replay.py`, `uart_edge_crosscheck.py` | UART datalogger diagnostics: auto-sync configuration, baud sweep, raw-line capture for simulation replay, UART decode against edge ground truth |
| CAN ground-truth capture script | captures the edge datalogger and the CAN burst datalogger for one known CAN-FD frame and writes both as JSON |

Modules that read the ring directly race the daemon for the ring read pointer; their docstrings require the daemon to be stopped or paused. The armers and traffic drivers access only the regbank and the bus devices and do not read the DDR ring, so the daemon keeps running (`de_c0_production_armer.py:5-12`, `edge4_live_stimulus.py:38-39`, `capture_drive.py:4`).

## Architecture

```
            board                                         host
 ┌────────────────────────────────────┐        ┌──────────────────────────────┐
 │ emio_inject (regbank, UART,        │        │ live_capture_client          │
 │   I2C, SPI)                        │  TCP   │   -> {helo, captured} JSON   │
 │ scenarios + run_self_test          │ ─────► │ de_c0_live_witness           │
 │   -> RingOracle -> verdict JSON    │        │ can_live_capture_check       │
 │ armers / drivers -> stimulus       │        │ edge4_live_verdict           │
 │ stream daemon (outside package)    │        │ edge_wire_identity_verdict   │
 └────────────────────────────────────┘        │ routewave_crosscheck         │
                                               └──────────────────────────────┘
 board-free: capture_correctness (FakeDdrMmap -> real decode -> real socket -> contract check)
```

| Layer | Modules | Depends on |
|---|---|---|
| Device access | `emio_inject.py` | `sw.stream.regbank`, `pyserial`, `smbus2`, `spidev` |
| Ring reading | `ring_oracle.py` | `sw.stream.ddr_mmap`, `sw.stream.zs_msg` |
| Self-test | `scenarios.py`, `run_self_test.py`, `provenance.py` | device access, ring reading |
| Wire oracle | `capture_correctness.py` | `sw.stream` data source, decoders, server; `contracts/wave_stream_v1` |
| Live capture and judges | `live_capture_client.py`, `de_c0_live_witness.py`, `can_live_capture_check.py`, `edge4_live_verdict.py`, `edge_wire_identity_verdict.py`, `routewave_crosscheck.py` | wire oracle extractors, `sw.stream.protocol`, RouteWave CLI (optional) |
| Drivers and diagnostics | remaining modules | device access, ring reading, `sw.stream.stimulus_armer` |

`de_c0_live_witness.py` reuses the board-free payload extractors (`capture_correctness._extract_*`, `de_c0_live_witness.py:74`, `:225`). It applies the same comparison to every case except the edge timeline, which it checks arm-anchored as described above (`de_c0_live_witness.py:226-232`). The other judges do not use these extractors. The production stimulus constants and arm sequences live in `sw.stream` (`stimulus_contract`, `stimulus_armer`) and are re-exported here.

`run_self_test.py` runs every registered scenario and counts the results (`run_self_test.py:129-150`); it does not compare scenario IDs with `requirements.yml`, so a missing scenario does not turn a run red. The registry is checked by `sw/stream/tests/test_run_self_test.py:39-42`, which asserts that the scenario IDs are exactly PS-LOOP-REQ-1 to PS-LOOP-REQ-9 (a fixed set, not read from `requirements.yml`). `rr sim coverage-map` does not apply to these requirements (`requirements.yml:3-7`).

## Items to confirm

- PS-LOOP-REQ-5 describes a varied calibration preamble; `uart_emio_round_trip` sends one repeated byte (0x58) with auto-sync off, so the scenario does not exercise the varied auto-calibration case.

- PS-LOOP-REQ-2 requires the drained ROM to equal `regbank_schema.hex` on disk; `regbank_rom_drains` checks only a non-zero word count and non-zero content (`scenarios.py:120-135`).
- PS-LOOP-REQ-7 names `/dev/spidev0.0`; `SPIMaster` defaults to bus 1, chip select 0 (`/dev/spidev1.0`), with a comment that the kernel numbers the QSPI controller as bus 0.
- PS-LOOP-REQ-3 expects ring base 0x10000000, which matches the Zynq design. On the DE25 image the ring is at 0xA0000000 (`sw/linux/de25/system_memory_map.yml`), so this scenario as written applies to the Zynq target.
- `__init__.py` states the package ships in the rootfs at `/usr/local/share/deepskopion/testbench/`. The DE25 image build excludes `testbench` from the staged `sw/stream` tree, and `uart_edge_crosscheck.py` gives the path `/usr/local/share/deepskopion/sw/stream/testbench/`. Which images ship the package, and at which path, is not settled by the sources.
- `requirements.yml:4` refers to a `scenarios/` directory; the scenarios are in the single module `scenarios.py`.
- The `RingOracle` class docstring describes `RING_WRITE_PTR` as the producer cursor; the code uses `RING_COMMIT_PTR`.
- PS-LOOP-REQ-8 covers UART, I2C and SPI traffic; `emio_mux_off_silences_loop` drives only one UART byte and checks only datalogger 12 (`scenarios.py:478-504`).
- `EMIO_MUX_SEL` bit 3 mapping: `emio_inject.set_emio_mux()` names edge dataloggers 1 to 4 (CS on 4); `edge4_live_stimulus.py` names IDs 1, 2, 3 and 6 (CS on 6).
