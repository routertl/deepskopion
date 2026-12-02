<!-- rr:fdd v1 ip=edge_batcher_aggregator -->
# edge_batcher_aggregator — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:1631fc81a184e1ee -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `edge_batcher_aggregator` v1.0

## Canonical References

- **Requirements** — `requirements.yml`: EBA-REQ-1 (behavioral), EBA-REQ-2 (behavioral), EBA-REQ-3 (behavioral), EBA-REQ-4 (behavioral), EBA-REQ-5 (behavioral), EBA-REQ-10 (behavioral), EBA-REQ-11 (behavioral), EBA-REQ-30 (behavioral), … (+2 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 13 scalar port(s)
  - parameters: `G_NUM_CHANNELS`=8, `G_N_MAX`=32, `G_T_FLUSH_CYCLES`=10000, `G_CHANNEL_IDS`=identity (sentinel x"00")
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: `../edge_batcher/ip.yml`
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| EBA-REQ-1 | behavioral | EV_WORD[31:27] = device_id is decoded as the batcher index. ev_valid_per_ch(device_id) rises on EV_VALID='1' while all other channels stay '0'. EV_READY echoes the selected batcher's EV_READY back to the producer. Two events on different channels can be in flight simultaneously (each in its own batcher). |
| EBA-REQ-2 | behavioral | Unmapped device_id (no batcher owns it — out of range, or absent from the sparse G_CHANNEL_IDS map) → DROP-AND-CONSUME: EV_READY='1' (the producer sees one clean handshake and moves on) while no batcher sees the valid pulse. feature hardening: the pre-feature behaviour was EV_READY='0', which is a PERMANENT producer stall (deadlock), not a drop — a single malformed id would wedge the whole edge pipe. Range-safety remains an upstream invariant; this is the fail-safe. The aggregator MUST NOT corrupt other channels' state on an unmapped event. |
| EBA-REQ-3 | behavioral | When exactly one batcher asserts BATCH_VALID='1', the aggregator forwards that batcher's outputs onto the FR_* bus: FR_VALID='1', FR_TIMESTAMP=that batcher's anchor, FR_DATALOGGER_ID=its channel, FR_PAYLOAD_WORDS=its N, FR_PAYLOAD=its packed buffer. FR_MSG_CLASS always = DATA, FR_MSG_TYPE always = 0x0601 (SEV_INFO\|DOMAIN_EDGE\| EVT_EDGE_BATCH), FR_FLAGS always = 0 in v1. |
| EBA-REQ-4 | behavioral | When ≥2 batchers assert BATCH_VALID simultaneously, the lowest- index one wins (channel 0 beats channel 1 etc.). FR_READY routes only to the winning batcher's BATCH_READY input; non-winning batchers see BATCH_READY='0' and continue to hold their flush. |
| EBA-REQ-5 | behavioral | After the winner's BATCH_READY handshake, the arb re-evaluates on the next cycle. If another batcher is now the lowest-index winner (the previous one returned to ACCUM/IDLE), the new winner's batch is presented on FR_* immediately. No mid-frame switches — once FR_VALID is high, the bus contents are held stable until FR_READY rises. |
| EBA-REQ-10 | behavioral | 32 events all on channel 3 → exactly one capacity-flush batch from batcher[3] → FR_VALID rises with FR_DATALOGGER_ID=3, FR_PAYLOAD_WORDS=32, FR_TIMESTAMP=first event's clk_sys tick. An assembled wire buffer (FR_PAYLOAD + the constant header stamping) round-trips through sw.stream.zs_msg.parse_edge_batch with all 32 events recovered bit-for-bit. |
| EBA-REQ-11 | behavioral | Interleaved bursts: 16 events on channel 0 followed by 16 on channel 5, both within T_FLUSH_CYCLES idle. Two timer-flushes land sequentially on FR_*. Channel 0's batch flushes first (lowest priority index ties broken naturally by capacity event counter); channel 5's follows. Both round-trip cleanly through parse_edge_batch. |
| EBA-REQ-30 | behavioral | With G_CHANNEL_IDS set to a sparse global-id list (e.g. 1,2,3,6) and G_NUM_CHANNELS = the list length (4), the aggregator instantiates exactly that many DENSE batchers. An event with global device_id = 6 routes to the dense batcher that owns id 6 and flushes with FR_DATALOGGER_ID = 6 (the GLOBAL id, NOT the dense index 3). Each mapped id batches independently; no dead batchers exist for ids 0/4/5/7. Identity default (G_CHANNEL_IDS absent) reproduces the pre-feature device_id == batcher-index behaviour exactly. |
| EBA-REQ-40 | behavioral | The aggregator carries EXACTLY THREE declared register stages — the feature cuts of the PF-F0 critical cones at 100 MHz on MPFS095T-1 (cone slacks below are the PLACEROUTE layout engine's pinslacks ranking, used to pick the cuts; the signoff metric is SmartTime VERIFYTIMING — see timing closure documentation for the correction): an EV input stage (C_EBA_INPUT_PIPE_STAGES = 1, cutting the combinational f_event_timestamp fan-out into every batcher's TIMESTAMP_64 / state_r / payload_buf, pinslacks -5.5..-6.2 ns) and an FR output store-and-forward stage (C_EBA_OUTPUT_PIPE_STAGES = 1, cutting the 4 x G_N_MAX*32-bit payload mux into the framer's pre_payload_r and the merge's priority READY cone back into the batcher/emitter enables, the -5.5 ns pinslacks class the input stage alone left behind) — plus a registered arbitration grant (C_EBA_ARB_PIPE_STAGES = 1, cutting the residual -2.2 ns pinslacks BATCH_VALID -> priority arb -> capture enables/selects cone). Contract: (a) FR_VALID for a capacity flush rises exactly 3 cycles later than the pre-feature zero-stage aggregator — no more (an undeclared deeper pipe is also a break); (b) the timestamp a batcher stamps is the value LATCHED AT THE EV HANDSHAKE CYCLE — the stage registers the resolved event timestamp alongside the word, never re-samples the live TIMESTAMP_64 port a cycle late, so every captured anchor/delta is bit-identical to the unpipelined aggregator; (c) the stage re-arms in the cycle it drains, sustaining one event per cycle (EV_READY holds through a full-rate capacity burst); (d) the output stage acknowledges the winning batcher at CAPTURE (store-and-forward, one batch of buffering; per-batcher order and fixed-priority arbitration unchanged). Latency is producer-relative only; no captured value changes (DE25/Zynq baselines unchanged). |
| EBA-REQ-20 | behavioral | RST asserted mid-anything (events in flight, batches queued) clears all per-channel batchers' n_r to 0, drops FR_VALID immediately, and arms for fresh events. No half-flush leakage across the boundary. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  edge_batcher_aggregator["edge_batcher_aggregator"]
  edge_batcher_aggregator --> ___edge_batcher_ip_yml["../edge_batcher/ip.yml"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `0adfa226` on 2026-11-26.

- `edge_batcher_aggregator` routes edge events to `G_NUM_CHANNELS` per-channel batchers and forwards one finished batch at a time on the `FR_*` ports (edge_batcher_aggregator.vhd:70, 112-120, 275-301).
- Generic defaults: `G_NUM_CHANNELS` = 8, `G_N_MAX` = 32, `G_T_FLUSH_CYCLES` = 10000, `G_USE_EVENT_TIMESTAMP` = false, `G_CHANNEL_IDS` = x"00" (edge_batcher_aggregator.vhd:70-92).
- All logic runs on `CLK` with synchronous reset `RST` (edge_batcher_aggregator.vhd:340-343, 399-402, 433-436).

## Theory of Operation

Input routing:

- The channel id is read from `EV_WORD(31 downto 27)` (edge_batcher_aggregator.vhd:313).
- The id is mapped to a batcher index through the table `C_IDS` (edge_batcher_aggregator.vhd:154-162, 314).
- `C_IDS` is `G_CHANNEL_IDS` when its length is `G_NUM_CHANNELS*8`; otherwise it is the identity map 0 to `G_NUM_CHANNELS`-1 (edge_batcher_aggregator.vhd:138-151).
- An id with no batcher gets `EV_READY`='1' and is not stored, so the event is dropped (edge_batcher_aggregator.vhd:337-338, 347).
- A mapped event is stored in one shared input register with a one-hot batcher select (edge_batcher_aggregator.vhd:347-351).
- For a mapped id, `EV_READY` is '1' when the input register is empty or is read in the same cycle (edge_batcher_aggregator.vhd:332, 337).
- While the selected batcher holds `EV_READY`='0', the input register stays full and mapped events for every channel wait (edge_batcher_aggregator.vhd:320-332, 337).
- The stored event is presented to its batcher one cycle after the input handshake (edge_batcher_aggregator.vhd:291-292, 365-367).

Event timestamp:

- With `G_USE_EVENT_TIMESTAMP` true and `EV_WORD(26)`='0', the timestamp is built by `f_event_timestamp`; otherwise it is `TIMESTAMP_64` (edge_batcher_aggregator.vhd:270-272).
- `f_event_timestamp` takes bits 23..0 from `EV_WORD(23 downto 0)` and bits 63..24 from `TIMESTAMP_64` (edge_batcher_aggregator.vhd:257-260).
- Bits 63..24 are decremented by 1 when `EV_WORD(23 downto 0)` > `TIMESTAMP_64(23 downto 0)` and `TIMESTAMP_64(63 downto 24)` is not 0 (edge_batcher_aggregator.vhd:261-264).
- The timestamp is registered at the input handshake, one copy per batcher (edge_batcher_aggregator.vhd:354-356).

Arbitration and output:

- Fixed priority: the lowest batcher index with `BATCH_VALID`='1' and `BATCH_READY`='0' wins (edge_batcher_aggregator.vhd:382-397).
- The arbitration result is registered in `grant_valid_r` and `grant_sel_r` (edge_batcher_aggregator.vhd:399-410).
- The granted batch is captured when `grant_valid_r`='1' and the output register is empty or is read in the same cycle (edge_batcher_aggregator.vhd:430-431, 439-445).
- The captured batcher receives `BATCH_READY`='1' in the capture cycle (edge_batcher_aggregator.vhd:469-475).
- `FR_VALID` is `out_valid_r` while `RST`='0'; `out_valid_r` clears on `FR_READY`='1' when no new capture occurs (edge_batcher_aggregator.vhd:430, 446-447, 456).
- `FR_TIMESTAMP` = batch anchor, `FR_DATALOGGER_ID` = batch channel, `FR_PAYLOAD_WORDS` = batch count, `FR_PAYLOAD` = batch payload (edge_batcher_aggregator.vhd:441-445, 457-460).
- `FR_MSG_CLASS` = 0x00, `FR_MSG_TYPE` = 0x0601, `FR_FLAGS` = 0 (edge_batcher_aggregator.vhd:131-132, 463-465).

## Architecture

- Instantiated entity: `tich.edge_batcher`, one per index 0 to `G_NUM_CHANNELS`-1 in the for-generate `gen_batchers` (edge_batcher_aggregator.vhd:275-276, 301).
- Batcher i gets `G_CHANNEL_ID` = byte i of `C_IDS` (edge_batcher_aggregator.vhd:281).
- There is no FSM type in this file; control uses `in_valid_r`, `grant_valid_r` and `out_valid_r` (edge_batcher_aggregator.vhd:223, 237, 246).
- Input register stage: `in_valid_r`, `in_word_r`, `in_sel_r`, `in_ts_r` (edge_batcher_aggregator.vhd:223-226).
- `in_ts_r` carries the `syn_preserve` attribute (edge_batcher_aggregator.vhd:228-229).
- Grant register stage: `grant_valid_r`, `grant_sel_r` (edge_batcher_aggregator.vhd:246-247).
- Output register stage: `out_valid_r`, `out_ts_r`, `out_id_r`, `out_n_r`, `out_payload_r` (edge_batcher_aggregator.vhd:237-241).
- Constants `C_EBA_INPUT_PIPE_STAGES`, `C_EBA_ARB_PIPE_STAGES` and `C_EBA_OUTPUT_PIPE_STAGES` are each 1 and are not used by any logic in the file (edge_batcher_aggregator.vhd:210, 220-221).

## Items to confirm

- Flush latency: the comments state 3 cycles more than an unpipelined aggregator (edge_batcher_aggregator.vhd:34-35, 214-216); the latency constants do not drive logic, and the cycle count is not derived here.
