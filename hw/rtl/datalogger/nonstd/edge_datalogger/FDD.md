<!-- rr:fdd v1 ip=edge_datalogger -->
# edge_datalogger — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:db57ca704f02677e -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `edge_datalogger` v0.1

## Canonical References

- **Requirements** — `requirements.yml`: EDGE-REQ-50 (behavioral), EDGE-REQ-51 (negative), EDGE-REQ-52 (behavioral), EDGE-REQ-53 (behavioral), EDGE-REQ-54 (behavioral), EDGE-REQ-55 (behavioral), EDGE-REQ-56 (behavioral), EDGE-REQ-57 (behavioral), … (+7 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 11 scalar port(s)
  - parameters: `G_ED_ID_WIDTH`=5, `G_ED_DEV_ID`=28, `G_TIMESTAMP_WIDTH`=16, `G_CONFIG_WIDTH`=16, `G_ERROR_WIDTH`=2, `G_ENABLE_INFILTER`=0, `G_ILA_EN`=0, `G_MAXFREQ_WIDTH`=24, `G_MAXFREQ_MIN_INTERVAL`=2, `G_MAXFREQ_CONFIRM`=1, `G_RLE_CNT_WIDTH`=24
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: `../../../fifo/ip.yml`
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| EDGE-REQ-50 | behavioral | On RST='1' (active high), `ED_MSG_VLD` is held low (gated by the FIFO reset-busy path). After RST de-assert with `EDGE_IN` held steady (no transitions), the datalogger remains quiescent on `ED_MSG_VLD` — no spurious message emission during the post-reset idle window. NOTE on ED_ERRORS: the contract intentionally does not claim anything about `ED_ERRORS` under reset. Authoring this REQ surfaced that the architecture declared the port but never drove it; feature since drives `ED_ERRORS`[0] as the internal-FIFO overflow flag (EDGE-REQ-51/52). Expanding REQ-50 to also assert ED_ERRORS = 0 under reset is still open. |
| EDGE-REQ-51 | negative | With the consumer draining (`ED_MSG_RDY`='1') the internal FIFO never fills, so `ED_ERRORS`[0] stays '0' across a sustained edge train (one `EDGE_IN` transition per clock). PROHIBITION: no overflow pulse is raised while no edge is dropped. |
| EDGE-REQ-52 | behavioral | With no drain (`ED_MSG_RDY`='0') the internal FIFO (2**8 = 256 words) fills; each further detected edge is dropped and `ED_ERRORS`[0] pulses for exactly one CLK per dropped edge, so M edges into the full FIFO give exactly M pulses. The gather sums these pulses into ERR_CNT_EDGE, the out-of-band lost-edge count. |
| EDGE-REQ-53 | behavioral | A periodic line at a known half-period H clocks (H >= G_MAXFREQ_MIN_INTERVAL) drives `ED_MAX_INTERVAL` to exactly H (the FASTEST = smallest validated edge-to-edge interval), and `ED_MAX_NEW` pulses when that smaller interval is first latched. freq_max = G_SYS_CLK / (2 * ED_MAX_INTERVAL). The very first edge after enable only OPENS the window and must not latch. |
| EDGE-REQ-54 | behavioral | Glitch robustness. After a slow line has established a max interval, a single SUB-FLOOR runt interval (< G_MAXFREQ_MIN_INTERVAL) MUST NOT latch a spuriously-high frequency: `ED_MAX_INTERVAL` is unchanged by the runt and no `ED_MAX_NEW` pulse is emitted for it. This is the "one runt pulse sticks a false max forever" defeat. |
| EDGE-REQ-55 | behavioral | Host re-ping / re-arm. Toggling CONFIG[2] (rising edge) clears the latched max (`ED_MAX_INTERVAL` returns to all-ones) and reopens a fresh window. A subsequently SLOWER line then reports the new, LARGER min-interval (lower max frequency) — proving the latch is not stuck (the stale-latch escape). |
| EDGE-REQ-56 | behavioral | Event-driven emission + idle-gap safety. `ED_MAX_NEW` pulses exactly on each step to a new (smaller) min interval and stays low otherwise (no spurious re-broadcast on equal/larger intervals). A long idle gap must NOT forge a small interval: the interval counter saturates at all-ones rather than wrapping. |
| EDGE-REQ-57 | behavioral | The ENABLED/DISABLED lifecycle frame (feature) is emitted with `ED_MSG_LIFECYCLE`='1' on its `ED_MSG_VLD` cycle, carrying device id and code (0x03 ENABLED, 0x00 DISABLED) in `ED_MSG_OUT`[7:0]. PROHIBITION: no word with `ED_MSG_LIFECYCLE`='0' and S=1 is emitted unless a read was requested (CONFIG code 10 or 11). The frame's type "100" is bit-identical to S=1/F=0/E=0, so without the flag a consumer reads the marker as "line is low" (feature silicon). |
| EDGE-REQ-58 | behavioral | When an edge is detected on the same cycle as a read, the readback is the only S=1 word (E = current line level). The edge follows as an S=0 event whose E and timestamp are those of the cycle it was detected. PROHIBITION: the deferred edge is never written with S=1, where it would read as a second readback of the pre-edge level. |
| EDGE-REQ-59 | behavioral | With CONFIG[4:3] = "10" latched on the enable cycle, the capture is one SYNC word (type 000 line low / 001 line high, [23:0] = TIMESTAMP[23:0]) followed by PACK words (type 101): three edge deltas of 1..255 CLK ticks, delta_0 = [7:0] the oldest. SYNC timestamp + the deltas since = the TIMESTAMP event mode stamps on the same edge. Every such word has `ED_MSG_STREAM`='1'; the lifecycle frame keeps it '0'. PROHIBITION: no event-mode (S/F/E) word is written for a Stream-RLE capture. |
| EDGE-REQ-60 | behavioral | An edge 256 or more ticks after the previous one is one LONG word (type 110, [23:0] = the delta). 2**G_RLE_CNT_WIDTH - 1 ticks with no edge is one IDLE word (type 111, [23:0] = that tick count) that advances time without a toggle; the next delta counts from it. |
| EDGE-REQ-61 | behavioral | A PACK holding one or two deltas is written, zero-padded in the empty high slots, on the cycle its newest delta reaches 255 ticks with no next edge, so no edge waits more than 255 ticks in the packer and no LONG or IDLE word is written while deltas are held. Disabling the capture writes the held deltas the same way. |
| EDGE-REQ-62 | behavioral | A Stream-RLE word lost to a full FIFO pulses `ED_ERRORS`[0] once. The compressor then drops the held deltas, ignores edges and writes nothing until the FIFO has room, and then writes a SYNC with the line's current level and TIMESTAMP. PROHIBITION: no PACK/LONG/IDLE word follows a lost word before that SYNC. |
| EDGE-REQ-63 | behavioral | CONFIG[4:3] = "00", and the reserved "01" and "11", keep event mode: one S=0 word per edge with `ED_MSG_STREAM`='0', stamped with the TIMESTAMP of the cycle edge_detector reports the edge (drive cycle + 1). |
| EDGE-REQ-64 | behavioral | Confirmation gate (G_MAXFREQ_CONFIRM = N). A candidate max is the LARGEST of the last N consecutive validated intervals and is offered only once N intervals have closed since the window opened (enable or re-arm). With N = 4, a runt pulse WIDER than the floor in the middle of a half-period (three pieces, each >= G_MAXFREQ_MIN_INTERVAL) does not change `ED_MAX_INTERVAL` and pulses no `ED_MAX_NEW`; fewer than N intervals of a faster line latch nothing; N or more latch exactly that line's half-period. PROHIBITION: no interval shorter than the largest of its N-interval window is ever latched. N = 1 is the single-interval tracker of EDGE-REQ-53..56. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  edge_datalogger["edge_datalogger"]
  edge_datalogger --> _________fifo_ip_yml["../../../fifo/ip.yml"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `ccc02505` on 2026-12-02.

- `edge_datalogger` turns transitions of the single-bit input `EDGE_IN` into datalogger message words (edge_datalogger.vhd:77, 82, 283-294).
- Words leave on `ED_MSG_OUT` with an `ED_MSG_VLD` / `ED_MSG_RDY` handshake (edge_datalogger.vhd:80, 82-83).
- `ED_MSG_OUT` is `C_DATALOGGER_MSG_WIDTH` bits wide (edge_datalogger.vhd:82); the constant is 32 (../../../pkg_ip/datalogger/datalogger_pkg.vhd:42).
- Two capture modes exist: event mode and Stream-RLE mode (edge_datalogger.vhd:206-212, 339-343).
- A side channel reports a minimum edge-to-edge interval in `CLK` ticks on `ED_MAX_INTERVAL` (edge_datalogger.vhd:633-645, 706).

## Theory of Operation

### Configuration

- `i_config_control` (entity `tich.config_control`) registers `CONFIG` and drives `deviceLoadConfig` (edge_datalogger.vhd:241-253).
- `deviceLoadConfig(1 downto 0)` = `"01"` or `"10"` sets `configEnable` (edge_datalogger.vhd:124, 125, 256-257).
- `deviceLoadConfig(1 downto 0)` = `"11"` or `"10"` sets `triggerRead`; in event mode its rising edge `readEvent` writes a level readback (edge_datalogger.vhd:125-128, 258-259, 310-320, 350-351).
- `deviceLoadConfig(4 downto 3)` = `"10"` selects Stream-RLE; other values select event mode (edge_datalogger.vhd:212, 267, 550-554).
- The mode is latched in the cycle `configEnable` rises (edge_datalogger.vhd:548-554).

### Edge detection

- `i_edge_event` (entity `tich.edge_detector`, `G_EDGE_TYPE => C_EDGE_TYPE_BOTH`) flags rising and falling edges of `EDGE_IN` (edge_datalogger.vhd:281-294).
- The detector has one input register `D_r` and updates only while `configEnable` = '1' (../../../../../libs/routertl/edge_detector/edge_detector.vhd:53-57; edge_datalogger.vhd:291).
- `edgeDetected` = `edgeQ and configEnable_r`, so a detection in the first enabled cycle is masked (edge_datalogger.vhd:296-306).

### Event-mode word

- FIFO word, 28 bits: bit 27 = `'0'`, bit 26 = S, bit 25 = F, bit 24 = E, bits 23:0 = `TIMESTAMP` resized to 24 bits (edge_datalogger.vhd:122, 339-343).
- S = `readEvent`: `'1'` for a level readback, `'0'` for an edge (edge_datalogger.vhd:345).
- F = FIFO `PROG_FULL` (edge_datalogger.vhd:346, 382).
- E = `not EDGE_IN` in the cycle the edge is flagged, and `EDGE_IN` for a readback word (edge_datalogger.vhd:333, 347).
- An edge in the same cycle as a readback is written one cycle later from `deferredE_r` and `deferredTs_r` (edge_datalogger.vhd:328-341, 355).
- `ED_MSG_OUT` = `G_ED_DEV_ID` in `G_ED_ID_WIDTH` bits & FIFO word bits 26:0 (edge_datalogger.vhd:416-417).
- That concatenation is `G_ED_ID_WIDTH` + 27 bits, so it matches the 32-bit port only for `G_ED_ID_WIDTH` = 5, the default (edge_datalogger.vhd:36, 81, 417).

### Lifecycle word

- `i_lifecycle` (entity `tich.datalogger_lifecycle`) builds one word when `configEnable` rises and one when it falls (edge_datalogger.vhd:394-410; ../../infra/datalogger_lifecycle/datalogger_lifecycle.vhd:77-82).
- Word: device ID & `"100"` & `TIMESTAMP(15 downto 0)` & `x"03"` on enable or `x"00"` on disable (edge_datalogger.vhd:136-138, 272, 396-401, 407; ../../infra/datalogger_lifecycle/datalogger_lifecycle.vhd:78, 81).
- Its valid is a one-cycle pulse (../../infra/datalogger_lifecycle/datalogger_lifecycle.vhd:76, 79, 82).
- The lifecycle word has priority on `ED_MSG_OUT`, and the FIFO read is held in that cycle (edge_datalogger.vhd:359, 416-419).
- `ED_MSG_LIFECYCLE` = '1' while the lifecycle word is on `ED_MSG_OUT` (edge_datalogger.vhd:422).

### Stream-RLE word

- Bits 26:24 hold the type: `SYNC_LO` = `"000"`, `SYNC_HI` = `"001"`, `PACK` = `"101"`, `LONG` = `"110"`, `IDLE` = `"111"` (edge_datalogger.vhd:214-218).
- FIFO bit 27 = '1' marks a Stream-RLE word; `ED_MSG_STREAM` = '1' while one is on `ED_MSG_OUT` (edge_datalogger.vhd:339, 423-424).
- `rleCnt_r` counts `CLK` ticks since the last reference and stops at all-ones (edge_datalogger.vhd:544-546).
- `SYNC`: line level from `edgeIn_r` in the type, `TIMESTAMP` resized to 24 bits in bits 23:0 (edge_datalogger.vhd:496-504, 541).
- `SYNC` is written in the first free cycle after enable and after a lost word (edge_datalogger.vhd:555, 561-565, 585-589).
- `PACK`: up to three 8-bit deltas of 1 to 255 ticks, oldest in bits 7:0, empty slots `x"00"` (edge_datalogger.vhd:491-494, 507-512, 516-520).
- `LONG`: one edge whose delta is above 255 ticks, delta in bits 23:0 (edge_datalogger.vhd:507-509).
- `IDLE`: written when `rleCnt_r` reaches all-ones without an edge (edge_datalogger.vhd:521-523, 581-582).
- A part-filled `PACK` is flushed when the count reaches 255 and in the disable cycle (edge_datalogger.vhd:487-495, 514-520).
- Event-mode writes are muted from the enable cycle to the disable cycle of a Stream-RLE capture (edge_datalogger.vhd:349-350, 532-535).

### Downstream framing

- The gather tags a word with `ED_MSG_LIFECYCLE` = '1' as `C_ZS_EVT_EDGE_LIFECYCLE`, a word with `ED_MSG_STREAM` = '1' as `C_ZS_EVT_EDGE_RLE`, and any other word as `"00000"` & bits 26:24 (../../infra/datalogger_gather/datalogger_gather.vhd:740-741, 756-758).
- `C_ZS_EVT_EDGE_LIFECYCLE` = `X"08"` and `C_ZS_EVT_EDGE_RLE` = `X"09"` (../../../pkg/zs_msg_pkg.vhd:97, 101).
- `is_edge_batch_word` is '1' only for EDGE-domain event IDs 0x00 to 0x07, so lifecycle and Stream-RLE words are not batched (../../../pkg/zs_msg_pkg.vhd:130-137; ../../../deepskopion_core.vhd:1396).
- `EdgeRleDecoder` turns Stream-RLE words into `(tick, level)` transitions and raises `ValueError` on a word type other than `SYNC_LO`, `SYNC_HI`, `PACK`, `LONG` or `IDLE` (../../../../../sw/stream/edge_capture.py:361, 375-404).
- `DdrRingDataSource` feeds each EDGE-domain `EVT_EDGE_RLE` word to that instance's `EdgeRleDecoder`; on a reserved type it calls `lose_sync` and writes no transition for the word (../../../../../sw/stream/data_source.py:1245, 1725-1740).

### Loss reporting

- `ED_ERRORS(0)` pulses for one cycle per edge dropped on a full FIFO or per Stream-RLE word lost (edge_datalogger.vhd:431-444, 528, 542).
- The other `ED_ERRORS` bits are '0' (edge_datalogger.vhd:444).

### Minimum interval

- `intervalCnt_r` counts `CLK` ticks and stops at all-ones (edge_datalogger.vhd:641-644).
- An edge with `configEnable` = '1' closes an interval; the first edge after reset or re-arm only opens one (edge_datalogger.vhd:647-655, 690, 698).
- The candidate is the largest of the last `G_MAXFREQ_CONFIRM` intervals (edge_datalogger.vhd:657-664).
- The candidate is latched when `G_MAXFREQ_CONFIRM` intervals have closed, it is at least `G_MAXFREQ_MIN_INTERVAL`, and it is below the held value (edge_datalogger.vhd:672-679).
- `ED_MAX_NEW` pulses for one cycle on each latch (edge_datalogger.vhd:638, 680, 707).
- A rising edge of `deviceLoadConfig(2)` sets the held value to all-ones and restarts the window (edge_datalogger.vhd:266, 687-693).

## Architecture

- Instances: `i_config_control` (`tich.config_control`), `i_edge_event` and `i_read_event` (`tich.edge_detector`), `i_fifo_buffer` (`tich.fifo_sync`), `i_lifecycle` (`tich.datalogger_lifecycle`) (edge_datalogger.vhd:241, 283, 310, 365, 394).
- `i_fifo_buffer` generics: `G_FIFO_DEPTH` = 8, `G_FIFO_WIDTH` = 28, `G_FIFO_FWFT` = 1 (edge_datalogger.vhd:120, 122, 365-372).
- `fifo_sync` holds `2**G_FIFO_DEPTH` words, here 256 (../../../fifo/fifo_sync.vhd:7-8, 46).
- `PROG_FULL` uses almost-full level `2**G_FIFO_DEPTH - G_FULL_SLACK`; slack keeps its default 6, giving 250 (../../../fifo/fifo_sync.vhd:23, 104, 132; edge_datalogger.vhd:366-372).
- The FIFO is read when `ED_MSG_RDY` = '1', it is not empty, and no lifecycle word is valid (edge_datalogger.vhd:358-362).
- `ED_MSG_VLD` = '1' for a lifecycle word or a non-empty FIFO, and '0' during FIFO reset-busy (edge_datalogger.vhd:418-421).
- Processes: `pr_enable_r`, `pr_deferred_edge`, `pr_overflow`, `pr_rle_comb`, `pr_rle`, `pr_maxfreq` (edge_datalogger.vhd:296, 328, 431, 480, 537, 633).
- The only type declared is `t_maxfreq_hist`; the architecture has no state-machine type (edge_datalogger.vhd:201-202).
- Generics `G_ENABLE_INFILTER` and `G_ILA_EN` are declared and not read in the architecture (edge_datalogger.vhd:41-42).
- `EDGE_IN` is read at four places, none of them a two-register synchronizer (edge_datalogger.vhd:281, 333, 347, 541).

## Items to confirm

- Whether `EDGE_IN` is synchronous to `CLK` at every instantiation site (edge_datalogger.vhd:281).
- Stream-RLE deltas count `CLK` ticks while `SYNC` carries `TIMESTAMP`; edge times follow only if `TIMESTAMP` advances once per `CLK` (edge_datalogger.vhd:504, 544-546).
- The lifecycle word is valid for one cycle without regard to `ED_MSG_RDY`; whether every consumer takes it in that cycle (edge_datalogger.vhd:418-419).
