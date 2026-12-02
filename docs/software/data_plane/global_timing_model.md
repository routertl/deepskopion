# Global Timing Model

The time base every capture record carries, as the fabric builds it.

Facts verified against `380daeb1` on 2026-11-28.

## Clock and counter

| Item | Value | Source |
|---|---|---|
| System clock (`clk_sys`) | 100 MHz on the Zybo Z7-20, the DE25 and the PolarFire SoC Discovery Kit | `G_SYS_CLK_HZ` in `hw/rtl/deepskopion_core.vhd` (default) and the DE25 and PolarFire SoC tops |
| Counter | one free-running 64-bit counter, `timestamp_r` | `hw/rtl/deepskopion_core.vhd` |
| Increment | 1 per `clk_sys` cycle; no prescaler | `hw/rtl/deepskopion_core.vhd` |
| One count | 10 ns at 100 MHz | |
| Range | 2^64 counts, about 5,800 years at 100 MHz | |
| Reset | 0 at the system reset | |

## Where the counter goes

| Consumer | Bits | Note |
|---|---|---|
| Common Message Header `timestamp` field | all 64 bits | the frame's own time; see [common_header.md](message_formats/common_header.md) |
| Data loggers (`TIMESTAMP` port) | the low 32 bits | each logger stores its own slice in its payload words |
| UART, I2C, QSPI and level payload words | `TIMESTAMP(15 downto 0)` in bits [23:8] | 16 bits of 10 ns counts: wraps every 655.36 µs |
| Edge event and SYNC words | `TIMESTAMP(23 downto 0)` in bits [23:0] | 24 bits of 10 ns counts: wraps every 167.77 ms; the edge-batch aggregator rebuilds the 64-bit time from the frame timestamp |

A payload slice is a short local field. The full time of a record is the 64-bit header timestamp of its frame.

## Host side

The daemon converts counts to time with the sample clock it announces in HELO (`sample_clk_hz`, 100000000).
Decoded annotations carry nanoseconds; the host `EDGE_EVENTS` words carry microseconds and a sub-microsecond
extension (see `contracts/wave_stream_v1/README.md`).
