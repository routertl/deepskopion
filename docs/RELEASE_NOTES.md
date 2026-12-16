# Release Notes

## 0.1.0

Facts verified against `cfecf511` on 2026-12-02.

Deepskopion decodes traffic from several buses at once in the FPGA fabric, stamps every record from one hardware counter, and streams the records over TCP from a Linux daemon on the board.

### Targets

One target per FPGA vendor:

| Board | Target | Device | Toolchain | Status |
|---|---|---|---|---|
| Digilent Zybo Z7-20 | `zybo_datalogger` | AMD Zynq-7000 `xc7z020clg400-1` | Vivado 2024.1 | Supported |
| Terasic DE25 | `de25_datalogger` | Altera Agilex 5 | Quartus Prime Pro 25.3.1 | Supported |
| Microchip PolarFire SoC Discovery Kit | `pfsoc_datalogger` | Microchip PolarFire SoC `MPFS095T-1FCSG325E` | Libero SoC 2025.2 | Supported |

### Default data logger configuration

Each target builds the same nine data loggers, read on the board's external header pins.

| Data logger | Count | Instances |
|---|---|---|
| UART | 2 | UART 12, UART 13 |
| I2C | 2 | I2C 4, I2C 5 |
| SPI | 1 | SPI 8 |
| CAN (classic CAN and CAN FD) | 1 | CAN 20 |
| Edge | 3 | Edge 1, Edge 2, Edge 3 |

Other configurations, including QSPI and JTAG data loggers, are built with the configurator ([Data logger configuration](getting_started/datalogger_mix.md)).

### Board-alone self-test

The SPI stimulus also arms the on-chip SPI responder, which answers each SPI byte on MISO. Requested together with the SPI stimulus, the SPI edge route is written before the first byte, so Edge 1, Edge 2 and Edge 3 see the transfer.

The default targets generate bus traffic for six of the nine data loggers, so those six capture with the board alone: Edge 1, Edge 2, Edge 3, I2C 4, SPI 8 and UART 12. I2C 5, UART 13 and CAN 20 have no board-alone source and need external traffic on their header pins. The reach is the same on all three boards and is measured in simulation by `test_selftest_coverage.py`; on the Zybo Z7-20 it is also measured on the board (see Tested on the board).

### Requirements

| Item | Version |
|---|---|
| RouteRTL | `routertl 5.9.0`, installed from PyPI |
| Python | `>= 3.11, < 3.15` |
| RouteWave | `2.4.0` |
| Vivado (Zybo Z7-20) | `2024.1`, ML Standard or ML Enterprise |
| Quartus Prime Pro (DE25) | `25.3.1` with patch 1.02 |
| Libero SoC (PolarFire SoC Discovery Kit) | `2025.2` |
| Host | x86_64 Linux, 24 GB RAM (32 GB recommended), 60 GB free disk |

### Tested on the board

| Board | Tested |
|---|---|
| Zybo Z7-20 | Every step through the bitstream follows the README on a second machine, from a fresh clone with `routertl 5.9.0` from PyPI (2026-12-15), with timing met (post-route WNS +0.154 ns, WHS +0.008 ns). With that bitstream and the capture daemon of this release, the board-alone UART, I2C, SPI and Edge captures decode exactly with 0 error annotations, and every status record names the build. The FPGA's USR_ACCESS read-back matches the bitstream. When the FPGA is programmed again under the running daemon, the stream ends with one message, and the captures pass again after a restart. The card holds the Linux files of an earlier build. |
| Zybo Z7-20 | The image built by the README steps at `87d88829` (2026-11-24) boots from the microSD card, runs Python 3.12 and the capture daemon, and streams `wave_stream_v1`. The board-alone traffic of all six reachable data loggers decodes exactly: UART 12, I2C 4 and SPI 8 annotations; Edge 1 (the 4-edge vector, 200 / 320 / 280 ns), Edge 2 (the I2C write A0 AB CD 3E with four ACKs) and Edge 3 (SPI MOSI DE AD BE EF, MISO A5 5A C3 3C), decoded from the edge words. Evidence `79ad423a`. The same captures passed on the image built at `8b9dc7b5` (2026-11-18), evidence `b23c67ed`. |
| Zybo Z7-20 | The FPGA build follows the README with `routertl 5.8.0` from PyPI on a second machine, in a fresh virtual environment with a fresh home directory: every step through the bitstream exits 0, with post-route WNS +0.112 ns and WHS +0.013 ns (clone at `6b8274e`, 2026-12-01). The Linux image and board steps were not part of that run. |
| Zybo Z7-20 | The image built at `ca435af2` with `routertl 5.8.0` from PyPI boots from the microSD card and streams `wave_stream_v1`; the FPGA's USR_ACCESS read-back matches the built bitstream, every status record names the build, and the board-alone UART, I2C, SPI and Edge captures decode with 0 decode errors (2026-12-01). |
| Zybo Z7-20 | The release source at `cfecf511`, built on a second machine from a fresh clone with `routertl 5.8.0` from PyPI and only the README's environment settings: every step through the bitstream exits 0, with post-route WNS +0.144 ns and WHS +0.022 ns. That bitstream, on a microSD card with the Linux files built at `ca435af2`, boots on the board and streams `wave_stream_v1`; the FPGA's USR_ACCESS read-back matches the bitstream, every status record names the release build, and the board-alone UART, I2C, SPI and Edge captures decode with 0 decode errors and 0 error annotations (2026-12-02). |
| Zybo Z7-20 | A bench image that adds two CAN FD controllers to the data logger design, built at `2b50f7ef`, on 2026-11-26: the two controllers exchange frames on the board's CAN bus while the board-alone UART, SPI and I2C traffic runs, and RouteWave 2.7.0 decodes all four live. The last frame of the recording of that run showed the Datalogger counters UART 104, SPI 143, I2C 63, CAN 731 and CANFD 25; `docs/images/datalogger_live_canfd.png` shows a CAN FD frame with extended identifier 0x1F000001 and 8 data bytes. The default image has no CAN FD controllers. |
| Zybo Z7-20 | The microSD card, built on a second machine from a fresh clone with `routertl 5.9.0` from PyPI and the commands of the guide only (2026-12-15): a cold boot starts the capture daemon without any setting, the address commands of the guide connect it, and the board-alone UART, I2C, SPI and Edge captures decode exactly with 0 error annotations; every status record names the build. |
| Zybo Z7-20 | The recording in the README (`docs/images/live_capture.gif`), made on 2026-12-15 with RouteWave 2.8.2, installed by RouteRTL 5.9.0: the standard build, from the tree of this release before its README commit. The board generates the UART, SPI, I2C and edge traffic itself. The last frame shows the Datalogger counters UART 66, SPI 90, I2C 40 and ERRORS 0. |
| DE25 | The FPGA image and the microSD card, both built from the release source of 2026-12-16, the card files on a second machine with `routertl 5.9.0` from PyPI and the commands of the guide: the board boots Linux from the card without any setting and streams `wave_stream_v1`, the board-alone UART, I2C, SPI and Edge captures decode exactly with 0 error annotations, and every status record names the build. |
| DE25 | Every step through the FPGA image follows the README on a second machine, from a fresh clone with `routertl 5.9.0` from PyPI (2026-12-15), with timing met (WNS +3.682 ns). With that image and the capture daemon of this release, the board-alone UART, I2C, SPI and Edge captures decode exactly with 0 error annotations, and every status record names the build. The card holds the Linux files of an earlier build. |
| DE25 | A fresh clone at `8ce1c03d` with `routertl 5.6.0` from PyPI in a clean virtual environment builds the image, programs the board, boots Linux from the microSD card and streams `wave_stream_v1` from the capture daemon. The board-alone UART, I2C, SPI and Edge captures decode exactly and RouteWave 2.5.3 accepts each stream. The run sets `RR_NO_CONFINE_HINT=1`, because without it `rr` under an unconfined board lease prints a hint on standard output ahead of its `--json` output. Evidence `ea429091`. |
| DE25 | The FPGA image built at `ca435af2` with `routertl 5.8.0` from PyPI (timing met), programmed onto the board with the microSD card built at `380daeb1`, streams `wave_stream_v1`; the board-alone UART, I2C, SPI and Edge captures decode with 0 decode errors and 0 error annotations, and every status record names the build (2026-12-01). |
| DE25 | The FPGA image and the microSD card, both built at `ca435af2` with `routertl 5.8.0` from PyPI: the board boots Linux from the card and streams `wave_stream_v1`, every status record names the build, and the board-alone UART, I2C, SPI and Edge captures decode with 0 decode errors and 0 error annotations (2026-12-02). |
| DE25 | The release source at `cfecf511`, built on a second machine from a fresh clone with `routertl 5.8.0` from PyPI and only the README's environment settings: every step through the FPGA image exits 0, with timing met (WNS +4.331 ns) (2026-12-02). |
| PolarFire SoC Discovery Kit | Every step through the programming job follows the README on a second machine, from a fresh clone with `routertl 5.9.0` from PyPI (2026-12-15), with timing met (0 setup and 0 hold violations). With that job and the capture daemon of this release, the board-alone UART, I2C, SPI and Edge captures decode exactly with 0 error annotations, and every status record names the build. The card holds the Linux files of an earlier build. |
| PolarFire SoC Discovery Kit | Linux boots, the capture daemon runs, and the self-test traffic of all six board-alone data loggers decodes exactly: UART, I2C and SPI annotations, and the three edge vectors, including SPI MOSI DE AD BE EF and MISO A5 5A C3 3C (2026-11-19). |
| PolarFire SoC Discovery Kit | The FPGA image built at `ca435af2` with `routertl 5.8.0` from PyPI (timing met: 0 setup and 0 hold violations), programmed onto the kit with the microSD card built at the same commit: 4 of 4 cold boots reach the capture daemon, every status record names the build, and the board-alone UART, I2C, SPI and Edge captures decode with 0 decode errors and 0 error annotations (2026-12-02). |

The release source `cfecf511` differs from the source of the `ca435af2` board images only by three commits of style edits in the UART, I2C and QSPI data loggers. Their port and generic lists are unchanged, and the 47 simulation tests give the same verdicts at both commits.

### Known limitations

| Area | Limitation |
|---|---|
| Card image | The capture daemon and its library for edges come from the same build. A newer daemon on the card of an older build stops at the start with a message that ends in `rebuild it`; a new card image from the same commit holds both. |
| Self-test reach | Three of the nine default data loggers need external traffic (see Board-alone self-test). |
| UART data loggers | A UART data logger measures the baud rate once, on the first traffic after it is enabled, and takes the shortest pulse as one bit. The measurement ends when the line has been idle for 16 times that pulse. If the traffic up to then has no one-bit pulse, the measured rate is too low, and the data logger reports wrong bytes or start errors until it is enabled again. With 8N1 framing, 28 of the 256 byte values have no one-bit pulse when sent alone, for example 0x00, 0x30 (the character `0`) and 0xC0. To avoid this, enable the data logger again and let the first byte after that have a one-bit pulse, for example 0x55, or enable it while bytes follow each other without long gaps. The UART data logger has no setting for the baud rate. Measured on the DE25 on 2026-12-15; all three boards use the same UART data logger. |
| DE25 | Step 8 of the guide, writing the card in a card reader with `rr linux flash-sd`, is not tested for this release: the tested card was written over the network. |
| PolarFire SoC Discovery Kit | On fabrics built from source before 2026-11-20, the edge loggers recorded extra edges on the SPI MISO and MOSI lines around the transfer at the first edge-logger enable after a cold power-on (2026-11-19 and 2026-11-24); the decoded SPI bytes were correct, and the nine repeat captures of 2026-11-19 showed none. A fix of 2026-11-20 clears the edge detector at enable. On a fabric built from the source of 2026-11-26, two first enables after a cold power-on (2026-11-27) recorded the transfer's exact edge counts (SCLK 64, MOSI 16, MISO 20), no MISO edge outside the transfer and one MOSI edge outside it, within the one routing edge per line the check allows; in the same capture every board-alone data logger decoded exactly. |
| PolarFire SoC Discovery Kit | On the kit used for testing, 4 of 50 cold boots with the FPGA image of this release stopped before the capture daemon started (2026-12-16; a true rate of 3 to 19 % fits this count). Powering the kit off for at least 300 s and on again is the way to retry. The kit had been off for at least 300 s before each of these boots, so that does not prevent a stop. The console stops during the start of Linux, stops in U-Boot, or fills with lines that contain `sbi_emulate_csr_read`. The cause is not identified. The microSD card in the kit was from an earlier build, so the count says nothing about a card built from this release. With images built before this release, 4 of 24 boots stopped on 2026-12-10, 1 of 2 on 2026-12-11 and 2 of 3 on 2026-12-12. |
| PolarFire SoC Discovery Kit | A build from a clone of the public repository is not tested. A build on a second machine, from a fresh clone of this release's source with `routertl 5.8.0` from PyPI and only the README's environment settings, completes through the bitstream with timing met (2026-12-02). |
| DE25 | Over 2.6 to 2.8 s windows the daemon drains the DDR ring at 19.36e6 to 19.47e6 B/s against a 20.0e6 B/s ring write (image built at `2104e288`, 2026-11-11). Over 65 s the same image drained 1.36e6 B/s less than the write, so a sustained full-rate write fills the 256 MiB ring in about 3 minutes. |
| CAN FD | Decoding of CAN FD frames is tested on the Zybo Z7-20 against CAN FD traffic generated inside the FPGA (see Tested on the board). Capture of a CAN FD signal from the external header pins is not tested. |
| JTAG data logger | Records no live traffic on the DE25 and the PolarFire SoC Discovery Kit, whose tops tie the tap it reads to constants. Not part of the default configuration. |
| RouteRTL | DeepSkopion needs `routertl` 5.9.0 or later. The target locks record 5.9.0; with an older `routertl`, `rr lock --check` reports them stale and `rr lint` does not run the `hooks.pre_lint` generators of the target files. |
