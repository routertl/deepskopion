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

The daemon converts counts to time with the sample clock it announces in HELO (`sample_clk_hz`, 100000000). Every time in
the stream counts from the reset of the FPGA: edges, decoded records and the messages of the daemon itself. A client that
connects later sees the same times. The daemon uses the low 48 bits of the counter, so its times return to zero after 32.6
days at 100 MHz.

Decoded annotations carry nanoseconds; the host `EDGE_EVENTS` words carry microseconds and a sub-microsecond
extension (see `contracts/wave_stream_v1/README.md`).

## Where the time is taken

| Record | Time taken | Measured distance to the bus event |
|---|---|---|
| Edge | at the edge, behind the input filter | the same few clocks for every edge |
| I2C, SPI | when the record leaves the arbiter | 0.10 to 0.11 µs in the middle of the measured records, 0.18 µs at most |
| UART | when the record leaves the arbiter | 666 µs after the start bit for a single byte at 115200 baud; 770 µs for the first byte after the logger is switched on |

The distances were measured on the DE25 on 2026-12-15, with the edge loggers on the same lines as the reference (8819
records, 50724 edges), for each bus alone and for all buses together. A continuous UART stream and other baud rates were
not measured. Two records of different buses are in the order of their events when the events are farther apart than these
distances.
