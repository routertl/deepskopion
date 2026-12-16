<!-- rr:fdd v1 ip=eye_xb -->
# eye_xb — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:60d64b4d425686e0 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `eye_xb` v0.1

## Canonical References

- **Requirements** — `requirements.yml`: EYE-XB-REQ-1 (behavioral), EYE-XB-REQ-2 (behavioral), EYE-XB-REQ-3 (negative), EYE-XB-REQ-4 (negative), EYE-XB-REQ-5 (negative), EYE-XB-REQ-6 (behavioral), EYE-XB-REQ-7 (negative), EYE-XB-REQ-8 (behavioral), … (+1 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - 11 scalar port(s)
  - parameters: `G_ORDER`=7, `G_LOCK_OK`=32, `G_CNT_W`=48
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — no `ip.yml`: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| EYE-XB-REQ-1 | behavioral | eye_tx with EN='1' drives one PRBS7 bit (x^7 + x^6 + 1, all-ones seed after RST) per CLK on TX_O; the first 24 bits after RST are 000000100000110000101000. With EN='0' TX_O holds its last bit. |
| EYE-XB-REQ-2 | behavioral | Through a cable that delivers every data bit intact (lane delays only), a START with BIT_TARGET=N on the slave ends with DONE=1, BUSY=0, LOCKED=1, ERR_COUNT=0 and N - G_ORDER - G_LOCK_OK <= BIT_COUNT <= N - G_LOCK_OK (the checker fills its history in at most G_ORDER run cycles, locks after G_LOCK_OK consecutive matches and counts only after lock), whatever phase of the master's PRBS period the measurement starts on. |
| EYE-XB-REQ-3 | negative | A stuck data lane never reports a lock: with RX_PIN held at 0 (the LFSR's all-zero lock-up state) or held at 1 while the forwarded clock keeps running, LOCKED is 0 at every CLK edge of the measurement, and it ends with DONE=1, LOCKED=0 and BIT_COUNT=0. |
| EYE-XB-REQ-4 | negative | After DONE the counters are frozen: whatever the data lane then delivers (a valid PRBS stream or bit errors), ERR_COUNT and BIT_COUNT do not change until the next START. Before DONE, bit errors on the lane after lock are counted in ERR_COUNT. |
| EYE-XB-REQ-5 | negative | A START rising edge while BUSY=1 (in the arm cycles or the run) does not restart, extend or shorten the running measurement; BUSY falls on the edge DONE rises, and DONE rises at exactly the (C_ARM_CYCLES + BIT_TARGET)-th rising edge of CLK after the edge that samples the first START high (C_ARM_CYCLES = 8 checker-reset cycles, then BIT_TARGET run cycles). |
| EYE-XB-REQ-6 | behavioral | With a cable whose data is invalid within +-200 ps of each data edge as it reaches the slave, an IDELAY sweep of taps 0..31 marks the taps whose sample instant falls inside that window as errored (ERR_COUNT > 0 or LOCKED=0) and every other tap clean (LOCKED=1, ERR_COUNT=0). A planted clock-minus-data skew of 1380 ps puts the errored taps at 8..12 (600 ps intrinsic + 78 ps per tap of the 7-series IDELAYE2 sim model); a skew of 2160 ps puts them at 18..22. A bench that finds the window at one skew only does not satisfy this requirement. |
| EYE-XB-REQ-7 | negative | idelay_scan's TAP_OUT reports the tap the delay line holds: 0 after reset and the TAP value of the last LD pulse. A change of TAP without LD never changes TAP_OUT, so a sweep row judged by TAP_OUT cannot claim a tap that was never loaded. The classic_xb slave reports it in EYE_STATUS[9:5] through a 2-FF synchroniser. |
| EYE-XB-REQ-8 | behavioral | The master's bit clock (clk_mmcm_xilinx, DRP sequencer clk_drp): after every RST release, with no RECONFIG, clk_drp writes the MMCM profile that FREQ_SEL names (PowerReg 0x28 <- 0xFFFF, then CLKOUT0 and CLKOUT1 ClkReg1 and ClkReg2 by read-modify-write; FREQ_SEL 0 is D = 10: 0x145 into the ClkReg1 data bits, EDGE = 0) and then sets LOCKED = 1 with BUSY = 0, within 64 CLK cycles after RST falls with G_LOCK_CYCLES = 8 and a DRP slave that answers each access after 1 cycle. The wrapper's LOCKED is this signal AND the MMCM's own LOCKED. |
| EYE-XB-REQ-9 | negative | A fabric RST does not restore the MMCM's DRP-written counters, so after a RECONFIG to another profile, an RST with FREQ_SEL 0 never gives LOCKED = 1 before the five profile-0 writes that follow the release. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  eye_xb["eye_xb"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against the RTL of this change on top of `da1fe47d` on 2026-12-05.

eye_xb is the cross-board eye pair: a PRBS bit-error measurement across a cable between two boards.

| Side | Entity | Function |
|---|---|---|
| Master | `eye_tx` | `prbs_gen` (x^7 + x^6 + 1 for G_ORDER 7, all-ones seed): one registered bit per CLK on TX_O while EN = '1'; TX_O holds its last bit while EN = '0'. CLK is the bit clock forwarded to the slave on its own lane. |
| Master clock | `clk_mmcm_xilinx` + `clk_drp` | The MMCM that makes the master's bit clock. `clk_drp` writes the profile FREQ_SEL names over the DRP port after every RST release and on each RECONFIG rising edge; LOCKED = the sequencer's lock AND the MMCM's LOCKED. |
| Slave | `idelay_scan` + `eye_rx` | The data lane passes `idelay_scan` (TAP 0..31) and reaches `eye_rx` as RX_I; `eye_rx` runs one measurement per START rising edge with `prbs_check` and reports LOCKED, ERR_COUNT and BIT_COUNT. |

Sweeping TAP and measuring at each tap gives the error window of the link (the eye's timing axis).

## Theory of Operation

`eye_rx` FSM, one clock domain (CLK = the forwarded bit clock; FSM and checker share it, so no CDC is inside the entity):

| State | BUSY | Checker | Exit |
|---|---|---|---|
| S_IDLE / S_DONE | 0 | enabled = 0, counters held | START rising edge (registered edge detect): load BIT_TARGET, clear DONE, go to S_ARM |
| S_ARM | 1 | held in reset (counters and lock cleared) | after C_ARM_CYCLES = 8 cycles: S_RUN, or S_DONE when BIT_TARGET = 0 |
| S_RUN | 1 | enabled every cycle | after BIT_TARGET cycles: DONE = 1 and S_DONE on the same edge |

- A START while S_ARM or S_RUN is ignored.
- DONE rises on the (C_ARM_CYCLES + BIT_TARGET)-th CLK edge after the edge that samples START high; BUSY falls on that edge.
- `prbs_check` predicts each received bit from the last G_ORDER bits with the generator's taps. It locks after G_LOCK_OK consecutive correct predictions; an all-zeros history (a lane stuck low) does not count toward lock. A lane stuck high mismatches every bit and never locks.
- BIT_COUNT and ERR_COUNT count only after lock and only while enabled. For a clean lane, a BIT_TARGET = N run ends with N - G_ORDER - G_LOCK_OK <= BIT_COUNT <= N - G_LOCK_OK.
- One bit error on the lane gives 3 counted errors: the wrong bit mismatches on arrival, and again at each of the two taps that later use it in a prediction.

### Master bit clock after reset

| Event | `clk_drp` action | LOCKED |
|---|---|---|
| Configuration, RST release | XAPP888 sequence for the FREQ_SEL value present then: PowerReg 0x28 <- 0xFFFF, CLKOUT0 and CLKOUT1 ClkReg1/ClkReg2 read-modify-write, MMCM held in reset during the accesses, then G_LOCK_CYCLES relock floor | 0 until the floor ends, then 1 |
| RECONFIG rising edge while idle | Same sequence for the current FREQ_SEL | 0, then 1 |
| RECONFIG rising edge during a sequence | Kept; at the end of the relock floor the next sequence starts with the FREQ_SEL value present then | stays 0 until that sequence ends |
| DRP slave never answers | Waits in the access | 0 |

- A fabric RST does not restore the MMCM's DRP-written counters (only reconfiguration or GSR does). After a RECONFIG to profile N the MMCM keeps profile N through RST, so the sequence after RST rewrites the profile FREQ_SEL names before LOCKED rises.
- LOCKED = 1 after a reset therefore means the profile FREQ_SEL names was written and the MMCM relocked.
- With G_LOCK_CYCLES = 8 and a 1-cycle DRP slave, LOCKED rises 49 CLK cycles after RST falls (simulation); the requirement bound is 64.

## Architecture

| File | Role |
|---|---|
| `eye_tx.vhd` | Master: wraps `prbs_gen` (TX_O, DBG_TX_SR) |
| `eye_rx.vhd` | Slave: measurement FSM + `prbs_check` (BUSY, DONE, LOCKED, ERR_COUNT, BIT_COUNT, DBG_RX_SR) |
| `prbs_gen.vhd`, `prbs_check.vhd` | Generator and self-synchronising checker, shared with `eye_engine` (the single-board eye) |
| `clk_drp.vhd` | Master clock: DRP sequencer (BUSY, LOCKED, MMCM_RST), started after RST and by RECONFIG |
| `clk_mmcm_xilinx.vhd` | Master clock: MMCME2_ADV + `clk_drp`; LOCKED = sequencer lock AND MMCM LOCKED |
| `idelay_scan.vhd` | Input delay: architecture `xilinx` (IDELAYE2 + IDELAYCTRL, 600 ps intrinsic + 78 ps per tap in simulation), architecture `model` (behavioural) |
| `hw/sim/tb_eye_xb.vhd` | Two-board testbench: `eye_tx` on CLK_TX, `idelay_scan` + `eye_rx` on CLK_RX; TX_O and RX_PIN are separate ports |

The cable (lane delays, the invalid window around each data edge, a stuck lane) is modelled outside the RTL, in `hw/sim/cocotb/tests/eye/test_eye_xb.py`, so the slave sees only what the cable delivers. The master and slave board images (pins, regbank, REA probe map) are not in this IP yet.

## Items to confirm

- Board images for the pair: master data on Y14 with the forwarded clock on U14, slave clock into an SRCC BUFG. Not built or measured on a board.
