# DeepSkopion

DeepSkopion is a data logger for digital buses that runs on an FPGA development board. The pins of the board are connected to the lines of a system under test, and DeepSkopion records what happens on them: UART, I2C, SPI, CAN and others, all at the same time.

It is made for debugging systems where several buses work together and the order of events matters. Did the SPI transfer finish before the I2C write? Did the CAN frame come before the UART message, or because of it? All records are timed by the same counter in the FPGA, so the events of all buses end up on one timeline.

The protocols are decoded in the FPGA itself, not later in software. What leaves the board is not a long list of signal changes but finished results: a byte on the UART, an I2C write with its address and acknowledge, a CAN frame.

![UART, SPI, I2C and edge traffic arriving live in the viewer](docs/images/live_capture.gif)

*RouteWave attached to a Zybo Z7-20 while the self-test sends UART, SPI, I2C and edge traffic.*

## Supported boards

DeepSkopion has been tested on three different boards from three different vendors:

| Board | FPGA | Build guide |
|---|---|---|
| Digilent Zybo Z7-20 | AMD Zynq-7000 | [Zybo Z7-20](docs/getting_started/zybo_z7_20.md) |
| Terasic DE25 | Altera Agilex 5 | [DE25](docs/getting_started/de25.md) |
| Microchip PolarFire SoC Discovery Kit | Microchip PolarFire SoC | [PolarFire SoC Discovery Kit](docs/getting_started/polarfire_soc_discovery.md) |

In practice, DeepSkopion can be deployed on any SoC system, including custom boards, by adjusting the pinout and, on new parts, potentially the interface between the FPGA and the processor. A port needs a processor that runs Linux, and memory that both sides can reach. The loggers stay the same; the top level, the clocks and the memory port are adapted to the board. The [design description](FDD.md) lists what differs between the three boards.

Each build guide goes through the same steps: select the board, build the FPGA design, build the Linux image and write it to a card, program the FPGA (the Zybo loads its design from the card), then boot and attach RouteWave or a custom client.

An AI agent can do this work as well: it is pointed to this repository and told to build DeepSkopion. [Building](#building) has the prompt.

## Supported protocols

- UART
- I2C
- SPI and QSPI
- CAN and CAN FD
- JTAG (listening only)
- Edges: the time at which a signal changes, for everything that has no decoder

The standard build has nine loggers: two UART, two I2C, one SPI, one CAN and three for edges. Other combinations are possible. A small tool takes the number of loggers of each kind and checks that they fit on the free pins of the board ([Data logger configuration](docs/getting_started/datalogger_mix.md)).

| | |
|---|---|
| Loggers at the same time | 9 in the standard build; 11 is the largest set run on a board so far |
| Time step | 10 ns |
| Order of events | edges: exact to the time step; I2C and SPI records: in order when they are more than 0.2 µs apart; a single UART byte: listed up to 0.8 ms late (at 115200 baud) |
| Fastest traffic recorded on a board so far | UART 1 Mbaud, I2C 200 kHz, SPI 2 MHz; CAN 250 kbit/s and CAN FD 2 Mbit/s on the Zybo with a separate test build. These are the speeds that were tried, not the limits of the design |
| Recording buffer | 256 MB on each board |

The inputs are 3.3 V logic and are **not** 5 V tolerant. A CAN bus needs a transceiver between the bus and the board. The section "Connecting signals" in each board guide shows the pins to use, the ground pins, and the pins to stay away from.

## First steps

**On a board, without any wiring.** The board can generate UART, I2C, SPI and edge traffic by itself. This feeds six of the nine loggers of the standard build; the other three need external traffic on their pins. Depending on the board, the FPGA logic and/or the processor side serve as data generators. On the Zynq, for example, the EMIO interface can drive I2C from the processor into the FPGA logic, where the I2C logger decodes it. This shows the whole chain working before any external signal is connected. The [self-test guide](docs/getting_started/self_test.md) lists the source of each logger. The viewer then shows a list like this one, with an SPI transfer, a UART byte and an I2C write:

![An SPI transfer, a UART byte, an I2C write and an edge in one list](docs/images/datalogger_live.png)

*Each byte is decoded in the FPGA and stamped with the internal counter. The rows interleave in time order.*

**Without a board.** Every logger can also be run in simulation on a Linux PC, with the NVC simulator. Part of the simulations runs with GHDL as well. After the [host setup](docs/getting_started/host_setup.md):

```bash
rr eda install nvc        # the simulator; asks for the password, not needed with NVC 1.19.3 or newer
rr pkg install
pip install -r requirements.txt
rr sim run test_i2c_datalogger
```

In a script or an agent session, `rr eda install nvc --yes` skips the sudo pre-flight.

This test sends an I2C write to the I2C logger and saves the waveform in `hw/sim/waves/`:

![An I2C write in simulation, with the logger's output below the bus signals](docs/images/sim_i2c_datalogger.png)

*An I2C write in simulation. At the cursor, the logger hands over the first byte, the address 0xA0.*

## How it works

DeepSkopion has two halves: the FPGA records, and Linux delivers. Both are on the same chip, and they meet in the memory of the board.

![From the loggers in the FPGA, through board memory and Linux, to the viewer](docs/images/architecture.svg)

**In the FPGA**, every logger listens to its own pins and works on its own. It follows the bus, puts the bits together into bytes or frames, and reports the errors it sees. All loggers hand their results to an arbiter, which takes them in turn and turns them into a single stream of records. The design is not complex, and it is a good one to learn from: each part is small, and each has its own simulation.

**Between the FPGA and Linux** there is a ring buffer, an area of memory that is filled from one side and emptied from the other. The FPGA writes the records into it without help from the processor. It tells Linux how far it has written, and Linux tells it how far it has read. When the buffer runs full, this is counted and reported, so a gap in a recording does not go unnoticed.

**In Linux**, a small program, the capture daemon, reads the buffer and sends the records over the network. It also switches the loggers on and off through registers in the FPGA.

The [system overview](docs/SYSTEM_OVERVIEW.md) follows the same path in more detail, with links to the [FPGA design](docs/hardware/fpga_design.md) and the [software](docs/software/README.md).

## Reading the records

The daemon has an open interface: a TCP connection on port 7475 that carries the decoded records. Any program can connect to it.

[RouteWave](https://github.com/djmazure/routewave) is the viewer in the pictures on this page. It shows the records live, next to the waveforms. The menu entry **File > Connect to Producer...** takes the address of the board and the port, for example `198.51.100.50:7475`.

For other programs, [Reading the stream](docs/getting_started/reading_the_stream.md) has a Python example of about 20 lines that prints every record with its time. The [format](contracts/wave_stream_v1/README.md) is documented and has a version number.

## Building

DeepSkopion is built with [RouteRTL](https://routertl.dev), which fetches the IP packages, runs the simulations, builds the FPGA design and the Linux image, and programs the board. `rr target set <target>` switches between the three SoC designs: `zybo_datalogger`, `de25_datalogger` and `pfsoc_datalogger`. There are no ready-made images to download yet. Each board guide goes from the empty SD card to the first recording.

For work with an AI agent, the agent is pointed to this repository with the prompt "Build DeepSkopion using RouteRTL".
Instructions for AI agents are in [AGENTS.md](AGENTS.md).

A build needs a Linux PC with 24 GB of memory (32 GB recommended), 60 GB of free disk space, and the FPGA tools for the board: Vivado, Quartus Prime Pro or Libero SoC. The exact versions, and which of them need a licence file, are in [Supported environment](docs/SUPPORTED_ENVIRONMENT.md).

RouteWave is installed through RouteRTL as well:

```bash
pip install routertl
rr ws update-viewer
rr routewave
```

RouteRTL does not check this download yet. The [release page](https://github.com/djmazure/routewave/releases) has the files with signed checksums for a check by hand.

RouteRTL is written by the author of DeepSkopion. It is the tool that was born along with DeepSkopion. It is free for individuals. Companies and other organizations need a licence after an evaluation period; see its [licence terms](https://pypi.org/project/routertl/). DeepSkopion itself needs no separate licence to be built. The vendor tools (Vivado, Quartus Prime Pro, Libero SoC) carry their own licences.

## Documentation

- [Getting started](docs/getting_started/README.md): from setting up a PC to the first recording
- [System overview](docs/SYSTEM_OVERVIEW.md): the path of a record through the system
- [The loggers](hw/rtl/datalogger/README.md), with a description of each protocol
- [Release notes](docs/RELEASE_NOTES.md): what was tested on each board, and the known limits

## Contributing

Bug reports, fixes and ideas are welcome. Another board or another protocol would be especially useful. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to send a change and how to test it.

## Licence

The FPGA design is under [CERN-OHL-W-2.0](LICENSES/CERN-OHL-W-2.0.txt) and the software under [MPL-2.0](LICENSES/MPL-2.0.txt). DeepSkopion can be used in a larger design or in a product, and the rest of that design keeps its own licence. Changes to DeepSkopion's own files stay under the same licences. The details are in [LICENSE.md](LICENSE.md), with the [attributions](ATTRIBUTIONS.md) and the [notes on redistribution](docs/REDISTRIBUTION.md).
