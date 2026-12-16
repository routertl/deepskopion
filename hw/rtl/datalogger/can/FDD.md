<!-- rr:fdd v1 ip=can_datalogger -->
# can_datalogger — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:dd39a7bf2ce75c48 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `can_datalogger` v0.1

## Canonical References

- **Requirements** — `requirements.yml`: CAN-REQ-1 (structural), CAN-REQ-2 (behavioral), CAN-REQ-3 (behavioral), CAN-REQ-4 (behavioral), CAN-REQ-5 (behavioral), CAN-REQ-6 (behavioral), CAN-REQ-7 (behavioral), CAN-REQ-8 (behavioral), … (+18 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - none declared
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — no `ip.yml`: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| CAN-REQ-1 | structural | Reset determinism — post-reset with no enable and an idle (recessive) bus, the datalogger emits NO messages and CAN_MSG_VLD stays low. |
| CAN-REQ-2 | behavioral | Lifecycle — on the CONFIG enable rising edge emit one event ENABLED (0x03) carrying device_id on `CAN_MSG_OUT`; on the disable edge emit DISABLED (0x00). Shared datalogger lifecycle convention. |
| CAN-REQ-3 | behavioral | Standard data frame (11-bit) — a clean 2.0A data frame with a known ID and 0..8 data bytes produces, on `CAN_MSG_OUT` (each word qualified by `CAN_MSG_VLD`): frame_begin, control(IDE=0,RTR=0,DLC), 2 id_payload bytes, DLC data_payload bytes, 2 crc_payload bytes, ack_observed, frame_end — all routed to the CAN device_id, the ID + data bytes byte-exact (MSB-first). |
| CAN-REQ-4 | behavioral | Extended data frame (29-bit) — a 2.0B frame yields, on `CAN_MSG_OUT`, control(IDE=1) + 4 id_payload bytes; the reassembled 29-bit identifier matches the driven value. |
| CAN-REQ-5 | behavioral | Bit de-stuffing — a frame whose ID/data force >=5 consecutive identical bits (stuff bits inserted on the wire) decodes to the ORIGINAL unstuffed ID/data; the inserted stuff bits never appear in id/data payloads. |
| CAN-REQ-6 | behavioral | Remote frame (RTR=1) — control on `CAN_MSG_OUT` carries RTR=1 and DLC, and NO data_payload messages are emitted (remote frames have no data field). |
| CAN-REQ-7 | behavioral | CRC validation — the datalogger computes CRC-15 over the de-stuffed frame and emits crc_payload (the captured CRC) on `CAN_MSG_OUT`; a deliberately corrupted CRC raises a crc_error event record, a good CRC does not. |
| CAN-REQ-8 | behavioral | Stuff error — 6 consecutive identical bits in a stuff-active field raise a stuff_error event (the datalogger must detect, not silently de-stuff, a fault). |
| CAN-REQ-9 | behavioral | ACK observation — a dominant ACK slot raises ack_observed on `CAN_MSG_OUT`; an all-recessive ACK slot raises ack_error (nobody on the bus ACKed). |
| CAN-REQ-10 | behavioral | Back-to-back frames — two frames separated by the minimum interframe space are both fully captured on `CAN_MSG_OUT` (the FSM returns to idle and re-arms on the next SOF; no field bleeds across the frame_end/frame_begin boundary). |
| CAN-REQ-11 | behavioral | Gather routing (SGA-REQ-3 family) — driven through the full datalogger_gather, every CAN message routes to DOUT_DATALOGGER_ID = the CAN device_id with the ID/data bytes byte-exact (the can BFM-harness, mirrors i2c/uart/spi/edge/jtag). |
| CAN-REQ-12 | behavioral | FDF detection (no classic regression) — the reserved bit after IDE (std) / r1 (ext) is FDF. Dominant ⇒ classic 2.0 frame, decoded exactly as CAN-REQ-3/4. Recessive ⇒ CAN-FD frame, fork to the FD control field (res, BRS, ESI, DLC). A mixed classic+FD stream on one bus decodes both, byte-exact, no bleed. |
| CAN-REQ-13 | behavioral | Bit-rate switch (BRS) — when BRS is recessive the datalogger switches to the CONFIGured data-phase bit timing for the bits from the ESI/DLC onward through the data-phase CRC; when BRS is dominant the whole frame stays at the nominal rate. The transmitted ESI/DLC/data/CRC are then sampled at the fast rate. |
| CAN-REQ-14 | behavioral | Data-phase resync — at the BRS→data transition the timing recovery does a FORCED resync (it cannot rely on a falling edge at the switch instant), anchored to the BRS bit boundary, then hard-syncs on every recessive→dominant edge in the data phase. Every data-phase bit is sampled at the configured fast sample point with no slip across the (sparser, fixed-stuffed) data field. |
| CAN-REQ-15 | behavioral | ESI capture — the Error State Indicator bit (dominant = error-active txer, recessive = error-passive) is captured and surfaced as an FD control flag. |
| CAN-REQ-16 | behavioral | Extended DLC (0..64 bytes) — DLC 0..8 ⇒ that many data bytes; DLC 9..15 ⇒ 12/16/20/24/32/48/64 bytes per the FD DLC coding table. The data-byte counter decodes the non-linear table (NOT a raw 0..15 count). Boundary cases 0, 8, 12, 64 each captured byte-exact. |
| CAN-REQ-17 | behavioral | Stuffing mode switch — dynamic bit-stuffing (5-identical rule) applies up to the data phase; the FD CRC field uses FIXED stuff bits (one fixed stuff bit preceding every CRC word boundary, inverse of the previous bit). The destuffer switches modes at the FD CRC boundary and removes fixed stuff bits correctly. |
| CAN-REQ-18 | behavioral | Stuff-bit count + parity — the FD frame carries a 3-bit stuff-bit-count (gray-coded) plus a parity bit ahead of the CRC. The datalogger captures it and flags a mismatch (count/parity inconsistent) as a form/stuff error, never silently. |
| CAN-REQ-19 | behavioral | CRC-17 (payload ≤ 16 bytes) — FD frames with ≤16 data bytes use CRC-17. The datalogger's CRC-17 engine output `CRC`, fed the spec-defined covered bits (incl. fixed stuff bits per the spec), matches the captured CRC; a real mismatch raises crc_error, a clean frame raises NONE. Polynomial is taken FROM the spec. |
| CAN-REQ-20 | behavioral | CRC-21 (payload > 16 bytes) — FD frames with >16 data bytes use CRC-21, selected by payload length. Same validate-don't-loosen discipline as REQ-19. |
| CAN-REQ-21 | behavioral | No remote frames in FD — the classic RTR bit position is RRS, always dominant, in an FD frame. The datalogger must NOT emit a remote-frame interpretation for an FD frame (RTR is meaningless once FDF=1). |
| CAN-REQ-22 | behavioral | Switch back to nominal — at the data-phase CRC delimiter the timing recovery returns to the nominal bit rate for the ACK slot, ACK delimiter and EOF (which are always at the arbitration rate). A forced resync at the delimiter re-anchors the nominal grid. |
| CAN-REQ-23 | behavioral | Equivalence carry-over (silicon-validation preservation) — if the v0.1 single-rate timing block is refactored (B2 unified direct-count sampler), a back-to-back equivalence test drives the SAME stimulus (randomized + the real captured silicon edges) into the old TQ block and the new unified block on the NOMINAL config and asserts BIT_VALID/BIT_VALUE/BIT_START are bit-identical — so the proven classic-CAN behaviour transfers by construction. |
| CAN-REQ-24 | behavioral | Runtime data-phase prescaler via BANKED config (feature) — the CAN-FD data-phase bit period is SW-settable at runtime through a BANKED DATALOGGER_CONFIG word, written on the `CONFIG` port and held in `DataCyc`, on the CAN datalogger's OWN device_id (one id, no pseudo-id). Payload bit [10] is a type bit: 0 ⇒ primary {bit_prescaler[9:1], enable[0]}; 1 ⇒ data bank, whose [9]=0 sub-word is {data_cyc_per_bit[8:0]} (max 511; [9]=1 carries the sample points, CAN-REQ-26). Two config_control instances on the same id latch the two banks independently — a type-1 (data) write must NOT disturb enable/ bit_prescaler, and a type-0 (primary) write must NOT disturb the data rate. Unprogrammed data bank ⇒ the power-on default (2 Mbit @ 100 MHz = 50 cyc/bit); the data sample point is its own register (CAN-REQ-26). The configured rate is used only in the BRS-recessive data phase — validated by a BRS=1 dual-rate frame decoding byte-exact at BOTH the default and a SW-set rate (proving the value reached the sampler), with classic 0xA033 still reading as enable+prescaler-25 (bit[10]=0). |
| CAN-REQ-25 | behavioral | FD CRC coverage independence across the back-to-back boundary (the FD analog of CAN-REQ-10, for the CRC verdict). A CAN-FD frame's FD CRC coverage (the covered bits from SOF through the stuff count) MUST be independent of any preceding frame at the minimum interframe space: the SAME FD frame driven standalone and driven immediately after another frame must yield the same computed FD CRC (`Crc17Computed` / `Crc21Computed`), equal to that frame's known-good CRC, and therefore the same crc_error verdict. No covered bit may bleed across the frame_end→SOF boundary — neither the SOF first-covered bit dropped, nor a boundary bit counted on the wrong side of the R.State register update, nor stale CRC-engine state carried from the previous frame. ADVERSARIAL: drives the same FD frame standalone and back-to-back and asserts the datalogger's `Crc17Computed` / `Crc21Computed` equals the frame's silicon-golden CRC both ways (a comparison of the two copies alone cannot see a CRC both get equally wrong). An earlier defect (closed, fix 86b0c6c1 "correct CAN-FD CRC-17/21 coverage + ISO init preset"): on silicon the datalogger raised a spurious crc_error on every FD frame; the silicon goldens of test_can_fd_crc_golden.py guard that fix. |
| CAN-REQ-26 | behavioral | The nominal and data sample points follow the bus (feature). Both are software-set (written on the `CONFIG` port, held in `NomSpFrac` / `DataSpFrac`) fractions of their own bit in 1/256 — bank-1 sub-words [9]=1, [8]=0 nominal / [8]=1 data, 0 ⇒ 192 (75 %), reset 192 — and each latches only from its own sub-word: a data_cyc write leaves both sample points unchanged and a sample-point write leaves data_cyc unchanged. A CAN FD transmitter switches to the data rate at its own nominal sample point and the rest of BRS is its data phase-2 segment, so the datalogger switches at its BRS sample and continues the data phase from the data sample point. With the sample points set to the bus values, at 250 kbit/s / 2 Mbit/s (measured on the Zybo CTU cores: 87.5 % = 224, 0.740 = 189; BRS ends 350 + 13 = 363 clk into a 400-clk bit) the datalogger's switch and its ESI sample land within ±1/8 data bit (±6 clk) of the transmitter's, for ESI 0 and ESI 1, and the real CTU wire decodes exactly. At the reset value the same wire decodes as the Zybo capture: every field after BRS one bit late. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  can_datalogger["can_datalogger"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `0adfa226` on 2026-11-26.

- `CAN_PINS(0)` is the observed RX line, an input; the entity has no output toward the CAN bus (can_datalogger.vhd:50, 67-81, 226).
- The frame FSM decodes classic standard and extended frames and CAN-FD frames (can_frame_fsm.vhd:114-139, 454-476).
- Output words on `CAN_MSG_OUT` are 32 bits wide (can_datalogger.vhd:74; ../../pkg_ip/datalogger/datalogger_pkg.vhd:42).
- Two `tich.config_control` instances share `G_CAN_DEV_ID`; with the default generics `CONFIG[10]` selects bank 0 or bank 1 (can_datalogger.vhd:48, 52, 135-169).
- Bank 0: bit 0 is enable, bits `G_PRESC_W` down to 1 are the nominal prescaler (can_datalogger.vhd:150-153).
- Bank 1, bit 9 = 0: bits 8 to 0 are the data-phase bit period in clocks; 0 selects `G_DATA_CYC_PER_BIT` (default 50) (can_datalogger.vhd:65, 187-192).
- Bank 1, bit 9 = 1: bits 7 to 0 are the nominal (bit 8 = 0) or data (bit 8 = 1) sample point in 1/256 of a bit; 0 selects 192 (can_datalogger.vhd:103, 193-205).
- `RST` is synchronous and active high in each sub-block in this directory (can_bit_timing.vhd:177-180; can_destuff.vhd:166-168; can_frame_fsm.vhd:752-753; can_crc15.vhd:49; can_crc17.vhd:54; can_crc21.vhd:54).

## Theory of Operation

Bit timing, `can_bit_timing`:

- RX passes through two flip-flops; each recessive-to-dominant edge resets the cycle counter `cnt` to 0 and sets `SYNCED` (can_bit_timing.vhd:93, 130-133, 140-144).
- Between edges `cnt` counts clocks and wraps at the bit period (can_bit_timing.vhd:153-160).
- Nominal bit period is `PRESCALER * G_NUM_TQ` clocks; the top sets the nominal sample offset to `PRESCALER * G_NUM_TQ * NomSpFrac / 256` (can_bit_timing.vhd:113-115; can_datalogger.vhd:209-210, 231).
- With `RATE_SEL = 1` the bit period is `DataCyc` and the sample offset is `DataCyc * DataSpFrac / 256` (can_bit_timing.vhd:117-118; can_datalogger.vhd:211, 229-230).
- `BIT_VALID` pulses for one clock when `cnt` equals the sample offset, with `BIT_VALUE` the synchronised RX level (can_bit_timing.vhd:169-172).
- While `SYNCED` is 1 and no edge is seen, a 0-to-1 change of `RATE_SEL` at or after the nominal sample offset sets `cnt` to `DATA_SAMPLE_CYC + (cnt - nominal sample offset)`; any other `RATE_SEL` change sets `cnt` to 0 (can_bit_timing.vhd:145-152).

De-stuffing, `can_destuff`:

- With `STUFF_EN = 0` every bit passes through (can_destuff.vhd:76-86).
- Dynamic mode (`STUFF_MODE = 0`): the bit after 5 identical bits is dropped; if it equals the previous bit, `STUFF_ERROR` pulses (can_destuff.vhd:100-106).
- Fixed mode (`STUFF_MODE = 1`): position 0 of each 5-bit group is dropped; if it equals the previous bit, `FORM_ERROR` pulses (can_destuff.vhd:119-162).

Frame walk, `can_frame_fsm`:

- SOF is the first dominant `BIT_VALUE` sampled in `S_IDLE` (can_frame_fsm.vhd:388-401).
- A recessive bit in `S_R1` (extended) or `S_R0` (standard) sets `FdfFlag` and enters the CAN-FD path at `S_FDRES` (can_frame_fsm.vhd:454-476).
- Classic data length: RTR = 1 gives 0 bytes, DLC above 8 gives 8; CAN-FD DLC 9 to 15 gives 12, 16, 20, 24, 32, 48, 64 bytes (can_frame_fsm.vhd:202-214, 483-489, 581).
- `RATE_SEL` is 1 when `FdfFlag` and `BrsFlag` are 1 and the state is `S_ESI` through `S_FDCRC` or `S_CRCDELIM` (can_frame_fsm.vhd:247-253, 304-305).
- `S_STUFFCNT` reads 3 stuff-count bits and 1 parity bit; when the XOR of the 4 bits is 1, event 0x45 is emitted (can_frame_fsm.vhd:632-648).
- A stuff error or form error outside `S_IDLE` emits its event and returns to `S_IDLE` (can_frame_fsm.vhd:379-384).
- A dominant ACK slot emits event 0x30, a recessive one 0x43; a dominant CRC or ACK delimiter emits 0x41 (can_frame_fsm.vhd:692-718).
- The 7th EOF bit emits event 0x20 and returns to `S_IDLE` (can_frame_fsm.vhd:720-728).
- An enable rising edge emits event 0x03; a falling edge emits event 0x00 and returns to `S_IDLE` (can_frame_fsm.vhd:374-378).

CRC check:

- `can_crc15` is a serial shift register with polynomial mask 0x4599, cleared to 0 in `S_IDLE` and fed de-stuffed bits from `S_SOF` through `S_DATA` (can_crc15.vhd:41, 49-58; can_frame_fsm.vhd:255-263, 308-309).
- `can_crc17` (mask 0x1685B) and `can_crc21` (mask 0x102899) are serial shift registers of the same form; with `INIT_MSB = '1'` a clear presets the top bit to 1 (can_crc17.vhd:46, 54-64; can_crc21.vhd:46, 54-64; can_datalogger.vhd:275, 285).
- The FD CRC engines take raw bits in `S_ARB` to `S_R0` and `S_FDRES` to `S_FDDATA`, and de-stuffed bits in `S_SOF` and `S_STUFFCNT` (can_frame_fsm.vhd:279-286, 320-324).
- CRC-21 is selected for more than 16 data bytes, CRC-17 otherwise (can_frame_fsm.vhd:583).
- A captured wire CRC that differs from the computed one emits event 0x42 (can_frame_fsm.vhd:547-550, 669-673, 680-683).

Output path:

- Each frame step stages up to 5 words in a 6-entry array; one staged word is pushed per clock into a RAM FIFO of `2**G_FIFO_DEPTH_LOG2` words (default 16) (can_frame_fsm.vhd:111, 143-144, 360-369; can_datalogger.vhd:54).
- When the FIFO is full the staged word is dropped and `OverflowCnt` increments, saturating; `CAN_ERRORS` is `OverflowCnt` (can_frame_fsm.vhd:362-367, 765).
- `CAN_MSG_VLD` is 1 while the FIFO is not empty; the read pointer advances when `CAN_MSG_VLD` and `CAN_MSG_RDY` are both 1 (can_frame_fsm.vhd:739-741, 763-764).

## Architecture

Instances in `can_datalogger` (can_datalogger.vhd:135-325):

| Instance | Entity | Role |
|---|---|---|
| `U_ConfigControl` | `tich.config_control` | Bank 0: enable, prescaler (can_datalogger.vhd:135-148) |
| `U_DataBankControl` | `tich.config_control` | Bank 1: data bit period, sample points (can_datalogger.vhd:156-169) |
| `U_BitTiming` | `tich.can_bit_timing` | `BIT_VALID`, `BIT_VALUE` from RX (can_datalogger.vhd:216-235) |
| `U_Destuff` | `tich.can_destuff` | De-stuffed `DS_VALID`, `DS_BIT`; stuff and form errors (can_datalogger.vhd:238-250) |
| `U_Crc15` | `tich.can_crc15` | Classic CRC on `DS_BIT` (can_datalogger.vhd:253-260) |
| `U_Crc17` | `tich.can_crc17` | CAN-FD CRC on `FdCrcDin` (can_datalogger.vhd:268-276) |
| `U_Crc21` | `tich.can_crc21` | CAN-FD CRC on `FdCrcDin` (can_datalogger.vhd:278-286) |
| `U_FrameFsm` | `tich.can_frame_fsm` | Frame walk, CRC compare, message FIFO (can_datalogger.vhd:290-325) |

- The frame state type is `StateType`: `S_IDLE`, `S_SOF`, `S_ARB`, `S_RTRSRR`, `S_IDE`, `S_EXTID`, `S_EXTRTR`, `S_R1`, `S_R0`, `S_DLC`, `S_DATA`, `S_CRC`, `S_FDRES`, `S_BRS`, `S_ESI`, `S_FDDLC`, `S_FDDATA`, `S_STUFFCNT`, `S_FDCRC`, `S_CRCDELIM`, `S_ACK`, `S_ACKDELIM`, `S_EOF` (can_frame_fsm.vhd:114-139).
- Every word is `G_CAN_DEV_ID` [31:27], type [26:24], `TIMESTAMP[15:0]` at staging [23:8], payload [7:0] (can_frame_fsm.vhd:193-199).

Word types and payload byte (can_frame_fsm.vhd:91-97):

| Type | Payload [7:0] | Source |
|---|---|---|
| 001 identifier | Standard: `00000 & id[10:8]`, then `id[7:0]`. Extended: `000 & id[28:24]`, then 3 bytes down to `id[7:0]` | (can_frame_fsm.vhd:495-505, 588-598) |
| 010 data | One data byte, first bit in bit 7 | (can_frame_fsm.vhd:521-525, 614-618) |
| 011 control | `IDE, RTR, 00, DLC[3:0]` | (can_frame_fsm.vhd:492-494) |
| 100 event | Event code | (can_frame_fsm.vhd:100-109) |
| 101 CRC | Classic: `crc[14:7]`, then `crc[6:0] & 0`. CAN-FD: 3 bytes, the CRC zero-extended to 24 bits, high byte first | (can_frame_fsm.vhd:543-545, 660-664, 675-678) |
| 110 FD control | `IDE, BRS, ESI, 0, DLC[3:0]` | (can_frame_fsm.vhd:585-587) |
| 111 FD aux | `ParOk, 0000, StuffCnt(2 downto 0)` | (can_frame_fsm.vhd:639-641) |

Event codes (can_frame_fsm.vhd:100-109):

| Code | Constant |
|---|---|
| 0x00 | `C_EvDisabled` |
| 0x03 | `C_EvEnabled` |
| 0x10 | `C_EvFrameBegin` |
| 0x20 | `C_EvFrameEnd` |
| 0x30 | `C_EvAckObs` |
| 0x40 | `C_EvStuffErr` |
| 0x41 | `C_EvFormErr` |
| 0x42 | `C_EvCrcErr` |
| 0x43 | `C_EvAckErr` |
| 0x45 | `C_EvStuffCntErr` |

## Items to confirm

- Bit and error strobes that arrive while staged words are being pushed are not read (can_frame_fsm.vhd:360-371); that no strobe falls in those clocks at the shortest data-phase bit period is not confirmed.
- With the default `G_PRESC_W = 10`, the prescaler slice includes `CONFIG[10]`, the bank bit, which is 0 for bank 0; the usable prescaler range is therefore 9 bits (can_datalogger.vhd:57, 141-142, 153). Use of a `G_PRESC_W` other than 10 is not confirmed.
