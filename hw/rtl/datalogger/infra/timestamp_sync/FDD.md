<!-- rr:fdd v1 ip=timestamp_sync -->
# timestamp_sync — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:d5cc46c43d398071 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `timestamp_sync` v0.1

## Canonical References

- **Requirements** — `requirements.yml`: TS-REQ-50 (behavioral)
- **Interfaces** — `requirements.yml` port_contract:
  - clocks: `CLK`
  - resets: `RST`
  - 6 scalar port(s)
  - parameters: `G_TS_ID_WIDTH`=5, `G_TS_DEV_ID`=28, `G_TIMESTAMP_WIDTH`=32, `G_CONFIG_WIDTH`=16, `G_TIMESTAMP_BIT`=14, `G_TIMESTAMP_SLICE`=18, `G_TS_ERROR_WIDTH`=1
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — `ip.yml` build.ips: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| TS-REQ-50 | behavioral | On RST='1' (active high), `TS_MSG_VLD` is held low. After RST de-assert with `TIMESTAMP` held steady (no slice-bit transitions), the module remains quiescent — no spurious message emission during the post-reset idle window. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  timestamp_sync["timestamp_sync"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `0adfa226` on 2026-11-26.

- `timestamp_sync` builds a message word with the upper bits of `TIMESTAMP` on each toggle of `TIMESTAMP(G_TIMESTAMP_BIT)` (timestamp_sync.vhd:103-112, 122-125).
- Words leave on `TS_MSG_OUT` with `TS_MSG_VLD`; `TS_MSG_RDY` is an input (timestamp_sync.vhd:49-51).
- `TS_MSG_OUT` is `C_DATALOGGER_MSG_WIDTH` bits wide (timestamp_sync.vhd:49); the constant is 32 (../../../pkg_ip/datalogger/datalogger_pkg.vhd:42).

## Theory of Operation

- `i_config_control` (entity `tich.config_control`) registers `CONFIG` and drives `deviceLoadConfig` (timestamp_sync.vhd:86-98).
- The device ID given to `config_control` is `G_TS_DEV_ID` & `"00"`, `G_TS_ID_WIDTH` + 2 bits wide (timestamp_sync.vhd:63, 65-66, 88-89).
- `configEnable` = `deviceLoadConfig(0)` (timestamp_sync.vhd:101).
- Word loading and `TS_MSG_VLD` assertion happen only while `configEnable` = '1' (timestamp_sync.vhd:122-135).
- `i_timebit_rising_edge` (entity `tich.edge_detector`, `G_EDGE_TYPE => C_EDGE_TYPE_BOTH`) flags rising and falling edges of `TIMESTAMP(G_TIMESTAMP_BIT)` (timestamp_sync.vhd:103-112).
- `G_TIMESTAMP_BIT` defaults to 14 (timestamp_sync.vhd:39).
- A flagged edge loads `tsMsg_r` and sets `tsMsgPending_r` (timestamp_sync.vhd:123-125).
- Word: `G_TS_DEV_ID` in `G_TS_ID_WIDTH` bits & `C_PAYLOAD_CODE` = `"100"` & the top `G_TIMESTAMP_SLICE` bits of `TIMESTAMP` & `C_RESERVED_BITS` zeros (timestamp_sync.vhd:64, 67, 115, 124).
- With default generics: bits 31:27 = `G_TS_DEV_ID`, bits 26:24 = `"100"`, bits 23:6 = `TIMESTAMP(31 downto 14)`, bits 5:0 = '0' (timestamp_sync.vhd:35-40, 67, 115, 124).
- `TS_MSG_VLD` is high for one cycle, the cycle after `tsMsgPending_r` = '1' and `TS_MSG_RDY` = '1' are sampled together (timestamp_sync.vhd:120, 131-133, 143).
- `TS_MSG_OUT` = `tsMsg_r`, which holds its value until the next flagged edge (timestamp_sync.vhd:124, 142).
- A flagged edge while a word is pending overwrites `tsMsg_r` and pulses `TS_ERRORS(0)` for one cycle (timestamp_sync.vhd:121, 124-128, 145).
- `RST` clears `tsMsgPending_r`; it does not clear `tsMsg_r` or `tsMsgVld_r` (timestamp_sync.vhd:117-140).

## Architecture

- Instances: `i_config_control` (`tich.config_control`) and `i_timebit_rising_edge` (`tich.edge_detector`) (timestamp_sync.vhd:86, 103).
- The edge detector has `CE` tied to '1' and no `R` connection (timestamp_sync.vhd:107-112).
- `R` of `edge_detector` defaults to '0' (../../../../../libs/routertl/edge_detector/edge_detector.vhd:35).
- One clocked process holds `tsMsgVld_r`, `tsMsg_r`, `tsMsgPending_r` and `tsMsgError_r` (timestamp_sync.vhd:77-80, 117-140).
- The block stores one word, in `tsMsg_r` (timestamp_sync.vhd:78, 124).
- The architecture declares no state-machine type (timestamp_sync.vhd:58-80).
- `C_RESERVED_BITS` is sized with a fixed 8-bit header, which equals `G_TS_ID_WIDTH` + 3 only for `G_TS_ID_WIDTH` = 5 (timestamp_sync.vhd:67, 76).
- `TS_ERRORS` is `G_TS_ERROR_WIDTH` bits; only bit 0 is set (timestamp_sync.vhd:41, 52, 121, 127).

## Items to confirm

- Message period: one word per `2**G_TIMESTAMP_BIT` counts of `TIMESTAMP` if `TIMESTAMP` is a binary up-counter; its tick rate is set outside this block (timestamp_sync.vhd:39, 110).
- `TS_MSG_VLD` rises one cycle after `TS_MSG_RDY` is sampled; whether every consumer accepts the word in that cycle (timestamp_sync.vhd:131-133).
- TS-REQ-50 states `TS_MSG_VLD` is low during `RST`; `RST` does not clear `tsMsgVld_r`, and lines 131-133 can still set it in the first `RST` cycle (timestamp_sync.vhd:120, 131-138).
