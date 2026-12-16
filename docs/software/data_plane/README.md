# The data path in detail

The [software overview](../README.md) follows a record from the FPGA to the network. These pages hold the details:

* [Timing model](global_timing_model.md): the clock behind every record, and where each time is taken
* [Message formats](message_formats/overview.md): the record header, the payloads and the IDs
* [Stacked decoders](stacked_decoders.md): decoding a protocol that runs on top of another one
* [Event stream](wave_events_v1_spec.md): the format on TCP port 7476
