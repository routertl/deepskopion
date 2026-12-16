# FPGA Design

The FPGA part of Deepskopion listens to the board's input pins, decodes the bus traffic, and writes the records to the
board's memory. The same core, [`deepskopion_core.vhd`](https://github.com/routertl/deepskopion/blob/main/hw/rtl/deepskopion_core.vhd), is used on all three boards.
Each board has its own top-level file around it.

Facts verified against `9a036f95` on 2026-12-15.

```mermaid
flowchart LR
  pins[Input pins] --> filter[Input filters]
  filter --> loggers[Data loggers]
  loggers --> arbiter[Arbiter]
  arbiter -->|decoded records| framer[Framer]
  arbiter -->|edges| batcher[Edge batcher]
  batcher --> framer
  framer --> writer[DDR writer]
  writer --> ring[(Ring buffer in board memory)]
  regs[Registers] -.settings, counters.- loggers
```

## Blocks

| Block | File in `hw/rtl/` | What it does |
|---|---|---|
| Input filter | `emio/glitch_filter.vhd` | Brings each input into the 100 MHz clock and removes pulses that are too short for the protocol |
| Data loggers | `datalogger/` | One block per bus. Each one decodes its protocol and reports errors it sees on the bus |
| Arbiter | `datalogger/infra/arbiter/` | Takes the records of all loggers in turn (round robin). Each input has its own queue |
| Edge batcher | `datalogger/infra/edge_batcher_aggregator/` | Packs up to 32 edges of one line into one record |
| Framer | `datalogger/infra/zs_msg_framer/` | Adds the [record header](../software/data_plane/message_formats/common_header.md) |
| DDR writer | package `routertl/rr_ddr_stream` | Writes the records to the ring buffer: over AXI4 on the Zybo Z7-20 and the DE25, over the fabric interface (FIC) on the PolarFire SoC |
| Registers | `regbank/` | Settings, counters and the build identity. The list is in `project_regbank.yml` |
| Stimulus generator | `stimulus/` | Makes the test traffic for the [self-test](../getting_started/self_test.md) on the DE25 and the PolarFire SoC |

The loggers, the arbiter and their connections are generated from the
[data logger configuration](../getting_started/datalogger_mix.md) when the design is built.

## Clock and time

Sampling, decoding, the arbiter and the framer run on one 100 MHz clock. One 64-bit counter on the same clock gives
every record its time, in steps of 10 ns.

| Record | Where its time is taken |
|---|---|
| Edge | When the edge passes the input filter |
| UART, I2C, SPI, QSPI and CAN | When the decoded record leaves the arbiter |

The second case includes the time the record waited in the queues. The [timing model](../software/data_plane/global_timing_model.md)
has the details.

## When the memory buffer is full

The ring buffer is full when Linux does not read it fast enough. The DDR writer then stops, and the records wait in the
queues in the FPGA. The UART logger keeps its data as long as its own queue has room. The I2C, SPI and edge loggers can lose
data. Counters in the registers show the wait and the lost edges, and the capture daemon reports them in the stream.

## Pins

The voltage of each input is fixed by the board. Deepskopion has no level shifters and no voltage setting. The pins of
the default configuration are in [Default pins](DEFAULT_MIX_PINS.md).
