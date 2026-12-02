<!-- rr:fdd v1 ip=edge_batcher -->
# edge_batcher — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:64141e7db69d159e -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `edge_batcher` v1.0

## Canonical References

- **Requirements** — `requirements.yml`: EBT-REQ-1 (behavioral), EBT-REQ-2 (behavioral), EBT-REQ-3 (behavioral), EBT-REQ-4 (behavioral), EBT-REQ-5 (behavioral), EBT-REQ-6 (behavioral), EBT-REQ-7 (behavioral), EBT-REQ-8 (behavioral), … (+2 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 10 scalar port(s)
  - parameters: `G_N_MAX`=32, `G_CHANNEL_ID`=0, `G_T_FLUSH_CYCLES`=10000
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| EBT-REQ-1 | behavioral | Under `RST`='1', state_r=S_IDLE, n_r=0, BATCH_VALID='0', and EV_READY='1' (ready to accept the first event). No spurious BATCH_VALID pulses during or immediately after reset. |
| EBT-REQ-2 | behavioral | In S_IDLE with EV_VALID='0', the batcher is quiescent indefinitely: EV_READY='1', BATCH_VALID='0'. The idle-timer never fires while n_r=0 (only counts down on a non-empty open batch). |
| EBT-REQ-3 | behavioral | On the first (EV_VALID && EV_READY) in S_IDLE the FSM latches TIMESTAMP_64 into anchor_r, writes one entry into slot 0 with ts_delta=0, increments n_r to 1, and moves to S_ACCUM next cycle. BATCH_VALID stays '0'. |
| EBT-REQ-4 | behavioral | After exactly G_N_MAX accepted events (with monotonic, in-range timestamps), the FSM enters S_FLUSH and asserts BATCH_VALID. BATCH_N=G_N_MAX; BATCH_ANCHOR_TS = the first event's timestamp; BATCH_PAYLOAD reproduces the byte-exact wire layout that sw.stream.zs_msg.parse_edge_batch yields on a buffer assembled from those events. |
| EBT-REQ-5 | behavioral | Two events whose ts_64b spacing exceeds 0xFFFF cycles must close the open batch BEFORE the second is admitted. After the flush is consumed (BATCH_READY='1'), the FSM re-opens with the parked second event as a single-entry batch with itself as the new anchor (ts_delta=0). |
| EBT-REQ-6 | behavioral | With n_r ≥ 1 and no new EV_VALID for G_T_FLUSH_CYCLES consecutive cycles, the FSM flushes the partial batch. BATCH_N equals the events-so-far count; the timer does not fire while n_r=0 (mirroring EBT-REQ-2's quiescence guarantee). |
| EBT-REQ-7 | behavioral | BATCH_VALID stays high until BATCH_READY='1' for at least one cycle. While the framer holds BATCH_READY='0', new EV_VALID tuples are NOT accepted (EV_READY='0'). After the handshake the buffer clears and the FSM returns to S_IDLE. |
| EBT-REQ-8 | behavioral | Each 32-bit BATCH_PAYLOAD slot decodes as flags[7:0] \| channel[15:8] \| ts_delta[15:0] in LE-byte order, per edge_batch.md §2. Flags bit[0]=E, bit[1]=F, bit[2]=S; channel equals G_CHANNEL_ID (zero-extended to 8b); ts_delta is the cycle-count between this entry's timestamp and BATCH_ANCHOR_TS. |
| EBT-REQ-9 | behavioral | Asserting RST while a batch is open (S_ACCUM with n_r > 0) or mid-flush (S_FLUSH with BATCH_VALID='1') must clear n_r to 0, drop BATCH_VALID immediately, and return to S_IDLE. No half-flush leakage (no BATCH_VALID pulse after RST drops without a fresh event causing it). |
| EBT-REQ-10 | invariant | Every entry in BATCH_PAYLOAD carries channel = G_CHANNEL_ID. The block does not inspect EV_WORD[31:27] (device_id) — channel filtering is the upstream demux's job. Any DUT divergence here is a build-time wiring bug, not a runtime one. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  edge_batcher["edge_batcher"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `0adfa226` on 2026-11-26.

- `edge_batcher` collects up to `G_N_MAX` edge events of one channel into one payload buffer and presents it on the `BATCH_*` ports (edge_batcher.vhd:49, 84-89).
- One instance serves one channel; the channel id is the generic `G_CHANNEL_ID` (edge_batcher.vhd:54, 161, 181).
- Generic defaults: `G_N_MAX` = 32, `G_CHANNEL_ID` = 0, `G_T_FLUSH_CYCLES` = 10000 (edge_batcher.vhd:49, 54, 59).
- All logic runs on `CLK` with synchronous reset `RST` (edge_batcher.vhd:186-190).

## Theory of Operation

- An event is accepted when `EV_VALID`='1' and `EV_READY`='1' (edge_batcher.vhd:173).
- `EV_READY` is '1' in `S_IDLE`, '1' in `S_ACCUM` while `n_r` < `G_N_MAX`, and '0' in `S_FLUSH` (edge_batcher.vhd:169-171, 176).
- Only `EV_WORD` bits 26, 25 and 24 are used; bits 31..27 and 23..0 are not read (edge_batcher.vhd:158, 275-276).
- The first event of a batch loads `anchor_r` from `TIMESTAMP_64` and is stored with delta 0 (edge_batcher.vhd:206-216).
- Each later event is stored in slot `n_r`, at `BATCH_PAYLOAD((n_r+1)*32-1 downto n_r*32)` (edge_batcher.vhd:183, 240-242).
- The delta is `TIMESTAMP_64(15:0) - anchor_r(15:0)`, modulo 2^16 (edge_batcher.vhd:145-146).

Entry layout, from the `entry_w` assignment (edge_batcher.vhd:158-162):

| Bits | Content |
|---|---|
| [31:27] | 0 |
| [26] | `EV_WORD(26)` |
| [25] | `EV_WORD(25)` |
| [24] | `EV_WORD(24)` |
| [23:16] | `G_CHANNEL_ID` |
| [15:0] | delta |

Flush conditions, all from `S_ACCUM` to `S_FLUSH`, in priority order (edge_batcher.vhd:229-260):

- Delta overflow: an event is accepted and `TIMESTAMP_64` >= `anchor_r` + 0x1_0000 (edge_batcher.vhd:152-153, 211, 229).
- On delta overflow the event goes to a one-entry pending stash, not into the current batch (edge_batcher.vhd:235-238).
- Capacity: the accepted event fills slot `G_N_MAX`-1 (edge_batcher.vhd:243-247).
- Idle timer: `G_T_FLUSH_CYCLES` consecutive `S_ACCUM` cycles pass without an accepted event (edge_batcher.vhd:217, 250, 254-258).

Handoff:

- `BATCH_VALID` is '1' in `S_FLUSH` while `RST`='0' (edge_batcher.vhd:179).
- `BATCH_ANCHOR_TS` = `anchor_r`, `BATCH_CHANNEL` = `G_CHANNEL_ID`, `BATCH_N` = `n_r` (edge_batcher.vhd:180-182).
- On `BATCH_READY`='1' with no pending event, the buffer is cleared, `n_r` is set to 0 and the FSM enters `S_IDLE` (edge_batcher.vhd:283-288).
- On `BATCH_READY`='1' with a pending event, that event becomes entry 0 of a new batch with delta 0, its timestamp becomes the anchor, and the FSM enters `S_ACCUM` (edge_batcher.vhd:265-282).
- Reset clears `n_r`, the buffer and the pending stash; an open batch is discarded and not presented on `BATCH_VALID` (edge_batcher.vhd:179, 190-197).

## Architecture

- FSM state type: `type t_state is (S_IDLE, S_ACCUM, S_FLUSH);` (edge_batcher.vhd:97).
- No sub-entity is instantiated.
- The payload buffer `payload_buf_r` is a `G_N_MAX*32`-bit register vector, driven to `BATCH_PAYLOAD` (edge_batcher.vhd:122-123, 183).
- `anchor_r` and `ovf_threshold_r` are 64-bit registers; `ovf_threshold_r` is loaded with the anchor plus 0x1_0000 (edge_batcher.vhd:101, 113, 211, 272).
- `n_r` counts 0 to `G_N_MAX`; `idle_r` counts 0 to `G_T_FLUSH_CYCLES` (edge_batcher.vhd:116, 119).
- Pending stash: `pending_valid_r`, `pending_word_r`, `pending_ts_r` (edge_batcher.vhd:127-129).
- `BATCH_N` is 8 bits wide (edge_batcher.vhd:88, 182).
