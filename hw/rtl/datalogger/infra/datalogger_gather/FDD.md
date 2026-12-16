<!-- rr:fdd v1 ip=datalogger_gather -->
# datalogger_gather — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:f1d8321ffc32c428 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `datalogger_gather` v1.0

## Canonical References

- **Requirements** — `requirements.yml`: SGA-REQ-1 (behavioral), SGA-REQ-2 (behavioral), SGA-REQ-3 (behavioral), SGA-REQ-4 (behavioral), SGA-REQ-5 (behavioral), SGA-REQ-6 (behavioral), SGA-REQ-7 (behavioral), SGA-REQ-8 (behavioral), … (+6 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 14 scalar port(s)
  - parameters: `G_SYS_CLK`=100000000
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| SGA-REQ-1 | behavioral | Each GEN_<PROTO>_BLOCK is instantiated only when C_<PROTO>_DATALOGGERS > 0. With C_NUM_ARB_INPUTS == 0 (no active burst-tier protocols), the top-level burst arbiter is also generate-gated. This codifies the feature defence pattern — null-range generics into the arbiter must never reach Vivado's elaborator. |
| SGA-REQ-2 | behavioral | Under RST='1' (active-high), DOUT_VALID stays low; all PROTO_COUNTERS slots read zero; FIFO_CSR.fifoStatus reports empty/non-full. After RST drops with CAPTURE_PINS at bus-idle levels (all-high for I2C/UART/SPI, all-zero for EDGE), no spurious DOUT_VALID pulses fire. |
| SGA-REQ-3 | behavioral | Drive one protocol's `CAPTURE_PINS` with a known traffic pattern that produces N protocol-level events. Assert exactly N `DOUT_VALID` handshakes appear, in arrival order, and the per-protocol device_id field in the message payload (`DOUT_PAYLOAD` bits [31:27]) matches the driven instance. Cross-check `DOUT_DATALOGGER_ID` carries the same value for tagged-tuple consistency (feature). feature: `test_datalogger_gather_i2c.py` realises this at the PROTOCOL layer — a real I2C master (`I2cMasterDriver`) + `i2c_slave` BFM drive an actual write transaction onto the I2C0 pins; the gather routes START + addr/data bytes + STOP to `DOUT_DATALOGGER_ID=4`, recovered byte-exact via `vip.datalogger.i2c.I2cMsgDecoder`. (Prior SGA-REQ-3 coverage drove EDGE synthetic edges only; I2C decode through the gather was untested.) feature: `test_datalogger_gather_uart.py` does the same for UART — a real `UartSource` serial burst on the UART0 pin auto-baud-calibrates and routes byte-exact to `DOUT_DATALOGGER_ID=12` (passive monitor, no slave). feature: `test_datalogger_gather_spi.py` does the same for SPI — a real `SpiMaster` BFM transaction on the SPI0 pins routes the MOSI octets byte-exact to `DOUT_DATALOGGER_ID=8` (qspi_datalogger 2-wire mode). feature (final arm): `test_datalogger_gather_edge.py` lifts this to the MULTI-SOURCE case the single-instance protocol harnesses cannot — four EDGE channels (ids 1/2/3/6, lines 42..45) driven CONCURRENTLY with distinct pulse trains; each routes to its own `DOUT_DATALOGGER_ID` with the exact rising/falling polarity sequence. It found AND fixed feature: enabling an EDGE channel on a statically-LOW line injected 2 phantom falling-edge frames because the per-line `glitch_filter` reset its output to a hard '1' (idle- HIGH assumption) — its startup '1'->'0' convergence on an idle-low line was captured as real edges. Fixed by tracking the line through reset (`filt_r <= sync_r`). `test_edge_enable_emits_no_phantom_edges` is the end-to-end regression guard (was expect_fail; a real pass since the fix). feature: `test_datalogger_gather_jtag.py` completes the family — a real IEEE-1149.1 TAP sequence (cocotb TapMaster on TCK/TMS/TDI/TDO, pins 24..27) drives DR and IR shifts through the gather; the begin/end events and the TDI/TDO shift bytes route byte-exact to `DOUT_DATALOGGER_ID=16`. JTAG routed clean (no defect); its idle-LOW TCK would have shared the EDGE startup hazard but is already covered by the feature glitch_filter fix. |
| SGA-REQ-4 | behavioral | Drive all four burst-tier protocols (I2C×2, UART×2, SPI×1, EDGE×4) simultaneously with steady-state traffic. Over a long enough window, each protocol's messages appear on `DOUT_VALID` in round-robin order (proven by the parent arbiter contract; SGA-REQ-4 just asserts the chain preserves the order at the gather output too). v1 attacker covers the EDGE-group 4-way concurrent case; cross-protocol (I2C + UART + SPI + EDGE) is a follow-on with the same shape. |
| SGA-REQ-5 | behavioral | Drop DOUT_REQ → DOUT_VALID falls within 1 cycle; no in-flight message is lost (the per-protocol FIFO chain holds the data). After DOUT_REQ rises again, the held data drains in the same order it would have had without the stall. |
| SGA-REQ-6 | behavioral | Post feature (landed 2026-05-17): the tagged-tuple chain carries (datalogger_id, msg_type) alongside each event payload. Drive a protocol instance and assert `DOUT_DATALOGGER_ID` equals the driving device's ID (= `DOUT_PAYLOAD`[31:27] for edge_datalogger) and `DOUT_MSG_TYPE` carries the domain-encoded type bits non-zero under traffic. Reset-only smoke is insufficient — must observe under driven traffic. |
| SGA-REQ-7 | behavioral | `PROTO_COUNTERS`(C_PROTO_IDX_<PROTO>).pkt_cnt (exposed as `PROTO_PKT_CNT_FLAT` slices in tb_datalogger_gather) increments once per accepted per-protocol handshake (req && ack), summed across instances. err_cnt (`PROTO_ERR_CNT_FLAT`) increments once per cycle where any per-protocol-error signal is non-zero. Counters wrap on 32-bit overflow; no saturation. Idle: both stay at zero indefinitely. Under K driven events on protocol P, PROTO_PKT_CNT[P] == K and other protocols' counters stay at zero (no cross-protocol leak). |
| SGA-REQ-8 | behavioral | Hold DOUT_REQ low while every protocol generates traffic. Eventually some per-protocol FIFO fills → FIFO_CSR.fifoStatus.full rises. Per-protocol Ack drops → producer (datalogger entity) sees back-pressure. No data reordering across protocols; no silent overwrite within a protocol's FIFO. |
| SGA-REQ-9 | behavioral | Per-instance `CONFIG` word slices propagate to each datalogger instance's config_control. Verified at the gather level by changing one slice (deviceId=N, enable_code=0) and observing the per-protocol datalogger behavioural change — only that device's events on `DOUT_VALID` stop; siblings keep firing unchanged (no cross-talk from the unrelated CONFIG transition). |
| SGA-REQ-10 | behavioral | Each datalogger instance receives the same TIMESTAMP bus from the gather entity. Drive TIMESTAMP to a known value and assert that per-protocol payloads emitted on DOUT contain that timestamp's bit pattern in the per-protocol timestamp slice positions (per per-protocol message format). |
| SGA-REQ-11 | behavioral | I2C TAG CORRECTNESS. Enable the I2C0 datalogger (CONFIG device_id=C_I2C0_ID=4, enable=1) and drive a minimal I2C transaction on CAPTURE_PINS[C_I2C0_SDA=13]/[C_I2C0_SCL=12] (START + one address byte + STOP). For every resulting DOUT_VALID handshake, assert DOUT_DATALOGGER_ID == 4 AND DOUT_MSG_TYPE domain nibble [11:8] == C_ZS_DOMAIN_I2C (2). No EDGE traffic present. GREEN — locks the I2C tag path. |
| SGA-REQ-12 | behavioral | UART TAG CORRECTNESS. Enable the UART0 datalogger (CONFIG device_id=C_UART0_ID=12, enable=1) and drive UART bytes on CAPTURE_PINS[C_UART0_TX=36] at a datalogger-detectable baud. For every DOUT_VALID handshake, assert DOUT_DATALOGGER_ID == 12 AND DOUT_MSG_TYPE domain [11:8] == C_ZS_DOMAIN_UART (1). No EDGE traffic. PARKED @undetermined pending feature — a hand-rolled bit-bang never reaches the uart datalogger's CALIBRATION_DONE, so the gather emits no UART burst; needs a calibrating UartSource BFM. |
| SGA-REQ-13 | behavioral | SPI TAG CORRECTNESS. Enable the SPI0/qspi datalogger (CONFIG device_id=C_SPI0_ID=8, enable=1) and drive a CS-framed SPI byte on CAPTURE_PINS[C_SPI0_CS=20]/[C_SPI0_SCLK=23]/[C_SPI0_MOSI=21]. Assert DOUT_DATALOGGER_ID == 8 AND DOUT_MSG_TYPE domain [11:8] == C_ZS_DOMAIN_SPI (3). GREEN — locks the SPI/qspi tag path. |
| SGA-REQ-14 | behavioral | UNIFORM ENABLE/DISABLE LIFECYCLE across channels. feature made the per-datalogger enable/disable marker (ENABLED 0x03 / DISABLED 0x00) a uniform in-band frame so a host doing passive multi-channel capture can observe each datalogger being armed/disarmed. Enable then disable each ACTIVE datalogger in isolation; assert the gather emits exactly one frame on the enable edge and one on the disable edge, tagged with that datalogger's device_id. GREEN since feature wired tich.datalogger_lifecycle into edge_datalogger — all four active channels now emit the marker (i2c/uart via the shared emitter, qspi via C_EVENT_START/STOP, jtag via C_EvEnabled, edge via the shared emitter as of feature). Was a RED expect_fail anchor until then, because edge_datalogger emitted NEITHER frame. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  datalogger_gather["datalogger_gather"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `0adfa226` on 2026-11-26.

- `datalogger_gather` instantiates the protocol dataloggers and merges their messages into one output stream on the `DOUT_*` ports (datalogger_gather.vhd:46-50).
- The file is generated by `tools/datalogger-builder/datalogger_gather_gen.py` from `datalogger_config.yml` (datalogger_gather.vhd:6, 13).
- The instance counts come from `datalogger_config_pkg`; at this revision they are CAN 1, EDGE 3, I2C 2, SPI 1, UART 2 (../../../pkg_ip/datalogger/datalogger_config_pkg.vhd:15-17, 23, 25).
- `TIMESTAMP` is `C_TIMESTAMP_WIDTH` = 32 bits wide (datalogger_gather.vhd:38; ../../../pkg_ip/datalogger/datalogger_pkg.vhd:21).

## Theory of Operation

Protocol blocks. Each block exists only when its count is above 0 and holds one datalogger per instance:

| Block | Generate condition | Datalogger entity | Domain code | Lines |
|---|---|---|---|---|
| `GEN_I2C_BLOCK` | `C_I2C_DATALOGGERS > 0` | `tich.i2c_datalogger` | 0x2 | datalogger_gather.vhd:180, 195, 222 |
| `GEN_UART_BLOCK` | `C_UART_DATALOGGERS > 0` | `tich.uart_datalogger` | 0x1 | datalogger_gather.vhd:343, 358, 385 |
| `GEN_SPI_BLOCK` | `C_SPI_DATALOGGERS > 0` | `tich.qspi_datalogger` | 0x3 | datalogger_gather.vhd:507, 522, 549 |
| `GEN_EDGE_BLOCK` | `C_EDGE_DATALOGGERS > 0` | `tich.edge_datalogger` | 0x6 | datalogger_gather.vhd:671, 686, 718 |
| `GEN_CAN_BLOCK` | `C_CAN_DATALOGGERS > 0` | `tich.can_datalogger` | 0xA | datalogger_gather.vhd:857, 872, 899 |

- Domain codes: ../../../pkg_ip/datalogger/datalogger_config_pkg.vhd:191-200.
- The SPI block sets `G_QSPI_PINS` => 4 on `tich.qspi_datalogger` (datalogger_gather.vhd:553).
- Each captured pin passes through one `tich.glitch_filter` before its datalogger (datalogger_gather.vhd:207-219, 370-382, 534-546, 703-715, 884-896).

Tagging. Each datalogger message is tagged before arbitration into a 56-bit word (datalogger_gather.vhd:94-98, 249-254):

| Bits | Content |
|---|---|
| [55:24] | the 32-bit datalogger message |
| [23:16] | "000" & message(31 downto 27) |
| [15:12] | `C_ZS_SEV_INFO` = 0x0 |
| [11:8] | domain code of the block |
| [7:0] | "00000" & message(26 downto 24) |

- Field order [15:12], [11:8], [7:0] is set by `make_msg_type` (../../../pkg/zs_msg_pkg.vhd:127); `C_ZS_SEV_INFO` is 0x0 (../../../pkg/zs_msg_pkg.vhd:48).
- EDGE exception: bits [7:0] are `C_ZS_EVT_EDGE_LIFECYCLE` (0x08) when `ED_MSG_LIFECYCLE`='1', and `C_ZS_EVT_EDGE_RLE` (0x09) when `ED_MSG_STREAM`='1' (datalogger_gather.vhd:756-762; ../../../pkg/zs_msg_pkg.vhd:97, 101).

Arbitration:

- A block with more than one instance has its own `tich.arbiter`; a block with one instance feeds the top arbiter directly (datalogger_gather.vhd:305-336, 469-500, 633-664, 819-850, 984-1015).
- Block arbiter `G_FIFO_DEPTH` is 8, and 7 for EDGE (datalogger_gather.vhd:308, 472, 636, 822, 987).
- The top arbiter `i_2nd_layer_burst_arbiter` is a `tich.arbiter` gated by `C_NUM_ARB_INPUTS > 0`, with `G_FIFO_DEPTH` = 9 (datalogger_gather.vhd:121, 1025-1031).
- Top arbiter slots: CAN 0, EDGE 1, I2C 2, SPI 3, UART 4 (../../../pkg_ip/datalogger/datalogger_config_pkg.vhd:205-209).
- `tich.arbiter` is round-robin: the selector rotates after each forwarded word or when the selected input FIFO is empty (../arbiter/arbiter.vhd:179-189).
- An arbiter input FIFO is written only when it is not full (../arbiter/arbiter.vhd:114).
- A datalogger's ready input is the inverse of its arbiter input FIFO full flag (datalogger_gather.vhd:256, 420, 584, 764, 935).

Output:

- `DOUT_REQ` drives the top arbiter `READY` (datalogger_gather.vhd:1044).
- The arbiter output FIFO is present (default `G_OUTPUT_FIFO` = 1, not overridden); `DOUT_VALID` is '1' when it is not empty, and a word is read when `READY`='1' (../arbiter/arbiter.vhd:37, 212, 236; datalogger_gather.vhd:1026-1031).
- `DOUT_PAYLOAD` = bits [55:24], `DOUT_DATALOGGER_ID` = bits [23:16], `DOUT_MSG_TYPE` = bits [15:0] of the top arbiter output (datalogger_gather.vhd:1089-1096).

Status outputs:

- Per protocol: `pkt_cnt` counts valid-and-ready cycles, `drop_cnt` counts valid-and-not-ready cycles, `err_cnt` counts cycles with a non-zero error bus; all are 32-bit and wrap (datalogger_gather.vhd:284-297, 1114-1128).
- Buffering with `DOUT_REQ` low, measured in simulation with the default configuration: one UART logger's messages fill the UART arbiter (`G_FIFO_DEPTH` 8: input and output FIFO, 2 x 2^8) and then the top arbiter (`C_ARB_FIFO_DEPTH` 9: input and output FIFO, 2 x 2^9), 1536 entries in all; 1535 messages were accepted before the first one had to wait. From then on the UART logger holds its frame and keeps capturing line edges in its replay FIFO (FULL at 1018 of 1024) and then its edge FIFO (1024). A 1700-byte burst at 1 Mbaud with `DOUT_REQ` low for the whole burst was delivered complete with no refused edge.
- Back-pressure behaviour of the other loggers, measured the same way: a CAN logger holds its frame until it is taken, but when its 16-entry message FIFO overflows the lost messages are not counted one by one (its error output is a 2-bit count that saturates at 3, and `err_cnt` then rises every cycle); an SPI or QSPI logger waits with valid low, so `drop_cnt` does not see the wait, and bytes are lost with no counter rising. Both are open defects.
- `FIFO_CSR`: full, empty, overflow pulse, summed level and a saturating overflow count of the top arbiter (datalogger_gather.vhd:1050-1103).
- `EDGE_ERR_CNTS` holds one error-cycle counter per EDGE instance (datalogger_gather.vhd:803-807, 1131-1133).
- `EDGE_MAX_IVALS`, `EDGE_MAX_NEW` and `CAN_DBG_BUSSES` pass through datalogger outputs (datalogger_gather.vhd:738-739, 918, 1138-1145).

## Architecture

- Instantiated entities: `tich.glitch_filter`, `tich.i2c_datalogger`, `tich.uart_datalogger`, `tich.qspi_datalogger`, `tich.edge_datalogger`, `tich.can_datalogger`, `tich.arbiter` (datalogger_gather.vhd:208, 222, 306, 385, 549, 718, 899, 1026).
- No FSM type is declared in this file.
- `G_SYS_CLK` (default 100_000_000) sets `G_CLK_HZ` on every `tich.glitch_filter` and `G_SYSTEM_CLK_FREQ` on `tich.uart_datalogger` (datalogger_gather.vhd:31, 210, 387).
- `DOUT_*` are driven directly from the top arbiter output; no `zs_msg_framer` is instantiated here (datalogger_gather.vhd:1089-1096).

## Items to confirm

- Loss behaviour: whether a datalogger holds or discards a message while its ready input is '0' is defined in each datalogger's RTL, not in this file.
