<!-- rr:fdd v1 ip=fifo_sync -->
<!-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# fifo_sync — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:d112d64e2e62bb61 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `fifo_sync` v0.1

## Canonical References

- **Requirements** — `requirements.yml`: FIFO-REQ-1 (behavioral), FIFO-REQ-2 (behavioral), FIFO-REQ-3 (behavioral), FIFO-REQ-4 (negative), FIFO-REQ-5 (behavioral), FIFO-REQ-6 (negative), FIFO-REQ-7 (negative)
- **Interfaces** — `requirements.yml` port_contract:
  - 12 scalar port(s)
  - parameters: `G_FIFO_DEPTH`=6, `G_FIFO_WIDTH`=32, `G_FIFO_FWFT`=1, `G_FULL_SLACK`=6, `G_EMPTY_SLACK`=6, `G_DEBUG_TRACES`=0, `G_CALLER_NAME`=not defined
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| FIFO-REQ-1 | behavioral | With G_FIFO_FWFT=1, words written with WR_EN=1 come out on DOUT in write order: while EMPTY=0, DOUT shows the oldest stored word without a read, and RD_EN=1 on a rising edge of CLK removes it. |
| FIFO-REQ-2 | behavioral | With G_FIFO_FWFT=0, DOUT is 0 after a rising edge of CLK with RST=1. Otherwise DOUT changes only on the rising edge of CLK that samples RD_EN=1 while EMPTY=0; it then shows the oldest stored word, and words come out in write order. |
| FIFO-REQ-3 | behavioral | RST_BUSY is 1 while RST=1, with no rising edge of CLK needed, and, when RST=1 at a rising edge of CLK, falls on the fourth rising edge of CLK after RST falls. While RST_BUSY=1, FULL=0, EMPTY=1, PROG_FULL=0, PROG_EMPTY=1 and DATA_CNT=0. The FIFO is cleared only by RST=1 at a rising edge of CLK: after RST_BUSY falls from such a reset the FIFO holds no word. A pulse of RST that covers no rising edge raises RST_BUSY and the status values above only while RST=1; it neither starts nor reloads the four-edge window, and the stored words stay. |
| FIFO-REQ-4 | negative | WR_EN has no effect while RST_BUSY=1: a word written then is not stored, so after RST_BUSY falls from a reset that covered a rising edge, EMPTY=1 and DATA_CNT=0. |
| FIFO-REQ-5 | behavioral | DATA_CNT, FULL and PROG_FULL follow a write-side count W; EMPTY and PROG_EMPTY follow a read-side count R. Outside reset-busy, a write is accepted on a rising edge when WR_EN=1 and W < 2**G_FIFO_DEPTH, and a read when RD_EN=1 and R > 0 (both before the edge). On each rising edge W changes by +1 for a write accepted on that edge and -1 for a read accepted on the previous edge; R changes by -1 for a read accepted on that edge and +1 for a write accepted on the previous edge. Both terms apply together and can cancel. DATA_CNT = W; FULL=1 when W = 2**G_FIFO_DEPTH; PROG_FULL=1 when W >= 2**G_FIFO_DEPTH - G_FULL_SLACK; EMPTY=1 when R = 0; PROG_EMPTY=1 when R <= G_EMPTY_SLACK. After a clock with no accepted request, W = R = the number of stored words. |
| FIFO-REQ-6 | negative | A write with WR_EN=1 on a rising edge while FULL=1 is not accepted: it changes neither count (the FIFO-REQ-5 update for a read accepted on the previous edge still applies), and the words read out afterwards are the stored words in write order, without the rejected word. |
| FIFO-REQ-7 | negative | A read with RD_EN=1 on a rising edge while EMPTY=1 is not accepted: it changes neither count (the FIFO-REQ-5 update for a write accepted on the previous edge still applies), and the next word read out is the oldest word written and not yet read. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  fifo_sync["fifo_sync"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `a619c8fe` on 2026-12-04.

`fifo_sync` is the project's synchronous FIFO boundary (`hw/rtl/fifo/fifo_sync.vhd`). The storage and level logic is the
registry package `open-logic/olo_base_fifo_sync` 4.4.1 (library `olo`, pinned by `ip.lock`). The boundary keeps the
interface the datalogger and responder RTL use: depth as an address width, PROG_FULL and PROG_EMPTY slack generics, a
four-clock reset-busy window, and a choice of first-word fall-through or registered read.

| Item | Value | Source |
|---|---|---|
| Entity | `fifo_sync`, architecture `rtl` | `fifo_sync.vhd:23`, `:50` |
| Language | VHDL-2008 | `fifo_sync.vhd:4` |
| Library | `tich` | `ip.yml` |
| Dependency | `open-logic/olo_base_fifo_sync` `^4.4.1` (resolved 4.4.1) | `ip.yml`, `ip.lock` |
| Instances in the project | `i_tx_fifo` (`i2c_injector`, `spi_injector`), `i_fifo_in` and `i_fifo_out` (`arbiter`), `i_fifo_buffer` (`edge_datalogger`, `uart_datalogger`, `uart_playback`) | grep of `entity tich.fifo_sync` |

## Theory of Operation

### Generics

| Generic | Default | Meaning | Source |
|---|---|---|---|
| `G_FIFO_DEPTH` | 6 | Address width. The FIFO holds `2**G_FIFO_DEPTH` words. Must be at most 30. | `:25`, `:51`, `:74-76` |
| `G_FIFO_WIDTH` | 32 | Word width. | `:26` |
| `G_FIFO_FWFT` | 1 | 1: first-word fall-through. 0: registered read. Any other value fails elaboration. | `:27`, `:77-79` |
| `G_FULL_SLACK` | 6 | PROG_FULL threshold distance from full. Range 0 to `2**G_FIFO_DEPTH`. | `:28`, `:80-82` |
| `G_EMPTY_SLACK` | 6 | PROG_EMPTY threshold. Range 0 to `2**G_FIFO_DEPTH`. | `:29`, `:83-85` |
| `G_DEBUG_TRACES` | 0 | 1: two elaboration notes (caller name, word count). | `:30`, `:87-90` |
| `G_CALLER_NAME` | "not defined" | Text for the debug note. | `:31` |

### Reset and reset-busy

| Item | Behaviour | Source |
|---|---|---|
| `RST` | Active high. Synchronous for the reset-busy pipe, the open-logic core and the registered DOUT; it also reaches `RST_BUSY` combinationally. | `:92-101`, `olo_base_fifo_sync.vhd:171-184`, `:156` |
| `rstPipe_r` | 4 bits; all set to 1 on a rising edge of `CLK` that samples `RST = '1'`; shifts in a 0 on each rising edge of `CLK` after release. | `:71`, `:92-101` |
| `RST_BUSY` | 1 while `RST = '1'` or `rstPipe_r /= "0000"`: from `RST` rising (a combinational path, no clock needed) to the fourth rising edge after `RST` falls from a reset that covered a rising edge. | `:103-104` |
| Reset input domain | The core is emptied only by `RST = '1'` at a rising edge. A pulse of `RST` that covers no rising edge raises `RST_BUSY` and masks the status only while `RST = '1'`; it starts no four-edge window and does not reset the core, so stored words remain (FIFO-REQ-3). | `:92-104`, `olo_base_fifo_sync.vhd:171-184` |
| Request gating | `WR_EN` and `RD_EN` reach the core only while `RST_BUSY = '0'`. The read gate has no observable effect: the core resets on the first rising edge with `RST = '1'` and writes are blocked until `RST_BUSY` falls, so the FIFO holds no word on any edge where the read gate applies. After an `RST` pulse that covers no rising edge the core keeps its words and the gate blocks their reads only while `RST = '1'`. | `:108-109`, `olo_base_fifo_sync.vhd:171-184` |
| Status masking | While `RST_BUSY = '1'`: `FULL = '0'`, `EMPTY = '1'`, `PROG_FULL = '0'`, `PROG_EMPTY = '1'`, `DATA_CNT = 0`, and in FWFT mode `DOUT = 0`. The core resets only on a clock edge (`olo_base_fifo_sync.vhd:171-175`), so the mask also covers the time between `RST` rising and that edge. | `:142-149` |

### Status outputs (outside reset-busy)

The open-logic core keeps a write-side level (`WrLevel`) and a read-side level (`RdLevel`). A write raises `WrLevel` at
its edge and `RdLevel` one edge later; a read lowers `RdLevel` at its edge and `WrLevel` one edge later
(`olo_base_fifo_sync.vhd:96-146`). When a request is accepted on the edge after an opposite one, both updates apply on
that edge, so `DATA_CNT` can fall on the edge of a rejected write and stay on the edge of a rejected read.

| Output | Value | Source |
|---|---|---|
| `DATA_CNT` | `WrLevel` (the core's `In_Level`), width `G_FIFO_DEPTH + 1` | `:146`, `olo:169` |
| `FULL` | 1 when `WrLevel = 2**G_FIFO_DEPTH` | `:142`, `olo:112-118` |
| `PROG_FULL` | 1 when `WrLevel >= 2**G_FIFO_DEPTH - G_FULL_SLACK` | `:116`, `:144`, `olo:124-128` |
| `EMPTY` | 1 when `RdLevel = 0` | `:143`, `olo:148-154` |
| `PROG_EMPTY` | 1 when `RdLevel <= G_EMPTY_SLACK` | `:118`, `:145`, `olo:156-160` |

A write while `WrLevel = 2**G_FIFO_DEPTH` is not stored, and a read while `RdLevel = 0` is not performed
(`olo:96`, `olo:132`).

### Read modes

| `G_FIFO_FWFT` | DOUT | Source |
|---|---|---|
| 1 | The core's `Out_Data`: the oldest stored word while `EMPTY = '0'`. `RD_EN = '1'` on a rising edge removes it. | `:148-150` |
| 0 | A register, 0 after reset. It loads the oldest stored word on the rising edge that samples `RD_EN = '1'` while the core is not empty, and holds otherwise. | `:152-165` |

## Architecture

```
            +------------------------------ fifo_sync ------------------------------+
 RST ------>| pr_reset_busy (rstPipe_r, 4 bits) + RST --> RST_BUSY                          |
            |        | rstBusyInt                                                    |
 WR_EN ---->| AND not busy --> In_Valid  +-------------------------+                 |
 DIN ------>| -----------------> In_Data | olo_base_fifo_sync      |--> status mask -|--> FULL, EMPTY, PROG_FULL,
 RD_EN ---->| AND not busy --> Out_Ready| (i_fifo, library olo)   |                 |    PROG_EMPTY, DATA_CNT
 CLK ------>| -------------------------->| Depth 2**G_FIFO_DEPTH   |--> Out_Data --->|--> DOUT (FWFT: masked;
            |                            +-------------------------+                 |    registered: pr_register_dout)
            +----------------------------------------------------------------------+
```

| Part | Role | Source |
|---|---|---|
| `pr_reset_busy` | Reset-busy pipe | `:92-104` |
| `i_fifo` | `olo.olo_base_fifo_sync`: `Depth_g = 2**G_FIFO_DEPTH`, `AlmFullLevel_g = 2**G_FIFO_DEPTH - G_FULL_SLACK`, `AlmEmptyLevel_g = G_EMPTY_SLACK`, `RamStyle_g = "auto"`, `RamBehavior_g = "RBW"`, `ReadyRstState_g = '0'`. `In_Ready` and `Out_Valid` are left open. | `:111-138` |
| `GEN_FWFT` | DOUT from the core, masked during reset-busy | `:148-150` |
| `GEN_REGISTERED_READ` | `pr_register_dout` | `:152-165` |

Verification: `hw/sim/cocotb/tests/fifo/test_fifo_sync_contract.py` (FWFT build) and
`test_fifo_sync_registered.py` (registered build), run with `rr sim run --ip hw/rtl/fifo <module>`. The generics of
each module are set in `ip.yml` under `build.simulation.tests`. Each test checks the elaborated generics before
driving the DUT.

The port declaration gives `DATA_CNT` a default of all zeros (`:45`); the concurrent assignment at `:146` drives it,
so the default has no effect.

## Items to confirm

None.
