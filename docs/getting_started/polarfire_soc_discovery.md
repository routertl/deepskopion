# Build and run on the PolarFire SoC Discovery Kit

On the kit used for testing, 4 of 50 cold boots with the FPGA image of this release stopped before the capture daemon
started (2026-12-16; a true rate of 3 to 19 % fits this count). Powering the kit off for at least 300 s and on again
is the way to retry. The [release notes](../RELEASE_NOTES.md) describe it.

RouteRTL installed in a Python 3.11 virtual environment, that environment active, and the clone as the current
directory, as in [Install RouteRTL and clone the repository](host_setup.md#install-routertl-and-clone-the-repository).

Preconditions:

| Item | Required value |
|---|---|
| Libero SoC | 2025.2, with a licence that covers the MPFS095T |
| Kit eNVM | the Hart Software Services (HSS) of Microchip's `polarfire-soc-discovery-kit-reference-design`, programmed once with that release's FlashPro Express job. The DeepSkopion build does not write the eNVM. |
| microSD card | at least 1 GB, in a card reader on the build host |
| Serial console | the kit's console (MMUART_4, `ttyS0` on the kit), on the FlashPro5's USB serial port, at 115200 8N1 |
| Ethernet | the kit's Ethernet port, on the build host's IPv4 subnet (cabled to the host or to a switch). With a DHCP server on that network the image takes a leased address; without one it has no address until step 9 sets one on the serial console |
| RISC-V compiler (step 5) | a bare-metal RISC-V GCC with a C library (newlib), for the Hart Software Services. Ubuntu's `gcc-riscv64-unknown-elf` package has no C library. Step 5 names the two ways the build takes such a compiler. |
| Host libraries (step 3) | on Ubuntu 24.04: `sudo apt-get install -y libglib2.0-0t64 libxslt1.1` (the Libero build's PS configuration step needs them) |

The card image alone (no kit attached) needs steps 1-2, then `rr project create` in place of step 3 (it generates
the MSS component the boot chain is built from), then steps 5-8. Step 4 needs the kit and a lease on it.

The kit's MSS component is generated locally from the committed configuration ([`hw/libero/pfsoc/mss/README.md`](https://github.com/routertl/deepskopion/blob/main/hw/libero/pfsoc/mss/README.md)).

```bash
# 1-2. Select the board, fetch its packages, and check the host against the supported environment
rr target set pfsoc_datalogger
unset RR_TARGET    # an exported RR_TARGET would override the target set above
rr pkg install
pip install -r requirements.txt
python3 tools/preflight/ds_preflight.py --stage build

# 3. Build the FPGA design (Libero SoC); the result is a FlashPro Express job. Check before it:
#    `rr eda discover` lists libero-2025.2 with its folder. Without that line LIBERO_DIR names it, for example
#    export LIBERO_DIR=/srv/eda/microchip/libero_soc/Libero_SoC
rr synth run
rr implementation run
rr bitstream run

# 4. Program the fabric and its design-initialisation data over the kit's embedded FlashPro5,
#    under a lease on the kit (RouteRTL refuses a hardware command without one)
rr lease run polarfire-soc-discovery -- rr program run

# 5. The bare-metal RISC-V compiler of the Hart Software Services (HSS), built in step 7. It needs a C library
#    (newlib); Ubuntu's gcc-riscv64-unknown-elf, which `rr linux tools install` installs, has none. The build takes
#    either of:
#    - the xPack riscv-none-elf-gcc, with its bin directory on PATH (no setting);
#    - another toolchain with newlib, for example the AMD Vitis riscv64-unknown-elf tree or Microchip SoftConsole,
#      named by its prefix in the linux block of targets/pfsoc_datalogger.yml:
#        hss_cross_compile: /path/to/toolchain/bin/riscv64-unknown-elf-
#      For this project the Vitis tree is not picked up from its install path or from PATH.
#    Expected: rr linux doctor lists Hart Software Services as a warning ("hss.bin not built yet."), not a failure.
#    The HSS build also needs the MSS component that step 3 (or `rr project create`) generates with Libero, so it
#    runs after those steps; without the component it stops with "No current MSS component generated".
rr linux doctor

# 6-8. Build the riscv64 Python runtime of the image once from upstream Buildroot (1-3 h), then the boot chain,
#    kernel, root file system and card image, then write the whole card image. The commands are chained, so a failed
#    step stops the ones after it and an older image is never written.
#    rr linux tools install installs the host tools of steps 6 and 7 (it uses sudo apt-get). The card image of step 8
#    also needs mtools and fdisk, which it does not install: sudo apt-get install -y mtools fdisk
#    CARD is the whole card (`lsblk` lists it as TYPE disk), with none of its partitions mounted. The last command
#    shows the card, asks for its serial (or its kernel name when it reports none) before it erases anything,
#    refuses a mounted or non-removable disk, and reads the card back.
#    Address: on a link without DHCP, the kit needs a static address. Two ways, either before this block:
#    - as a kernel argument (ds_ip=), as on the DE25: create the deployment descriptor runtimes/hw.local.yml once
#      (ignored by git) and set addr (and prefix, or delete it) under bench.resources.pfsoc_address:
#        [ -e runtimes/hw.local.yml ] || cp runtimes/hw.example.yml runtimes/hw.local.yml
#      The block then passes that address to rr linux sdcard, which writes it into the image's boot script
#      (BOOTARGS below; the image prints
#      "network: eth0 uses user-supplied static address" at every boot);
#    - or in the image: board-ip is the kit's address, 24 the subnet's prefix length (git ignores the file):
#        ( cd sw/linux/rootfs_overlay && mkdir -p etc/deepskopion && echo address=board-ip/24 > etc/deepskopion/network.conf )
#    WSL: the line below drops the Windows PATH entries that contain a space, which Buildroot refuses
#    (host requirements below).
export PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '[[:space:]]' | paste -sd:)"
CARD=/dev/sdX
BOOTARGS="$(python3 tools/check_bench_ip.py --target pfsoc --print-bootargs 2>/dev/null)"
rr linux tools install &&
  sw/linux/pfsoc/build_python_overlay.sh &&
  rr linux build &&
  rr linux sdcard ${BOOTARGS:+--bootargs "$BOOTARGS"} &&
  rr linux flash-sd --image --device "$CARD"

# 9. Put the card in the kit (J17) and power it on. On the serial console the image prints its network status:
#    "network: eth0 acquired a DHCP lease" (read the address on the console with `ip -4 addr show eth0`), or
#    "network: no DHCP lease; ...", or, with an address written into the image before steps 6-8, "network: eth0 uses
#    user-supplied static address". Without either, set a static address on the console, for this boot only (lost at power-off):
#      mkdir -p /etc/deepskopion
#      echo address=board-ip/24 > /etc/deepskopion/network.conf    (24: the subnet's prefix length)
#      /etc/init.d/S40network restart
#    Then wait until the daemon listens at that address (at most 3 minutes) and attach RouteWave.
#    BOARD_IP is that address (First boot). RW is RouteWave as `rr ws update-viewer` installs it (Host setup, RouteWave).
BOARD_IP=board-ip
RW=~/.routertl/bin/routewave/routewave
python3 tools/wait_for_port.py "$BOARD_IP" 7475 --timeout 180
"$RW" -c "stream attach $BOARD_IP:7475"

# 10. Arm the board-alone I2C self-test and print what the I2C data logger decoded
#     (BOARD_IP as in step 9; run from the clone, in the RouteRTL environment).
python3 -m sw.stream.testbench.live_capture_client --host "$BOARD_IP" --live-only --stim i2c --out i2c.json > capture.log
python3 -c 'import json
for tag, p in json.load(open("i2c.json"))["captured"]:
    if tag == 6:
        for a in p["annotations"]: print(a["ts_start"], a["channel_id"], a["kind"], a["text"])'
```

Output of step 10 on the board (2026-12-15), one row per printed line. The times are nanoseconds since the reset of the FPGA:

| Time (ns) | Channel | Record | Text |
|---|---|---|---|
| 73513891050 | 100 | `uart_disabled` | DISABLED |
| 73519204330 | 101 | `i2c_enabled` | ENABLED |
| 73519402030 | 101 | `i2c_start` | START |
| 73519447030 | 101 | `i2c_byte` | 0xA0 ACK |
| 73519492030 | 101 | `i2c_byte` | 0xAB ACK |
| 73519537030 | 101 | `i2c_byte` | 0xCD ACK |
| 73519582030 | 101 | `i2c_byte` | 0x3E ACK |
| 73519588280 | 101 | `i2c_stop` | STOP |

Channel 101 is the I2C data logger. It decoded the stimulus write: START, the bytes 0xA0, 0xAB, 0xCD and 0x3E, each acknowledged, and STOP. The `uart_disabled` and `i2c_enabled` records mark the loggers being switched for the test. The times differ from run to run. The capture client writes its own record of the frames to `capture.log`. The other board-alone sources: [In-system self-test](self_test.md).

Host requirements of steps 6 to 8, on Ubuntu and Debian:

- `rr linux tools install` installs the programs Buildroot's dependency check requires and the tools `rr linux build` needs (it asks before it runs `sudo apt-get`). Without them, `sw/linux/pfsoc/build_python_overlay.sh` stops before it clones anything and names the missing programs. On a host where `rr` cannot run `apt-get`, this line installs what Buildroot requires:

  ```bash
  sudo apt-get install -y build-essential cpio unzip rsync bc wget file patch perl git diffutils findutils
  ```

- `rr linux tools install` needs root: it installs packages with `apt-get` and programs into `/usr/local`. Without sudo, `rr linux tools install --prefix ~/.local` installs the tools into `~/.local`, swig 4.2.1 included. It then asks whether to append its `PATH` line to `~/.bashrc`, and the `&&` chain of steps 6-8 continues only after that question is answered: run `rr linux tools install --prefix ~/.local` once on its own before the block, answer it, and replace the block's `rr linux tools install` with the same `--prefix` command.
- `rr linux sdcard` assembles the card image with mtools and sfdisk (package fdisk); `rr linux tools install` does not
  install them:

  ```bash
  sudo apt-get install -y mtools fdisk
  ```

- WSL: a default WSL install appends the Windows `PATH` to the Linux one, and entries such as `/mnt/c/Program Files/...` contain a space. Buildroot refuses such a `PATH` and `build_python_overlay.sh` stops, after cloning Buildroot, with `Your PATH contains spaces, TABs, and/or newline (\n) characters`. The `export PATH=...` line in the block above removes those entries from the current shell; a new shell restores them.

The fabric stays programmed across power cycles; step 4 is repeated only for a new FPGA build. The card holds the
kernel, the root file system and the capture daemon. The first boot follows [First boot](first_boot.md).

Between two power-ons the kit stays off for at least 300 s. After a shorter off time the next boot can stop in the
boot loader, with `DDR-Hi size is 888 MiB` as its last console line: on the kit used for testing, 9 of 9 cold boots
stopped there after about 70 s off following a boot that ran 300 s, and 0 of 24 stopped there after at least 300 s
off. Of those 24, 4 stopped later, before the capture daemon started. The [release notes](../RELEASE_NOTES.md) describe
this. A boot that stopped is recovered by powering the kit off for at least 300 s and on again.

## Connecting signals

**The inputs are 3.3 V logic. They are not 5 V tolerant.** Signals above 3.3 V need a level converter in front of the
kit.

**Jumper J45 selects the voltage of these inputs.** Pins 1 and 2 bridged is 3.3 V, the default of the kit and the
setting DeepSkopion needs. Pins 2 and 3 bridged is 2.5 V.

| Pin of J10 | Use |
|---|---|
| 6, 9, 14, 20, 25, 30, 34 and 39 | Ground. One of them is connected to the ground of the observed circuit |
| 1 and 17 | 3.3 V supply of the kit. They stay unconnected |
| 2 and 4 | 5 V supply of the kit. They stay unconnected: 5 V on an input can damage the FPGA |

The self-test needs no wiring. For other signals, the standard build uses J10, the 40-pin Raspberry Pi header:

| Pin of J10 | Data logger | Signal |
|---|---|---|
| pin 7 | I2C 4 | SCL |
| pin 11 | I2C 4 | SDA |
| pin 12 | I2C 5 | SCL |
| pin 13 | I2C 5 | SDA |
| pin 15 | SPI 8 | CS |
| pin 16 | SPI 8 | MOSI |
| pin 18 | SPI 8 | MISO |
| pin 22 | SPI 8 | SCLK |
| pin 29 | UART 12 | RX, the line to listen to |
| pin 31 | UART 13 | RX, the line to listen to |
| pin 32 | Edge 1 | any signal |
| pin 33 | Edge 2 | any signal |
| pin 35 | Edge 3 | any signal |
| pin 36 | CAN 20 | RX output of a CAN transceiver |

The data loggers only listen. They do not drive the lines, and each input has a weak pull-up in the FPGA, so an open
input reads high. A CAN bus needs a CAN transceiver with a 3.3 V output between the bus and the board: the two wires of
the bus are not connected to the header. [Data logger configuration](datalogger_mix.md) describes other sets of data
loggers.

Source: Microchip, PolarFire SoC Discovery Kit schematic, revision 2 (`SCH_090423_01`), sheet 8 for J10 and sheet 11 for
J45. A kit of another revision can differ: the schematic of that revision applies.
