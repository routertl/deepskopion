# Telemetry Counters — Hardware Design Document

## Overview

`telemetry_counters` is a centralized instrumentation module inside
`datalogger_gather` that provides dashboard-ready performance counters for
FPGA observability. It taps existing handshake, error, and FIFO status
signals without modifying the data path.

**Spec**: `hw/rtl/datalogger/infra/telemetry_counters_spec.yml`
**Regbank**: `project_regbank.yml` (word = byte address / 4; rows below checked against it)

---

## Register Map

| Word (byte address) | Name | Type | Description |
|:-------:|------|:----:|-------------|
| 48 (`0x00C0`) | `HEARTBEAT_CNT` | RO | Free-running PL liveness counter |
| 49 (`0x00C4`) | `FIFO_OVERFLOW_CNT` | RO | Burst FIFO overflow events |
| 50 (`0x00C8`) | `FIFO_OVERFLOW_CNT_RSVD` | RO | Stream FIFO overflow events |
| 52 (`0x00D0`) | `PKT_CNT_I2C` | RO | I2C accepted messages |
| 53 (`0x00D4`) | `PKT_CNT_SPI` | RO | SPI accepted messages |
| 54 (`0x00D8`) | `PKT_CNT_UART` | RO | UART accepted messages |
| 55 (`0x00DC`) | `PKT_CNT_QSPI` | RO | QSPI accepted messages |
| 56 (`0x00E0`) | `PKT_CNT_EDGE` | RO | Edge detector events |
| 57 (`0x00E4`) | `PKT_CNT_I2S` | RO | Reserved: there is no I2S data logger |
| 60 (`0x00F0`) | `ERR_CNT_I2C` | RO | I2C protocol errors |
| 61 (`0x00F4`) | `ERR_CNT_SPI` | RO | SPI protocol errors |
| 62 (`0x00F8`) | `ERR_CNT_UART` | RO | UART frame/parity errors |
| 63 (`0x00FC`) | `ERR_CNT_QSPI` | RO | QSPI protocol errors |
| 64 (`0x0100`) | `ERR_CNT_EDGE` | RO | Edge detector errors |
| 68 (`0x0110`) | `ARB_GRANT_CNT` | RO | Burst arbiter total grants |
| 69 (`0x0114`) | `ARB_GRANT_CNT_RSVD` | RO | Stream arbiter total grants |
| 72 (`0x0120`) | `DROP_CNT_I2C` | RO | I2C dropped (VLD && !RDY) |
| 73 (`0x0124`) | `DROP_CNT_SPI` | RO | SPI dropped |
| 74 (`0x0128`) | `DROP_CNT_UART` | RO | UART dropped |
| 75 (`0x012C`) | `EDGE_OVF_CNT_UART` | RO | UART capture-FIFO entries refused while FULL: edges and idle-timeout entries, summed over the UART lanes; not frames, not arbiter drops |
| 76 (`0x0130`) | `FIFO_HIGH_WATERMARK` | RO | Peak burst FIFO occupancy |
| 77 (`0x0134`) | `FIFO_HIGH_WATERMARK_RSVD` | RO | Peak stream FIFO occupancy |
| 80 (`0x0140`) | `TELEMETRY_CTRL` | RW | `[0]` = write-1 to clear all counters (intended; not wired to the per-protocol counters today, see Atomic Snapshot) |
| 81 (`0x0144`) | `TELEMETRY_SNAPSHOT_TRIGGER` | RW | `[0]` = write-1 to snapshot (intended; not wired to the per-protocol counters today) |
| 92 (`0x0170`) | `EMIT_VALID_CNT` | RO | (`0x0170`) loss-frame probe — clk_sys cycles `error_event_emitter` holds a pending in-band loss frame (>0 ⇒ emitter latched) |
| 93 (`0x0174`) | `EMIT_DONE_CNT` | RO | (`0x0174`) loss-frame probe — emitter→framer handshakes (loss frame accepted; pairs with EMIT_VALID_CNT to localise where a loss frame stalls) |

> The `RING_*` ring-locator block (`0x0150`–`0x016C`) sits between
> `TELEMETRY_SNAPSHOT_TRIGGER` (`0x0144`) and the probes above; see
> `project_regbank.yml` for the authoritative full map.

---

## Architecture

```
                        datalogger_gather
┌──────────────────────────────────────────────────────────────────┐
│                                                                  │
│  ┌──────────┐  VLD/RDY  ┌───────────────────┐  PKT_CNTs        │
│  │ I2C (×4) │──────────→│                   │──────────→ Regbank│
│  │ SPI (×4) │──────────→│  telemetry_       │  ERR_CNTs         │
│  │ UART(×6) │──────────→│  counters         │──────────→ Regbank│
│  │ QSPI(×1) │──────────→│                   │  DROP_CNTs        │
│  │ Edge(×5) │──────────→│  (taps signals,   │──────────→ Regbank│
│  │          │           │   no data path    │  OVERFLOW_CNTs    │
│  └──────────┘  ERRORS   │   modification)   │──────────→ Regbank│
│       │        ────────→│                   │  HEARTBEAT        │
│       │                 │   FIFO_FULL ──────│──────────→ Regbank│
│       │                 │   FIFO_CNT  ──────│  WATERMARKS       │
│  ┌────▼─────┐           │                   │──────────→ Regbank│
│  │ Arbiters │──GRANT───→│                   │                   │
│  │ (2-layer)│           └───────────────────┘                   │
│  └──────────┘                    ▲  ▲                           │
│                           RESET──┘  └──SNAPSHOT (from regbank)  │
└──────────────────────────────────────────────────────────────────┘
```

---

## Counter Behavior

### Saturating Counters

All counters are 32-bit saturating (cap at `0xFFFF_FFFF`). This avoids
wrap-around ambiguity during extended operation.

> **Shipping gather.** The per-protocol `PKT_CNT_*`, `ERR_CNT_*`, `DROP_CNT_*` and `EDGE_OVF_CNT_UART`
> counters of the generated `datalogger_gather` are 32-bit, free-running and **wrap**; read deltas mod 2^32.
> `EDGE_OVF_CNT_UART` can grow by one per UART lane per clock: 5 lanes at 100 MHz wrap in about 8.6 s, so poll
> faster than that. `EDGE_OVF_CNT_UART` counts refused capture-FIFO **entries** (a write the FIFO refused while
> FULL, one per entry, not a `FIFO_FULL` rising edge); writes refused during the FIFO's reset window are not
> counted.

### Counting Rules

| Counter Type | Signal | Trigger |
|-----------|--------|---------|
| Packet count | `VLD && RDY` | Rising edge (accepted message) |
| Drop count | `VLD && !RDY` | Rising edge (backpressure loss) |
| Error count | `OR-reduce(ERRORS)` | Rising edge (any error bit) |
| Overflow count | `FIFO_FULL` | Rising edge (0→1 transition only) |
| Watermark | `FIFO_CNT` | Continuous max (if cnt > watermark) |
| Heartbeat | — | Increments every clock cycle |

### Atomic Snapshot

> **Not wired today.** `TELEMETRY_SNAPSHOT_TRIGGER` and `TELEMETRY_CTRL` exist in the regbank but no RTL
> reaches the per-protocol counters with them: they are never latched or cleared by software. Only the system
> reset clears them. The text below describes the intended design.

Intended design: writing 1 to `TELEMETRY_SNAPSHOT_TRIGGER` (word 81, `0x0144`) latches all live
counters into shadow registers in a single clock cycle. Subsequent reads
return consistent shadow values. This prevents counter skew when the PS
reads 23 registers sequentially over AXI-Lite.

### Reset

- **Hardware reset** (`RST`): Clears all counters including heartbeat
- **Software reset** (`TELEMETRY_CTRL[0]`), intended design: clears the counters in the table above. Not wired to the per-protocol
  counters today (see the note under Atomic Snapshot); only the hardware reset clears them.
  Heartbeat continues running. Self-clearing bit.

---

## Resource Estimate

| Resource | Count | Notes |
|----------|------:|-------|
| FFs (live counters) | 736 | 23 × 32-bit |
| FFs (shadow bank) | 736 | 23 × 32-bit |
| FFs (edge detectors) | ~15 | One per counted signal |
| **Total FFs** | **~1,490** | <1% of Zynq-7020 |
| LUTs | ~200 | Saturating adders + comparators |
| BRAM | 0 | — |
| Critical path impact | None | Registered increments only |

---

## Integration Checklist

- [ ] Create `hw/rtl/datalogger/infra/telemetry_counters.vhd`
- [ ] Wire Edge Detector `ED_ERRORS` (currently `open` in legacy gather)
- [ ] Instantiate inside both `datalogger_gather.vhd` variants
- [ ] Connect FIFO occupancy count signals to module inputs
- [ ] Map outputs to regbank addresses 48–70
- [ ] Regenerate `system_regbank_pkg.vhd` from updated schema
- [ ] Add cocotb test for counter increment and snapshot behavior
- [ ] Verify counter reset clears all telemetry registers
- [ ] Run regression to confirm zero data path impact
