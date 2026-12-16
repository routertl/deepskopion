# Software

The software of Deepskopion is one program, the capture daemon. It runs under Linux on the FPGA board, reads the records
from memory, and sends them over the network. It is written in Python, with one part in C for edges, which arrive at the
highest rate. The source is in [`sw/stream/`](https://github.com/routertl/deepskopion/tree/main/sw/stream).

Facts verified against `9a036f95` on 2026-12-15.

```mermaid
flowchart LR
  ring[(Ring buffer in board memory)] --> daemon[Capture daemon]
  daemon <-->|registers| fpga[FPGA]
  daemon -->|TCP 7475| viewer[RouteWave]
  daemon -->|TCP 7475| own[Other programs]
  daemon -->|TCP 7476| events[Event clients]
```

## The path of a record

| Step | What happens |
|---|---|
| 1 | The FPGA writes the record to the ring buffer and moves the write position (`RING_COMMIT_PTR`) |
| 2 | The daemon reads everything up to that position. It checks on a timer, and an interrupt wakes it when the buffer is 75 % full |
| 3 | The daemon decodes the record and moves the read position (`RING_READ_PTR`), which frees the space |
| 4 | Every connected client receives the record |

The daemon reaches the buffer and the registers through `/dev/mem`, so it runs as root. There is no kernel driver to
build or load. The device tree keeps Linux away from the memory of the buffer.

## Connecting to it

| Port | Content | Format |
|---|---|---|
| TCP 7475 | Decoded records, edges and counters | [`wave_stream_v1`](https://github.com/routertl/deepskopion/blob/main/contracts/wave_stream_v1/README.md) |
| TCP 7476 | Decoded events with their original bytes | [`wave_events_v1`](data_plane/wave_events_v1_spec.md) |

[Reading the stream](../getting_started/reading_the_stream.md) has a Python client of about 20 lines. A client can also
switch a data logger on or off through port 7475.

## Starting it

The board image starts the daemon at boot. How it gets into the image is in the
[deployment contract](../DEPLOYMENT_CONTRACT.md).

| Command | Use |
|---|---|
| `python3 -m sw.stream --source ddr` | Serve the records of the FPGA. This is what the board runs |
| `python3 -m sw.stream --source replay:FILE --serve-once` | Serve a recorded buffer, on any PC |
| `python3 -m sw.stream --source stub` | Serve made-up data, to test a client |

## More

- [Record header](data_plane/message_formats/common_header.md) and [record types](data_plane/message_formats/event_and_datalogger_id_spec.md)
- [Timing model](data_plane/global_timing_model.md)
- [Stacked decoders](data_plane/stacked_decoders.md): decoding a protocol that runs on top of another one
- [Telemetry exporter](telemetry_exporter.md): CPU load, memory and interrupt rates of the board. It is not part of the board images
