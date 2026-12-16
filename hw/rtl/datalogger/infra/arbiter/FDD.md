<!-- rr:fdd v1 ip=arbiter -->
# arbiter — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:b641dca419a1390c -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `arbiter` v1.0

## Canonical References

- **Requirements** — `requirements.yml`: ARB-REQ-1 (behavioral), ARB-REQ-2 (behavioral), ARB-REQ-10 (behavioral), ARB-REQ-11 (behavioral), ARB-REQ-20 (behavioral), ARB-REQ-21 (behavioral), ARB-REQ-22 (behavioral), ARB-REQ-30 (behavioral), … (+5 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 10 scalar port(s)
  - parameters: `G_FIFO_DEPTH`=9, `G_NUM_INPUTS`=4, `G_OUTPUT_FIFO`=1, `G_DATA_WIDTH`=C_INPUT_WIDTH
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: `../../../fifo/ip.yml`
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| ARB-REQ-1 | behavioral | Under RST='1' (active-high), DOUT_VALID stays low, all FULL bits stay low, all EMPTY bits stay high. Post-reset with no input traffic (DIN_VALID(i)=0 ∀i), DOUT_VALID remains low indefinitely (no spurious emissions). |
| ARB-REQ-2 | behavioral | One-hot invariant: the internal selector vector `sel_r` never collapses to all-zero — an assert in the RTL must trigger if it ever does. Verified indirectly via `DOUT_DATA`: every captured word decodes to a valid input index in [0, N-1] — a corrupt `sel_r` would surface as all-zero data or a sync-byte mismatch. Tested by perturbing reset timing and back-pressure to attempt to drive `sel_r` into an invalid state. |
| ARB-REQ-10 | behavioral | Single-source ordering: drive input k with a sequence of N distinct words. When all N have been read on DOUT (via the valid handshake with READY='1'), they appear in arrival order with no drops and no reordering. Tested with N up to G_FIFO_DEPTH pre-fill + back-to-back drain. |
| ARB-REQ-11 | behavioral | FIFO depth honoured: filling input k with 2^G_FIFO_DEPTH words asserts FULL(k); the (2^G_FIFO_DEPTH + 1)-th write while FULL(k)=1 is dropped (or held off by the wrapper logic), never silently overwriting prior contents. |
| ARB-REQ-20 | behavioral | Round-robin fairness across G_NUM_INPUTS sources, all continuously backpressure-free: over a measurement window of M output words (M ≫ G_NUM_INPUTS), each source contributes within ±1 of M/N words. Window M is at least 64*G_NUM_INPUTS to give the round- robin a chance to settle. |
| ARB-REQ-21 | behavioral | Adversarial fairness — sparse vs dense: source 0 drives one word every C cycles (sparse); sources 1..N-1 drive continuously (dense). Source 0 must still be granted its word within a bounded latency (at most 2*G_NUM_INPUTS cycles after the word appears in its FIFO). No starvation. |
| ARB-REQ-22 | behavioral | Skip-empty: when the currently selected input's FIFO is empty, the selector rotates without burning output bandwidth on a dead slot. Driving only source N-1 (all others empty) must produce back-to-back outputs at ≥1 word per G_NUM_INPUTS cycles (no idle stalls beyond the skip latency). |
| ARB-REQ-30 | behavioral | Back-pressure honoured: when READY='0', no new output is accepted. DOUT_VALID may stay high (the consumer hasn't taken the current word yet) but no FIFO is popped, the selector does not rotate on the unaccepted slot, and no data is lost. |
| ARB-REQ-31 | behavioral | Back-pressure resume: after a multi-cycle READY='0' window followed by READY='1', the next output appears within 1 cycle and the held-up data resumes in the same order it would have had without the stall. |
| ARB-REQ-40 | behavioral | EMPTY/FULL correctness per input: EMPTY(i)='1' iff FIFO(i) holds zero words; FULL(i)='1' iff FIFO(i) holds 2^G_FIFO_DEPTH words. Transitions track DIN writes and arbiter reads with one-cycle latency (FIFO sync register stage). |
| ARB-REQ-41 | behavioral | FIFO_CNT(i) tracks the FIFO occupancy. After N writes and M reads (M ≤ N), FIFO_CNT(i) = N - M (within ±1 for FWFT-counter timing). Wraparound is not allowed (FIFO_CNT saturates at the FIFO's max, never overflows back to zero). |
| ARB-REQ-50 | behavioral | ARB-REQ-1 + ARB-REQ-10 + ARB-REQ-20 + ARB-REQ-30 all hold for G_NUM_INPUTS ∈ {2, 3, 5, 8}. G_NUM_INPUTS=1 is a degenerate pass-through, tested separately for sanity but not blocking. |
| ARB-REQ-51 | behavioral | G_OUTPUT_FIFO ∈ {0, 1} both pass the core suite (ARB-REQ-1, 10, 20, 30). G_OUTPUT_FIFO=0 disables the chaining FIFO and routes the mux output directly to DOUT — back-pressure semantics differ slightly (READY gates the mux pop), test must handle both. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  arbiter["arbiter"]
  arbiter --> _________fifo_ip_yml["../../../fifo/ip.yml"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `0adfa226` on 2026-11-26.

- `arbiter` merges `G_NUM_INPUTS` input streams into one output stream by round-robin selection (arbiter.vhd:36, 47-51, 179-195).
- Each input has its own `fifo_sync` instance (arbiter.vhd:104-140).
- `G_OUTPUT_FIFO` > 0 adds a `fifo_sync` between the selector and `DOUT_DATA`; `G_OUTPUT_FIFO` = 0 connects the selector to `DOUT_DATA` directly (arbiter.vhd:37, 200-249).
- `G_DATA_WIDTH` defaults to `C_INPUT_WIDTH` (arbiter.vhd:38), which equals `C_DATALOGGER_MSG_WIDTH` (../../../pkg/arbiter_pkg.vhd:26), which is 32 (../../../pkg_ip/datalogger/datalogger_pkg.vhd:42).

## Theory of Operation

### Input side

- Input `i` uses slice `(i + 1) * G_DATA_WIDTH - 1 downto i * G_DATA_WIDTH` of `DIN_DATA` (arbiter.vhd:105).
- A word is written when `DIN_VALID(i)` = '1', `FULL(i)` = '0' and the FIFO is not reset-busy (arbiter.vhd:114).
- The arbiter has no per-input ready output; a word offered while `FULL(i)` = '1' is not written (arbiter.vhd:42-60, 114).
- `EMPTY(i)`, `FULL(i)` and `FIFO_CNT(i)` come from input FIFO `i` (arbiter.vhd:137-139).

### Selection

- `sel_r` is a one-hot register that starts at bit 0 after `RST` (arbiter.vhd:68, 92, 182-183).
- `sel_index` is the index of the set bit of `sel_r` (arbiter.vhd:147-155).
- `mux_valid` = '1' when the selected FIFO is not empty and no input FIFO is reset-busy (arbiter.vhd:142, 164).
- `accept_word` = `mux_valid and ready_int`; it pops the selected FIFO (arbiter.vhd:165, 168-170).
- `sel_r` rotates by one position after an accepted word or while the selected FIFO is empty (arbiter.vhd:185-189).
- Rotation order is 0, 1, ..., `G_NUM_INPUTS` - 1, then 0 (arbiter.vhd:186, 188).
- `sel_r` moves one position per clock, so each empty input passed costs one cycle (arbiter.vhd:179-189).
- `sel_r` holds while a word is valid and `ready_int` = '0' (arbiter.vhd:185-189).
- `sel_r` holds while any input FIFO is reset-busy (arbiter.vhd:184).
- An assertion reports an error if `sel_r` becomes all-zero (arbiter.vhd:191-193).

### Output side, `G_OUTPUT_FIFO` > 0

- `accept_word` writes the selected word into the output FIFO (arbiter.vhd:210-211).
- `ready_int` = `not fifo_out_full` (arbiter.vhd:213).
- The output FIFO is read when `READY` = '1' and it is not empty (arbiter.vhd:212).
- `DOUT_VALID` = `not fifo_out_empty`; `DOUT_EMPTY` and `DOUT_FULL` are the output FIFO flags (arbiter.vhd:235-238).

### Output side, `G_OUTPUT_FIFO` = 0

- `ready_int` = `READY and not fifos_busy` (arbiter.vhd:243).
- `DOUT_DATA` is the selected FIFO output (arbiter.vhd:163, 244).
- `DOUT_VALID` = `mux_valid and ready_int`, so it is '0' while `READY` = '0' (arbiter.vhd:245).
- `DOUT_EMPTY` = `not mux_valid` and `DOUT_FULL` = '0' (arbiter.vhd:246-247).

## Architecture

- Instances: `i_fifo_in` (`tich.fifo_sync`) per input, and `i_fifo_out` (`tich.fifo_sync`) when `G_OUTPUT_FIFO` > 0 (arbiter.vhd:116, 200, 215).
- Both FIFO kinds use `G_FIFO_DEPTH`, `G_DATA_WIDTH` and `G_FIFO_FWFT` = `C_ARB_FIFO_FWFT` = 1 (arbiter.vhd:69, 117-122, 216-221).
- `fifo_sync` holds `2**G_FIFO_DEPTH` words (../../../fifo/fifo_sync.vhd:7-8, 46); the default `G_FIFO_DEPTH` = 9 gives 512 (arbiter.vhd:35).
- `fifo_sync` with `G_FIFO_FWFT` = 1 drives `DOUT` straight from the FIFO, first-word fall-through (../../../fifo/fifo_sync.vhd:136-138).
- The only clocked process is `PR_SEL` (arbiter.vhd:179-195).
- No state-machine type is declared; the selector state is the one-hot vector `sel_r` (arbiter.vhd:75-97).
- The output FIFO `RST_BUSY` is left open and its `DATA_CNT` signal is not read (arbiter.vhd:207, 231-232).

## Items to confirm

- Whether every producer checks `FULL(i)` before it drives `DIN_VALID(i)`; a word offered to a full input FIFO is not written (arbiter.vhd:114).
- With `G_OUTPUT_FIFO` = 0, `DOUT_VALID` depends on `READY` in the same cycle; whether each consumer of that mode accepts this (arbiter.vhd:243-245).
