<!-- rr:fdd v1 ip=responder -->
<!-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# responder — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:102ad766ed13cb83 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `responder` v0.1

## Canonical References

- **Requirements** — `requirements.yml`: I2C-INJ-REQ-1 (behavioral), I2C-INJ-REQ-2 (behavioral), I2C-INJ-REQ-3 (behavioral), I2C-INJ-REQ-4 (behavioral), I2C-INJ-REQ-5 (behavioral), I2C-INJ-REQ-6 (behavioral), I2C-INJ-REQ-7 (behavioral), RESP-REQ-3 (behavioral), … (+7 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 14 scalar port(s)
  - parameters: `G_FIFO_DEPTH`=6, `G_FIFO_FWFT`=1, `G_CLK_FREQ_HZ`=100_000_000
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: `../fifo/ip.yml`
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| I2C-INJ-REQ-1 | behavioral | A master read at the address configured via CONTROL[7:1] returns the bytes the PS pushed into DATAIN, in FIFO order. The slave drives SDA_T='0', SDA_O=byte_bit per SCL edge while transmitting. |
| I2C-INJ-REQ-2 | behavioral | Each data byte the slave sends from the FIFO consumes exactly one entry, taken on the clk_sys edge that decides the byte (I2C-INJ-REQ-6), whether the master then ACKs or NACKs it; a 0xFF fallback byte (I2C-INJ-REQ-6) consumes none. After the master NAKs the last byte, the FIFO head is the next unsent entry. |
| I2C-INJ-REQ-3 | behavioral | A master read at an unmatched address does NOT consume any FIFO entry. STATUS[fifo_empty] and STATUS[fifo data count] are unchanged across the failed transaction. |
| I2C-INJ-REQ-4 | behavioral | DATAIN writes with DATAIN_VLD='1' and ENABLE='1' push the low 8 bits of DATAIN into the TX FIFO; STATUS[data count] increments; STATUS[fifo_empty] clears. G_FIFO_FWFT must be 1 (a first-word-fall-through TX FIFO): the slave takes the FIFO head on the clock edge that pops it. Any other value fails elaboration. G_FIFO_DEPTH must be 3 to 11: STATUS packs the G_FIFO_DEPTH + 1 bit data count into [G_FIFO_DEPTH + 3 : 3], below drain_busy at bit 15, and the TX FIFO's PROG_FULL slack of 6 needs at least 2^3 entries. Any other depth fails elaboration. |
| I2C-INJ-REQ-5 | behavioral | The drain request is CONTROL[9] AND ENABLE; a drain starts on its rising edge (i2c_injector.vhd:226-227): c = 1 is the first clk_sys edge that samples the request 1 after a sample of 0, whether CONTROL[9] or ENABLE rose last. CONTROL[9] raised while ENABLE is 0 starts no drain; ENABLE raised later while CONTROL[9] is still 1 starts one. CONTROL[9] is a register bit that software clears; the drain itself acts once per request edge, through a one-cycle internal pulse registered on c = 1. The drain-start edge is c = 2, the clk_sys edge after c = 1. Bytes written before the drain-start edge are never sent, except a byte whose first bit the slave has already driven (taken on the SCL falling edge that starts it, I2C-INJ-REQ-6), which completes; a DATAIN write accepted on or after the drain-start edge is kept and counted. From the drain-start edge STATUS[data count] counts only those writes (each at the latest one edge after its strobe), and STATUS[fifo_empty] is '1' exactly when that count is 0: with no such write, STATUS[fifo_empty] returns to '1' and the data count to 0 within ≤2 clk_sys cycles of CONTROL[9]. A DATAIN write the FIFO does not accept (its reset-busy window after RST) is not counted. STATUS[15] (drain_busy) is 0 only when the next counted byte, if any, is offered to the slave: it is 1 while the drained bytes leave the FIFO (one per clk_sys cycle; with c = 1 the drain request's rising edge as above, the discards end by c = 2^G_FIFO_DEPTH + 2) and for the one edge after a write into an empty FIFO, so it first reads 0 by c = 2^G_FIFO_DEPTH + 3 (one edge after the discards end when a write lands on the last discard edge). A rising edge of the drain request sampled while a drain is pending starts a new drain: that edge is its c = 1, its drain-start edge applies to every write before it, and both deadlines count from it. A byte written while drain_busy is 1 is counted. For a kept byte, w is the clk_sys edge that samples its DATAIN strobe. The TX FIFO raises its read level on the edge after it accepts a write, and EMPTY follows that level (open-logic olo_base_fifo_sync 4.4.1, olo_base_fifo_sync.vhd:103 and :142-143, EMPTY at :148-153; fifo_sync.vhd:136), so a kept byte is never offered before w + 1. The first byte the drain keeps is offered no later than max(c = 2^G_FIFO_DEPTH + 3, w + 1); every byte decided while the drain blocks it (discards pending, or that byte not yet offered) is 0xFF (I2C-INJ-REQ-6), so for a first kept byte written by c = 2^G_FIFO_DEPTH + 2, with byte decisions T clk_sys cycles apart, at most ceil((2^G_FIFO_DEPTH + 3) / T) bytes decided from c = 1 on are 0xFF before it. Each later kept byte is offered no later than max(t, w + 1), where t is the clk_sys edge on which the slave takes its predecessor (taken with ACK or NACK alike): written before t, it is offered from t itself (the first-word-fall-through FIFO presents the next word right after the pop edge); written on t or later, from w + 1. Kept bytes go out whole and in FIFO order; a byte decided while no kept byte is offered is 0xFF (I2C-INJ-REQ-6). Software that needs the next byte read to carry a written byte waits for STATUS[15] = 0. |
| I2C-INJ-REQ-6 | behavioral | A data byte of a master read at the configured address is decided on the clk_sys edge at which the slave detects the SCL falling edge that starts its first bit (the SCL input passes a 2-FF synchroniser and an edge detector, so that edge follows the pin edge by a fixed number of clk_sys edges, 3 in simulation); a byte the FIFO offers to the slave on that edge is sent. If the FIFO offers no byte on that edge (it is empty, or its next byte is still behind a drain's pending discards, I2C-INJ-REQ-5), the slave returns 0xFF (SDA released for all eight bits), consumes no entry and sets STATUS[slave_error] from the next clk_sys edge (the error pulse is registered); on that edge the error wins over a drain clear of the sticky bit, and RST clears it over both. A drain clear on the decision edge itself clears the earlier errors first, so STATUS[slave_error] reads 0 on that one edge and 1 from the next: software reading STATUS on that single edge can see 0, by design. A byte pushed after that edge stays queued and is returned whole, MSB first, by the first byte decided while the FIFO offers it (the next byte read, unless a drain's pending discards still hold it back; I2C-INJ-REQ-5 bounds that). A byte is never sent partly or shifted, and never consumed without being sent, except when a disable (CONTROL[0] falling) or RST aborts it in flight: the slave then releases SDA, the master reads the rest of that byte as 1s, and a byte already taken from the FIFO is lost. During the 0xFF byte the slave drives nothing, so a STOP or a repeated START from the master is recognised as on an idle bus. |
| I2C-INJ-REQ-7 | behavioral | Bus-wedge recovery. If a master abandons a read mid-byte (no clean STOP) while the slave is driving SDA low, and SCL then idles HIGH, the free-running SCL timeout must return the FSM to I2C_WAIT_START AND release SDA (SDA_T='1'). The slave must never hold SDA low while waiting for a START — otherwise the open-drain bus wedges into permanent EAGAIN, unrecoverable in software. |
| RESP-REQ-3 | behavioral | A master read replayed with the SCL cadence recorded on the board, from a passing capture and from the capture of a read that failed before the inactivity-watchdog fix, returns the injector's bytes DE AD BE EF unchanged. |
| SPI-INJ-REQ-1 | behavioral | With CS_N='0' and 8 SCLK cycles applied (mode 0), MISO returns the MSB-first bits of the first FIFO byte pushed via DATAIN. |
| SPI-INJ-REQ-2 | behavioral | A multi-byte transaction (CS_N='0' for N×8 SCLK cycles) returns the first N FIFO entries on MISO in FIFO order. |
| SPI-INJ-REQ-3 | behavioral | CS_N='1' (idle) holds MISO_T='1' (Hi-Z). The bus is released between transactions; the slave is silent. |
| SPI-INJ-REQ-4 | behavioral | DATAIN writes with DATAIN_VLD='1' and ENABLE='1' push the low 8 bits of DATAIN into the TX FIFO; STATUS[data count] increments; STATUS[fifo_empty] clears. |
| SPI-INJ-REQ-5 | behavioral | With the FIFO empty, a master transaction reads zeros on MISO (no-data default). Behaviour pinned by this REQ for the v0.1 baseline. |
| SPI-INJ-REQ-6 | behavioral | MOSI bytes received during a transaction are exposed on the SPI_RX_DOUT path of the underlying spi_slave (one byte per every 8 SCLK rising edges). The injector wrapper currently drops these; this REQ keeps the slave's RX contract documented for future use. |
| SPI-INJ-REQ-7 | behavioral | One TX FIFO entry is consumed per byte started. An entry is eligible for a byte if it is queued when that byte is loaded: at CS_N fall for the first byte, and at the falling SCLK edge after the 8th bit for the next one. An eligible head entry leaves the FIFO when the first SCLK rising edge of its byte reaches the slave, and not before. An entry that arrives after a byte was loaded is not that byte's data. Eligibility is sampled when the slave processes the synchronised CS_N or SCLK edge that loads the byte. A byte whose load found no eligible head entry (an empty FIFO, or a preload invalidated by a drain) returns zeros even if an entry is queued before its first rising edge; that entry stays queued for a later byte or transaction. A byte whose load found an entry returns that entry, and entries queued later stay behind it. Selecting the slave (CS_N falls) without clocking leaves the entry queued. A transaction aborted after the first rising edge of a byte has consumed that byte; it is not returned again. A transaction that outlasts the queued entries returns zeros after the last one (the end of a byte with the FIFO empty reloads zeros) and a read of the empty FIFO does not change the data count. A drain (CONTROL[9]) while the slave is selected is protected from the stale preload only: the entry loaded before the drain is not popped and, once the drain has completed ahead of the first rising edge, not returned; an entry queued after the drain stays queued unless a later byte of the same selection loads it. A drain that races the first rising edge itself leaves the bits already clocked out undefined; software drains with CS_N high. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  responder["responder"]
  responder --> ___fifo_ip_yml["../fifo/ip.yml"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `a619c8fe` on 2026-12-04. The `i2c_injector` drain, the `i2c_slave` TX handshake, the related STATUS bits, and the `i2c_injector.vhd` and `i2c_slave.vhd` line numbers were updated with the drain discard count on 2026-12-04.

`responder` holds two PL bus responders that answer master transactions with bytes preloaded by software.

| Entity | Bus | Responder core | Function |
|---|---|---|---|
| `i2c_injector` | I2C, open-drain SDA | `i2c_slave` | Answers master reads at a configured 7-bit address with the bytes of an 8-bit TX FIFO. |
| `spi_injector` | SPI mode 0, push-pull MISO | `spi_slave` | Shifts the bytes of an 8-bit TX FIFO out on MISO while CS_N is low. |

Both injectors share one register-slot shape: a `CONTROL` word, a `DATAIN` word with a write strobe (`DATAIN_VLD`) that pushes `DATAIN(7 downto 0)` into the FIFO, and a read-only `STATUS` word. `CONTROL(9)` drains the FIFO.

Bytes written by the master (I2C write data, MOSI bytes on SPI) are received by the slave cores but not used by the injectors.

## Theory of Operation

### Register slots

`CONTROL`, `DATAIN` and `STATUS` are 32-bit ports. The register addresses are assigned outside this IP.

#### CONTROL

| Bit | `i2c_injector` | `spi_injector` |
|---|---|---|
| 0 | `i2c_slave` enable (`I2C_CTRL(0)`). 0 sends the FSM to `I2C_DISABLED`. | Not read by the architecture. |
| 7..1 | 7-bit I2C device address (`I2C_CTRL(7 downto 1)`). | Not read. |
| 8 | Passed to `I2C_CTRL`, not read by `i2c_slave`. | Not read. |
| 9 | FIFO drain. Acts on the rising edge of `CONTROL(9) and ENABLE`. | Same. |
| 15..10 | Passed to `I2C_CTRL`, not read by `i2c_slave`. | Not read. |
| 31..16 | Not read. | Not read. |

`i2c_injector` passes `CONTROL(15 downto 0)` to `i2c_slave` unconditionally (`i2c_injector.vhd:209`); `ENABLE` does not gate the slave.

#### STATUS

| Bit(s) | Name | `i2c_injector` | `spi_injector` |
|---|---|---|---|
| 0 | fifo_empty | 1 when the visible count (below) is 0 | `EMPTY` of the TX FIFO |
| 1 | fifo_prog_full | `PROG_FULL` of the TX FIFO | same |
| 2 | slave_error | Sticky. Set by `I2C_ERRORS(0)`, one edge after the decision (the error pulse is registered); cleared by `RST` or the drain pulse. An error pulse in the same cycle as the drain pulse sets it (the error wins over the drain clear); `RST` clears it over both (`i2c_injector.vhd:393-404`). A fallback decided on the drain-clear edge itself: the drain clears the earlier errors on that edge, so the bit reads 0 on that one edge and 1 from the next; a STATUS read on that single edge can see 0, by design. | Constant 0 |
| `G_FIFO_DEPTH`+3 .. 3 | data count | Visible count `fifoCnt_r - discardCnt_r + holdN_r`: bytes in the FIFO not marked for discard, plus DATAIN writes held while a drain frees the FIFO (bits 9..3 with the default depth) | `DATA_CNT` of the TX FIFO |
| 14 .. `G_FIFO_DEPTH`+4 | reserved | 0 | 0 |
| 15 | drain_busy | `i2c_injector`: 1 on the `fifoReset_r` pulse, while `discardCnt_r` /= 0, while writes are held, and on the edge after a write into an empty FIFO (`EMPTY` shows it one edge later); 0 only when the next counted byte, if any, is offered to the slave (`i2c_injector.vhd:421-422`) | `drainMode_r` |
| 31..16 | reserved | 0 | 0 |

The packing places the data count below bit 15 for `G_FIFO_DEPTH` up to 11. In `i2c_injector` the depth is declared `integer range 3 to 11`, and a failure assertion states it, so a larger depth fails elaboration (I2C-INJ-REQ-4).

### Common front end (both injectors)

| Register | Function |
|---|---|
| `datainVldPrev_r` | Previous value of `DATAIN_VLD and ENABLE`. |
| `ctrl9Prev_r` | Previous value of `CONTROL(9) and ENABLE`. |
| `fifoReset_r` | One-cycle pulse: `(CONTROL(9) and ENABLE) and not ctrl9Prev_r`, registered. |
| `fifoCnt_r` | `i2c_injector` only. Bytes in the FIFO: +1 per write the FIFO accepts (`WR_EN`, not `FULL` and not `RST_BUSY`), -1 per read it accepts (`RD_EN`, not `EMPTY` and not `RST_BUSY`); fifo_sync ignores both requests during its four-clock reset-busy window after `RST` while reporting `FULL` = 0 (`i2c_injector.vhd:235-263`). |
| `discardCnt_r` | `i2c_injector` only. Bytes to discard. Loaded on the clock edge with `fifoReset_r` = 1 with the bytes written before that edge (`fifoCnt_r` less a read on that edge, `:237`); decremented by each discard read. |
| `holdN_r`, `hold0_r`, `hold1_r` | `i2c_injector` only. Ordered hold of `C_HOLD_DEPTH` = 2 DATAIN writes (`hold0_r` first, `holdN_r` entries) for writes that meet `FULL` while a drain frees the FIFO (`i2c_injector.vhd:165-168`, `:300-326`). |
| `drainMode_r` | `spi_injector` only. Drain state. Set by `fifoReset_r`; cleared on a clock edge where it is set and `EMPTY` = 1. |

- FIFO write strobe: `(DATAIN_VLD and ENABLE) and not datainVldPrev_r`. A strobe held high for several cycles pushes one byte, in its first cycle; strobes are therefore at least two clocks apart. In `spi_injector` the strobe is `WR_EN`.
- FIFO write, `i2c_injector` (`i2c_injector.vhd:292-298`): on a clock edge that is not a drain start, a non-empty hold writes `hold0_r` when `FULL` = 0 and `RST_BUSY` = 0. With the hold empty, a strobe writes `DATAIN` when `FULL` = 0. A strobe joins the hold when the hold is not empty, or when it meets `FULL` while a drain is under way (`discardCnt_r` /= 0 or `fifoReset_r` = 1), so writes stay in order. A strobe that meets `FULL` with no drain under way is refused, and so is one that finds the hold full (a simulation assertion reports it). The physical FIFO stays `FULL` from the drain-start edge until the discard reads free a word (measured in simulation: that edge and the next two).
- FIFO read, `i2c_injector`: `RD_EN` = (slave `I2C_TX_RDY` and TX valid) or a discard read; a discard read happens in every cycle with `discardCnt_r` /= 0 and `EMPTY` = 0, one byte per cycle (`i2c_injector.vhd:237`, `:391`).
- FIFO read, `spi_injector`: `RD_EN` = slave read strobe or `drainMode_r`. In drain mode the FIFO is read every cycle, one byte per cycle, until empty (`spi_injector.vhd:214`, `:142-143`).
- TX valid to the slave, `i2c_injector`: `EMPTY` = 0, `discardCnt_r` = 0 and `fifoReset_r` = 0 (`i2c_injector.vhd:200`). The slave never takes a byte the drain removes.
- TX valid to the slave, `spi_injector`: `not EMPTY and not drainMode_r`. Drained bytes are not offered to the slave.
- Drain, `i2c_injector`: the drain request is `CONTROL(9) and ENABLE`, and a drain starts on its rising edge (`i2c_injector.vhd:226-227`); `CONTROL(9)` raised while `ENABLE` is 0 starts none, and `ENABLE` raised later while `CONTROL(9)` is still 1 starts one. Counting the clock edge that first samples the request 1 as c = 1, the `fifoReset_r` pulse follows it and the drain-start edge is c = 2. From that edge STATUS counts only the writes accepted on or after it: empty with count 0 from that edge when there is none; a write accepted on that edge, also into a full FIFO, is counted at the latest one edge later, and no byte written before it is counted again (I2C-INJ-REQ-5). The discarded bytes leave the FIFO in the background, oldest first. A write accepted on the edge that loads `discardCnt_r` or later is queued behind them and kept. Held writes were written before a new drain-start edge, so that edge drops them; a write on that edge is kept (I2C-INJ-REQ-5). The discard reads take one clock each, so the discards end by c = 2^`G_FIFO_DEPTH` + 2 (measured in simulation: 18 with a full 16-byte FIFO), and STATUS(15) (drain busy) first reads 0 by c = 2^`G_FIFO_DEPTH` + 3: one edge later than the discards when a write lands on the last discard edge, because the FIFO's `EMPTY` shows that write one edge late. A byte written in that window is counted, but it sits behind the discards, and TX valid stays 0 until they end (`i2c_injector.vhd:200`): every byte decided in the window is 0xFF. The FIFO raises its read level on the edge after it accepts a write, and `EMPTY` follows that level (open-logic `olo_base_fifo_sync.vhd:103`, `:142-143`, `:148-153`, version 4.4.1; `fifo_sync.vhd:136`), so a byte whose strobe is sampled on edge w is offered from w + 1 at the earliest. The first kept byte is offered by max(c = 2^`G_FIFO_DEPTH` + 3, w + 1) and goes out whole on the first byte decided once it is offered. Each later kept byte is offered by max(t, w + 1), t being the edge that takes its predecessor (with ACK or NACK): written before t it is offered from t itself (the FWFT FIFO shows the next word right after the pop edge); written on t or later, TX valid is 0 from t until w + 1. Kept bytes follow in FIFO order; a byte decided while none is offered is 0xFF. A drain can therefore cost more than one byte: at depth 11 the discards take 2048 clk_sys cycles, longer than one byte of a fast master (I2C-INJ-REQ-5, -6). A write into an empty FIFO is counted one edge before the FIFO offers it, so STATUS(15) is 1 on that edge too; STATUS(15) = 0 therefore means the next counted byte, if any, is offered. A `CONTROL(9)` rising edge sampled while discards are still pending starts a new drain: its edge is the new c = 1, its drain-start edge drops every byte written before it (writes the first drain kept included), and both deadlines count from the new c = 1 (I2C-INJ-REQ-5). Software that needs the next byte read to carry a written byte waits for STATUS(15) = 0.
- FIFO reset: the FIFO `RST` is the injector `RST` only (`i2c_injector.vhd:283`, `spi_injector.vhd:162`). The drain does not reset the FIFO.

`fifo_sync` blocks reads and writes for four clocks after `RST` is released and reports `EMPTY` = 1, `DATA_CNT` = 0 in that interval (`fifo_sync.vhd:64-102`, `:133-139`).

### i2c_injector and i2c_slave

#### I2C timing

`SCL` and `SDA_I` pass a 2-FF synchroniser (reset value `'1'`) before edge detection; the edge detectors add one clock. START is an SDA falling edge and STOP an SDA rising edge while SCL was high for the two previous synchronised samples. START and STOP detection is masked while the slave drives SDA (`slaveDriving`): in `I2C_ADDRESS_ACK`, in `I2C_SEND_DATA` for a byte taken from the FIFO, in `I2C_ASSERT_ACK`, and in `I2C_WAIT_INTERNAL_DATA` while it holds SDA low. During the 0xFF fallback byte (`fallback_r` = 1) it drives nothing, so a STOP or a repeated START is detected as on an idle bus (`i2c_slave.vhd:326-330`, I2C-INJ-REQ-6).

`SDA_O` is constant `'0'`; `SDA_T` is `sdaOut_r` (1 = released). The slave never drives SDA high (`i2c_slave.vhd:695-696`).

#### FSM states

| State | DBG code | Behaviour |
|---|---|---|
| `I2C_DISABLED` | 0 | SDA released. Goes to `I2C_WAIT_START` when `CONTROL(0)` = 1. |
| `I2C_WAIT_START` | 1 | SDA released. On START goes to `I2C_CAPTURE_ADDRESS`. |
| `I2C_CAPTURE_ADDRESS` | 2 | Shifts SDA in on each SCL rising edge. After 8 bits stores the 7-bit address and the R/W bit, goes to `I2C_ADDRESS_ACK`. |
| `I2C_WAIT_ACK` | 3 | On SCL rising edge: SDA low (master ACK) goes to `I2C_WAIT_INTERNAL_DATA`; SDA high (NACK) goes to `I2C_WAIT_START`. |
| `I2C_CAPTURE_DATA` | 4 | Master write. Releases SDA on SCL falling edge, shifts 8 bits in, goes to `I2C_ASSERT_ACK`. |
| `I2C_SEND_DATA` | 5 | Drives the shift register MSB first, changing SDA on SCL falling edges. On the SCL falling edge after 8 bits, releases SDA and goes to `I2C_WAIT_ACK`. |
| `I2C_ASSERT_ACK` | 6 | Drives SDA low on SCL falling edge (ACK); goes to `I2C_CAPTURE_DATA` on SCL rising edge. |
| `I2C_ADDRESS_ACK` | 7 | On SCL falling edge drives SDA low if the address matches `CONTROL(7 downto 1)`, else releases it. On SCL rising edge: match and read goes to `I2C_WAIT_INTERNAL_DATA`; match and write goes to `I2C_CAPTURE_DATA`; no match goes to `I2C_WAIT_START`. |
| `I2C_WAIT_INTERNAL_DATA` | 8 | Decides the byte on the clock edge at which it detects the (synchronised) SCL falling edge that starts its first bit, and on no earlier edge, and only while `CONTROL(0)` = 1 in that cycle (`i2c_slave.vhd:456-480`). On that edge with `I2C_TX_VLD` = 1, takes the byte and drives its bit 7; with `I2C_TX_VLD` = 0, sends 0xFF (SDA released, shift register `x"FE"`), pulses `I2C_ERRORS(0)` and takes nothing. Either way it goes to `I2C_SEND_DATA`. A FIFO drain before that edge removes a queued byte before the slave can take it (I2C-INJ-REQ-5). |

DBG code is the value of `DBG(19 downto 16)`.

Overrides, applied after the state logic (`i2c_slave.vhd:504-565`). The registered falling edge of `CONTROL(0)` (`configEnableFe`) comes first and has priority over all others, also when `CONTROL(0)` is 1 again in that cycle (`:502`); then, while `CONTROL(0)` = 1:

| Event | Next state |
|---|---|
| START while `repeatedStart_r` = 1 (set by START in `I2C_WAIT_START`, cleared on return to `I2C_WAIT_START`, `i2c_slave.vhd:375-380`) | `I2C_CAPTURE_ADDRESS` |
| STOP | `I2C_WAIT_START` |
| Inactivity timeout | `I2C_WAIT_START` |

When `CONTROL(0)` falls, the FSM goes to `I2C_DISABLED` on the next edge, also when `CONTROL(0)` is 1 again by then (a one-clock disable is never lost). A disable or `RST` after a byte was taken aborts that byte in flight: SDA is released, the master reads the rest of the byte as 1s, and the taken byte is lost (I2C-INJ-REQ-6). `RST` sets `I2C_DISABLED`, releases SDA, clears the error pulse and the shift register (`i2c_slave.vhd:599-606`), and holds `I2C_TX_RDY` at 0 (`:687`).

An override (START, STOP, timeout, disable) that fires on the edge that decides a byte cancels the decision whole: no take, SDA released, the shift register and the fallback flag kept as they were, no error pulse (`i2c_slave.vhd:523-528`, `:529-534`, `:541-546`, `:506-511`). A byte decided on an `RST` edge leaves no error pulse, no take and no loaded shift register either. A disable on the decision edge takes nothing and loads nothing: `CONTROL(0)` = 0 in that cycle blocks the decision itself (`i2c_slave.vhd:467`), because the disable override acts one edge later, when the registered falling edge of `CONTROL(0)` arrives; a disable one edge before the decision edge is cancelled by that override, which has priority over the decision (`:502`).

#### FIFO handshake

`I2C_TX_RDY` is `rdNewData_n` gated by `RST`, the take decision of the current cycle, combinational from the FSM state, `I2C_TX_VLD` and the SCL falling edge (`i2c_slave.vhd:692`). It is 1 only in `I2C_WAIT_INTERNAL_DATA` on the clock edge where the slave loads the byte, and it is cleared when an override (START, STOP, timeout, disable) leaves the state in the same cycle (`:516`, `:528`, `:540`, `:505`). A byte is therefore popped exactly when it is loaded, and a byte that is not loaded is not popped. With the FIFO in first-word-fall-through mode, the loaded byte is the FIFO head. A read at a non-matching address never reaches `I2C_WAIT_INTERNAL_DATA` and takes no byte.

A read that finds no byte by the first SCL falling edge of a data byte returns 0xFF for that byte. A byte pushed after that edge stays in the FIFO and is returned whole, MSB first, by the first byte decided while the FIFO offers it: the next byte read, unless a drain's pending discards still hold it back (I2C-INJ-REQ-5, -6).

#### Timeouts and error flags

| Item | Value | Source |
|---|---|---|
| Inactivity timeout | `(G_CLK_FREQ_HZ / 1000) * 25` clocks: 25 ms, 2_500_000 clocks at 100 MHz | `i2c_slave.vhd:108-113` |
| Timeout counter reset | Any synchronised SCL edge, rising or falling. The counter is not gated by the FSM state and fires every timeout period while SCL is static. | `i2c_slave.vhd:627-643` |
| Glitch flag | Two rising edges on the same line within 2 clocks (`C_DEBOUNCE_TIME_CYCLES` = 3). Acts only in `I2C_WAIT_START`, where the FSM stays in `I2C_WAIT_START`. | `i2c_slave.vhd:654-679`, `:555-559` |
| `I2C_ERRORS(0)` | SCL falling edge in `I2C_WAIT_INTERNAL_DATA` with `I2C_TX_VLD` = 0: the FIFO had no byte when the master clocked the data phase, and 0xFF is sent. Latched into `STATUS(2)`. | `i2c_slave.vhd:474-479` |

The `TIMESTAMP` port is passed to `i2c_slave`; the `i2c_slave` architecture does not read it.

#### Debug ports

| Port | Bits | Content |
|---|---|---|
| `DBG` | 19..16 | FSM state code (table above) |
| | 15..12 | bit counter `cntSamples_r` |
| | 11..10, 9..8 | SCL and SDA glitch counters |
| | 7..4 | synchronised SCL, synchronised SDA, `slaveDriving`, `ack_r` |
| | 3..0 | SCL rising edge, SCL falling edge, `sdaOut_r`, `rdNewData_r` (`I2C_TX_RDY` one clock later: a byte was taken) |
| `DBG_FIFO` | 15..8 | FIFO `DOUT` |
| | 7..4 | `DATA_CNT(3 downto 0)` |
| | 3..0 | `EMPTY`, `RD_EN`, TX valid to the slave, `'0'` |
| `DBG_SHIFT` | 7..0 | slave shift register |
| `DBG2` | 7..0 | STOP, START, timeout, glitch flag, SCL stable high, SDA rising edge, SDA falling edge, `slaveDriving` |

### spi_injector and spi_slave

#### Synchronisers and edges

| Line | Register | Depth | Use |
|---|---|---|---|
| `SCLK` | `sclkSync_r(2 downto 0)` | 3 | Rising and falling edge from stages 1 and 2. |
| `MOSI` | `mosiSync_r(1 downto 0)` | 2 | Sampled from stage 1 on an SCLK rising edge. |
| `CS_N` | `csNSync_r(2 downto 0)` | 3 | Falling edge from stages 1 and 2; `csNQ` = stage 2. |

The synchroniser registers are not reset; `CS_N` stages start at `'1'`, the others at `'0'`.

#### Outputs

- `MISO_O` = `misoShift_r(7)`. Bytes go out MSB first.
- `MISO_T` = `csNQ`: MISO is driven while the synchronised CS_N is low and released otherwise.

#### Transfer control

`spi_slave` has no enumerated FSM. Its control state is held in these registers:

| Register | Function |
|---|---|
| `misoShift_r` | TX shift register. Shifts left on each SCLK falling edge, except a byte-boundary edge. |
| `mosiShift_r` | RX shift register. Shifts in on each SCLK rising edge. |
| `bitIdx_r` | Bit index 0..7. Reset on CS_N falling edge and after the 8th bit. |
| `loadPending_r` | Set after the 8th SCLK rising edge of a byte; the next SCLK falling edge loads the next TX byte instead of shifting. |
| `popPending_r` | A loaded TX byte has not yet been consumed from the FIFO. |
| `txRdy_r` | `SPI_TX_RDY`, one-cycle pop strobe to the FIFO. |
| `rxDout_r`, `rxVld_r` | Received MOSI byte and one-cycle valid. Left open by `spi_injector`. |

Sequence (`spi_slave.vhd:134-219`):

1. CS_N falling edge: if `SPI_TX_VLD` = 1, the FIFO head is loaded into `misoShift_r` and `popPending_r` is set; otherwise `misoShift_r` is cleared. `bitIdx_r` and `loadPending_r` are cleared. No pop occurs here.
2. First SCLK rising edge of a byte with `popPending_r` = 1: `popPending_r` clears and, if `SPI_TX_VLD` is still 1, `SPI_TX_RDY` pulses for one clock. A byte is consumed when its first bit is clocked.
3. SCLK falling edges inside a byte shift `misoShift_r` left.
4. After the 8th rising edge: `rxDout_r` / `rxVld_r` are updated and `loadPending_r` is set. The next falling edge loads the next FIFO head (or zeros when `SPI_TX_VLD` = 0) and sets `popPending_r` accordingly.
5. If `SPI_TX_VLD` drops while `popPending_r` = 1 (drain mode), `popPending_r` clears and `misoShift_r` is cleared, so a drained byte is neither popped nor shifted out.

A selection without SCLK edges consumes no byte. A byte is loaded at the CS_N falling edge or at the falling SCLK edge after a byte boundary, and popped one clock after the first rising SCLK edge of that byte (`txRdy_r`, `spi_slave.vhd:156-210`). Zeros are shifted out when a load finds `SPI_TX_VLD` = 0, and also when a drain drops `SPI_TX_VLD` after a byte was loaded but before its first bit is clocked: that clears the pending pop and the shift register without another load (step 5, `spi_slave.vhd:152-155`). Popping the last entry can set the FIFO empty while its byte is still being shifted out. Edges are processed only while `csNQ` = 0 (`spi_slave.vhd:170`); a CS_N rise mid-byte stops processing without clearing `bitIdx_r`, which is cleared at the next CS_N falling edge.

`RST` clears `bitIdx_r`, both shift registers, `loadPending_r` and `popPending_r`.

## Architecture

```
            CONTROL(9), ENABLE ──► edge detect ──► drain logic ─┐
 DATAIN(7..0), DATAIN_VLD ──► edge detect ──► WR_EN            │ RD_EN (drain)
                                               │               ▼
                                        ┌──────▼───────────────────┐
                                        │ fifo_sync  (8 bit, FWFT) │
                                        └──────┬───────────────────┘
                              DOUT, VLD masked │  ▲ TX_RDY (pop)
                                               ▼  │
                                        ┌─────────┴────────┐
                     CONTROL(15..0) ──► │ i2c_slave or     │ ◄── SCL / SDA_I  or  SCLK / MOSI / CS_N
                                        │ spi_slave        │ ──► SDA_O / SDA_T or  MISO_O / MISO_T
                                        └──────────────────┘
```

| File | Entity | Role | Sub-entities (instance) |
|---|---|---|---|
| `i2c_injector.vhd` | `i2c_injector` | I2C responder wrapper. `ip.yml` top module. | `fifo_sync` (`i_tx_fifo`), `i2c_slave` (`i_slave`) |
| `spi_injector.vhd` | `spi_injector` | SPI responder wrapper. | `fifo_sync` (`i_tx_fifo`), `spi_slave` (`i_slave`) |
| `spi_slave.vhd` | `spi_slave` | SPI mode-0 slave core. | none |
| `../datalogger/i2c/i2c_slave.vhd` | `i2c_slave` | I2C slave core, from the I2C datalogger directory. | `edge_detector` (5 instances) |
| `../fifo/fifo_sync.vhd` | `fifo_sync` | Synchronous FIFO wrapper. Dependency declared in `ip.yml` as `../fifo/ip.yml`. | `olo_base_fifo_sync` (library `olo`) |

`ip.yml` lists `spi_slave.vhd`, `i2c_injector.vhd` and `spi_injector.vhd` under `synthesis.sources`. Library: `tich`. `requirements.yml` shape-checks the ports of `i2c_injector` only (`requirements.yml:16`, `:21-24`).

`deepskopion_core.vhd` instantiates `i_i2c_injector` (with `G_CLK_FREQ_HZ` => `G_SYS_CLK_HZ`) and `i_spi_injector`, both with `ENABLE` => `'1'` (`deepskopion_core.vhd:1794` and `:1813`).

### Generics

| Entity | Generic | Default | Use |
|---|---|---|---|
| `i2c_injector` | `G_FIFO_DEPTH` | 6 | FIFO address width: `2**6` = 64 entries. 3 to 11 only, declared `integer range 3 to 11`: the data count must end below STATUS(15), and the TX FIFO PROG_FULL slack of 6 needs 2^3 entries; any other depth fails elaboration (the range, and the assertion at `i2c_injector.vhd:192-194`; I2C-INJ-REQ-4). |
| `i2c_injector` | `G_FIFO_FWFT` | 1 | FIFO first-word-fall-through. Must be 1, declared `integer range 1 to 1`: the slave takes `DOUT` on the edge that pops it; any other value fails elaboration (the range, and the assertion at `i2c_injector.vhd:184-186`; I2C-INJ-REQ-4). |
| `i2c_injector` | `G_CLK_FREQ_HZ` | 100_000_000 | Passed to `i2c_slave`; scales the inactivity timeout. |
| `spi_injector` | `G_FIFO_DEPTH` | 6 | FIFO address width, as above. Not range-constrained: a depth of 12 or more overlaps the data count with STATUS(15). |
| `spi_injector` | `G_FIFO_FWFT` | 1 | As above. |
| `spi_slave` | `G_CPOL`, `G_CPHA` | 0, 0 | Declared, not read (`spi_slave.vhd:49-50`). The core samples MOSI on the SCLK rising edge and shifts MISO on the falling edge (`spi_slave.vhd:184`, `:213`): mode 0 only. `spi_injector` uses the defaults. |

### Generic maps of the sub-entities

| Instance | Generic values |
|---|---|
| `i2c_injector.i_tx_fifo` | `G_FIFO_DEPTH`, `G_FIFO_WIDTH` = 8, `G_FIFO_FWFT`, `G_CALLER_NAME` = `"i2c_injector"`; `G_FULL_SLACK` default 6, so `PROG_FULL` uses almost-full level `2**G_FIFO_DEPTH - 6` (58 by default). |
| `spi_injector.i_tx_fifo` | Same, with `G_CALLER_NAME` = `"spi_injector"`. |
| `i2c_injector.i_slave` | `G_CTRL_WIDTH` = 16, `G_ERROR_WIDTH` = 1, `G_ILA_EN` = 0, `G_CLK_FREQ_HZ`. |
| `spi_injector.i_slave` | No generic map. |

## Items to confirm

- Writes during a drain, `spi_injector`. `RD_EN` stays forced while `drainMode_r` = 1, so a byte written while the FIFO is still non-empty in drain mode is also drained (`spi_injector.vhd:142-143`, `:214`). `SPI-INJ-REQ-7` describes the drain from the slave side only.
- Maximum SCLK frequency of `spi_slave` relative to `CLK`. The source does not enforce one; the header comment cites at most 25 MHz SCLK with a 100 MHz clock.
- `PROG_FULL` threshold semantics (level at or above 58, or strictly above) depend on `olo_base_fifo_sync`, which is outside this IP.
