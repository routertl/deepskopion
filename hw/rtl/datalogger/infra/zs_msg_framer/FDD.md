<!-- rr:fdd v1 ip=zs_msg_framer -->
# zs_msg_framer — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:1a6317c99a74e1ac -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `zs_msg_framer` v1.0

## Canonical References

- **Requirements** — `requirements.yml`: ZSF-REQ-1 (behavioral), ZSF-REQ-2 (behavioral), ZSF-REQ-3 (behavioral), ZSF-REQ-4 (behavioral), ZSF-REQ-5 (behavioral), ZSF-REQ-6 (behavioral), ZSF-REQ-7 (behavioral), ZSF-REQ-8 (behavioral), … (+8 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 12 scalar port(s)
  - parameters: `G_PAYLOAD_WORDS`=1
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| ZSF-REQ-1 | behavioral | Under `RST`='1', state_r=S_IDLE, word_idx_r=0, `OUT_VALID`='0', and `IN_READY` mirrors S_IDLE (i.e. `IN_READY`='1' the cycle `RST` drops). No spurious `OUT_VALID` pulses during or immediately after reset. |
| ZSF-REQ-2 | behavioral | In S_IDLE with IN_VALID='0', the framer is quiescent: IN_READY='1', OUT_VALID='0', OUT_DATA arbitrary. Holds this state indefinitely. |
| ZSF-REQ-3 | behavioral | On (IN_VALID && IN_READY) the framer latches all six input tuples (datalogger_id, msg_class, msg_type, flags, timestamp, payload) atomically on that rising edge. The FSM moves to S_EMIT next cycle; IN_READY drops to '0' for the entire emission window. |
| ZSF-REQ-4 | behavioral | Emission length: exactly C_ZS_NUM_HDR_WORDS + G_PAYLOAD_WORDS OUT_VALID handshakes per accepted input tuple. With the PoC default (G_PAYLOAD_WORDS=1) this is 5 + 1 = 6 words. |
| ZSF-REQ-5 | behavioral | IN_READY must stay low for the entire emission window — no mid-frame second-tuple latch. Drive IN_VALID continuously across the emission and assert that only one tuple was consumed (one frame emitted). |
| ZSF-REQ-6 | behavioral | Word-0 layout (the magic anchor word): bytes [0,1,2,3] in the LE-packed DDR view must be [magic_lo=0x53, magic_hi=0x5A, version=0x01, header_len=0x05]. Test samples `OUT_DATA` at word_idx_r=0 and verifies after LE byte unpack. |
| ZSF-REQ-7 | behavioral | Word-2 + word-3 carry the 64-bit timestamp LE-packed: word2 = timestamp[31:0] bytes [0..3], word3 = timestamp[63:32] bytes [4..7]. Driving TIMESTAMP=0xDEADBEEF_C0FFEE12 must produce word2=0x12EEFFC0 and word3=0xEFBEADDE in the LE-byte view. |
| ZSF-REQ-8 | behavioral | Round-trip: drive a known (datalogger_id, msg_class, msg_type, flags, timestamp, payload) tuple → collect 6 OUT_DATA words → assemble the 24-byte buffer in LE order → call sw.stream.zs_msg.parse_header → assert every recovered field equals what was driven. This is the load-bearing test — the framer's contract IS round-trip parity with the PS parser. |
| ZSF-REQ-10 | behavioral | `OUT_READY`='0' during emission stalls the FSM: word_idx_r holds, `OUT_VALID` stays high on the unaccepted word, no FIFO is popped, no frame data is lost. After `OUT_READY` rises the FSM advances from the same word_idx position. |
| ZSF-REQ-11 | behavioral | Adversarial OUT_READY storm: OUT_READY toggles 0/1 every cycle for the entire emission window. Frame is delivered correctly, bytes in order, no drops, no duplicates. Round-trip parse_header still recovers all fields. |
| ZSF-REQ-20 | behavioral | RST asserted mid-emission returns the FSM to S_IDLE, drops OUT_VALID, and arms for a fresh tuple. The aborted frame is lost cleanly (no half-emitted bytes in subsequent traffic). |
| ZSF-REQ-30 | behavioral | Sustained input: drive IN_VALID='1' continuously (consumer always ready). Each accepted tuple produces exactly 6 OUT_VALID words; back-to-back frames are emitted with at most 1 cycle gap between them (the FSM state transition). 100 frames must all round-trip cleanly. |
| ZSF-REQ-40 | behavioral | Randomized tuples — datalogger_id ∈ [0,255], msg_class ∈ {0,1,2}, msg_type with all 16 severity × 16 domain × 256 event_id combinations exercised across the seed space, flags from full 16-bit space, timestamp with corner values (0, 1, 2^48, 2^64-1). Every recovered tuple must equal the driven one bit-for-bit. |
| ZSF-REQ-50 | behavioral | PAYLOAD_WORDS_LIVE selects the per-frame payload word count in [1, G_PAYLOAD_WORDS]. Latched on the input handshake; the FSM emits exactly (5 + payload_words_r) OUT_VALID handshakes per accepted tuple — not the static G_PAYLOAD_WORDS-derived count. Header word 4's payload_len byte field equals payload_words_r * 4. |
| ZSF-REQ-51 | behavioral | Defaulted port: callers that DON'T drive PAYLOAD_WORDS_LIVE see the historic fixed-length behaviour (frame = 5 + G_PAYLOAD_WORDS words). Backward-compat regression — the entire pre-Phase-B2 suite (ZSF-REQ-1..40) must keep passing without any change to its drivers. |
| ZSF-REQ-52 | behavioral | Clamping: PAYLOAD_WORDS_LIVE values <1 latch as 1; values >G_PAYLOAD_WORDS latch as G_PAYLOAD_WORDS. The framer never emits a zero-payload frame nor a frame whose payload exceeds its declared port capacity. Adversarial driver should attempt 0, 1, G_PAYLOAD_WORDS, and G_PAYLOAD_WORDS+1. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  zs_msg_framer["zs_msg_framer"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `0adfa226` on 2026-11-26.

- `zs_msg_framer` turns one input tuple into one frame of 32-bit words on `OUT_DATA` (zs_msg_framer.vhd:64-76, 88-90).
- A frame is 5 header words followed by 1 to `G_PAYLOAD_WORDS` payload words (zs_msg_framer.vhd:210, 258; ../../../pkg/zs_msg_pkg.vhd:38).
- `G_PAYLOAD_WORDS` defaults to 1 and sets the `PAYLOAD` port width to `G_PAYLOAD_WORDS*32` bits (zs_msg_framer.vhd:54, 71).
- All logic runs on `CLK` with synchronous reset `RST` (zs_msg_framer.vhd:173-176, 217-226).

## Theory of Operation

- Input side: a 1-deep skid register set (`pre_*_r`) captures the tuple when `IN_VALID`='1' and `IN_READY`='1' (zs_msg_framer.vhd:187-195).
- `IN_READY` is '1' when the skid is empty or is drained in the same cycle (zs_msg_framer.vhd:167).
- The skid drains when it is full and `state_r` = `S_IDLE` (zs_msg_framer.vhd:166).
- A drain and a new capture can happen in the same cycle (zs_msg_framer.vhd:187-198).
- On a drain the FSM copies the skid into the frame registers, sets `word_idx_r` to 0 and enters `S_EMIT` (zs_msg_framer.vhd:233-253).
- During `S_EMIT` the empty skid can accept one further tuple (zs_msg_framer.vhd:166-167, 187-188).
- `PAYLOAD_WORDS_LIVE` is latched with the tuple; 0 latches as 1, values above `G_PAYLOAD_WORDS` latch as `G_PAYLOAD_WORDS` (zs_msg_framer.vhd:195, 245-251).
- `OUT_VALID` is '1' in `S_EMIT` while `RST`='0' (zs_msg_framer.vhd:207).
- Output backpressure is handled by the FSM: `word_idx_r` advances only when `OUT_READY`='1' and holds while `OUT_READY`='0' (zs_msg_framer.vhd:256-264).
- After the last word is accepted the FSM returns to `S_IDLE` (zs_msg_framer.vhd:258-260).
- `OUT_VALID` is '0' for at least one `S_IDLE` cycle between frames (zs_msg_framer.vhd:207, 232-254).

Output words, from the `p_emit` assignments (zs_msg_framer.vhd:282-328):

| Word | Bits [31:24] | Bits [23:16] | Bits [15:8] | Bits [7:0] | Source |
|---|---|---|---|---|---|
| 0 | `C_ZS_HEADER_LEN_WORDS` = 0x05 | `C_ZS_VERSION` = 0x01 | `C_ZS_MAGIC(15:8)` = 0x5A | `C_ZS_MAGIC(7:0)` = 0x53 | zs_msg_framer.vhd:285-288; ../../../pkg/zs_msg_pkg.vhd:30, 32, 35 |
| 1 | `msg_type_r(15:8)` | `msg_type_r(7:0)` | `msg_class_r` | `datalogger_id_r` | zs_msg_framer.vhd:292-295 |
| 2 | `timestamp_r(31:24)` | `timestamp_r(23:16)` | `timestamp_r(15:8)` | `timestamp_r(7:0)` | zs_msg_framer.vhd:299-302 |
| 3 | `timestamp_r(63:56)` | `timestamp_r(55:48)` | `timestamp_r(47:40)` | `timestamp_r(39:32)` | zs_msg_framer.vhd:306-309 |
| 4 | `flags_r(15:8)` | `flags_r(7:0)` | payload length (15:8) | payload length (7:0) | zs_msg_framer.vhd:314-317 |
| 5 + k | `payload_r(32k+31 downto 32k)` | | | | zs_msg_framer.vhd:321-325 |

- The payload length field is `payload_words_r * 4` (zs_msg_framer.vhd:211).

## Architecture

- FSM state type: `type t_state is (S_IDLE, S_EMIT);` (zs_msg_framer.vhd:104).
- No sub-entity is instantiated.
- Skid registers: `pre_valid_r` plus one `pre_*_r` register per input field (zs_msg_framer.vhd:143-151).
- Frame registers: `datalogger_id_r`, `msg_class_r`, `msg_type_r`, `flags_r`, `timestamp_r`, `payload_r`, `payload_words_r` (zs_msg_framer.vhd:109-117).
- `OUT_DATA` is a combinational mux of the frame registers, selected by `word_idx_r` (zs_msg_framer.vhd:277-332).
- `PAYLOAD_WORDS_LIVE` defaults to `G_PAYLOAD_WORDS` when the port is left open (zs_msg_framer.vhd:76-77).
- Reset clears `pre_valid_r`, sets `state_r` to `S_IDLE`, `word_idx_r` to 0 and `payload_words_r` to `G_PAYLOAD_WORDS` (zs_msg_framer.vhd:176-177, 226-229).
- Reset does not clear the frame data registers (zs_msg_framer.vhd:225-230).

## Items to confirm

- Byte order in memory: the RTL fixes only the bit positions in each 32-bit word; the little-endian byte order stated in the comments (zs_msg_framer.vhd:272-275) depends on the downstream writer.
- The port comment (zs_msg_framer.vhd:60-63) and ZSF-REQ-3 / ZSF-REQ-5 state that `IN_READY` is low for the whole emission; the RTL raises `IN_READY` during `S_EMIT` while the skid is empty (zs_msg_framer.vhd:166-167).
