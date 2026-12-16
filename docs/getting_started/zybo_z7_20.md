# Build and run on the Zybo Z7-20

Preconditions: [Host setup](host_setup.md), and RouteRTL installed with the clone as the current directory, as in [Install RouteRTL and clone the repository](host_setup.md#install-routertl-and-clone-the-repository).

Built from an unpacked archive (no git history), the bitstream carries no build stamp in USR_ACCESS, so `rr hw bit-sha` cannot confirm on the board that it runs this build; a build from the clone carries the stamp.

The build runs Vivado 2024.1, so put it on `PATH` and set `XILINX_VIVADO` first, in the shell that runs the steps below.

`INSTALL_DIR` below is the directory that holds the `Vivado/2024.1` folder: the directory chosen in the Vivado installer, `/tools/Xilinx` by default. It is the directory for which `ls "$INSTALL_DIR/Vivado/2024.1/settings64.sh"` lists the file. When it is not known, `find / -path '*/Vivado/2024.1/settings64.sh' 2>/dev/null` prints that file's path; `INSTALL_DIR` is the part before `/Vivado/2024.1/settings64.sh`.

After a standard install, the installer's script does both:

```bash
INSTALL_DIR=/path/to/xilinx-install   # the directory Vivado was installed into
source "$INSTALL_DIR/Vivado/2024.1/settings64.sh"
```

An install copied to another directory, rather than installed there, keeps the original directory inside `settings64.sh`, so that script points at the wrong place. Set the two variables directly instead, with `INSTALL_DIR` the directory the copy holds `Vivado/2024.1` in; no vendor file needs editing:

```bash
INSTALL_DIR=/path/to/vivado-copy   # the directory the install was copied to
export XILINX_VIVADO="$INSTALL_DIR/Vivado/2024.1"
export PATH="$XILINX_VIVADO/bin:$PATH"
```

`vivado -version` then prints `vivado v2024.1`, and step 2 checks the same version. RouteRTL finds the pinned 2024.1 release through `XILINX_VIVADO`.

```bash
# 1. Select the board, then fetch the packages its committed lock names
rr target set zybo_datalogger
rr pkg install
pip install -r requirements.txt
# The simulations of this target use VHDL models of the Xilinx XPM macros. rr eda install-xpm downloads them once
# from GitHub into ~/.routertl/vendor_libs/xpm. Run it before the first simulation: an offline host needs it.
# Vivado's own XPM files are SystemVerilog and are not used here.
rr eda install-xpm

# 2. Check the host against the supported environment
python3 tools/preflight/ds_preflight.py --stage build

# 3. Build the bitstream (step 4 needs it). Check before it: `rr eda discover` lists vivado-2024.1 with its folder.
#    Without that line, XILINX_VIVADO does not name the folder of Vivado 2024.1 (see above this block).
#    If rr answers "Refusing to launch vivado (synth)", another FPGA tool is using the memory: close it or wait for it to
#    finish, then run the command again.
rr synth run
rr implementation run
rr bitstream run

# 4. Build the Linux image, which embeds the bitstream, and write it to a microSD card.
#    It needs step 3's implementation: without it, the Linux build stops with
#    "Implementation checkpoint not found".
#    The Python runtime of the image is built once from upstream Buildroot (1-3 h; 48 minutes on 2026-12-15 on a PC with
#    an Intel Core Ultra 7 258V, 8 cores, under WSL2; the last build command of this step took another 15 minutes).
#    CARD is the card's boot (FAT) partition in the host reader, for example /dev/sdb1.
#    rr linux tools install downloads several hundred MB of Ubuntu packages and can take half an hour or more.
#    rr linux tools install installs the host tools of this step first (it uses sudo apt-get; without sudo,
#    rr linux tools install --prefix ~/.local, see the host requirements below). rr install linux --prefix ~/.local
#    installs swig 4.2.1, which U-Boot's build needs, without sudo; it asks whether to append its PATH line to ~/.bashrc.
#    U-Boot on this board keeps its environment in uboot.env on the card. Without that file every board built from this
#    repository takes the same MAC address, 00:0a:23:00:00:00, from the device tree, so two boards on one network
#    collide. To give the board its own MAC, create the deployment descriptor runtimes/hw.local.yml once (ignored by git;
#    the cp line below) and set uboot_ethaddr under bench.targets.z7_20_primary to a locally administered MAC: first
#    octet 02, the other five free, unique on the network. The image build below then stages uboot.env with it.
#    Address: on a network without DHCP, write the board's static address into the image before this block; the image
#    reads it at every boot (git ignores the file). board-ip is the board's address, 24 the subnet's prefix length:
#      ( cd sw/linux/rootfs_overlay && mkdir -p etc/deepskopion && echo address=board-ip/24 > etc/deepskopion/network.conf )
rr linux tools install
rr install linux --prefix ~/.local
sw/linux/build_buildroot.sh && sw/linux/extract_python_overlay.sh
[ -e runtimes/hw.local.yml ] || cp runtimes/hw.example.yml runtimes/hw.local.yml
rr linux build
CARD=/dev/sdX1
rr linux flash-sd --device "$CARD"

# 5. Boot the board from the card with Ethernet connected, then attach RouteWave.
#    A new card has no address of its own: the board asks a DHCP server for one, or uses the static address written into
#    the image before step 4. Without either, the serial console (115200 8N1) prints "network: no DHCP lease; ...". These
#    commands on the console then set a static address for this boot only (lost at power-off):
#      mkdir -p /etc/deepskopion
#      echo address=board-ip/24 > /etc/deepskopion/network.conf    (24: the subnet's prefix length)
#      /etc/init.d/S40network restart
#    BOARD_IP is the address of the board; `ip -4 addr show eth0` on the console prints it.
#    RW is RouteWave as `rr ws update-viewer` installs it (Host setup, RouteWave).
BOARD_IP=board-ip
RW=~/.routertl/bin/routewave/routewave
"$RW" -c "stream attach $BOARD_IP:7475"

# 6. Arm the board-alone I2C self-test and print what the I2C data logger decoded
#    (BOARD_IP as in step 5; run from the clone, in the RouteRTL environment).
python3 -m sw.stream.testbench.live_capture_client --host "$BOARD_IP" --live-only --stim i2c --out i2c.json > capture.log
python3 -c 'import json
for tag, p in json.load(open("i2c.json"))["captured"]:
    if tag == 6:
        for a in p["annotations"]: print(a["ts_start"], a["channel_id"], a["kind"], a["text"])'
```

Output of step 6 on the board (2026-12-15), one row per printed line. The times are nanoseconds since the reset of the FPGA:

| Time (ns) | Channel | Record | Text |
|---|---|---|---|
| 118338754900 | 100 | `uart_disabled` | DISABLED |
| 118338828680 | 101 | `i2c_disabled` | DISABLED |
| 118343983130 | 101 | `i2c_enabled` | ENABLED |
| 118344111280 | 101 | `i2c_start` | START |
| 118344156280 | 101 | `i2c_byte` | 0xA0 ACK |
| 118344201280 | 101 | `i2c_byte` | 0xAB ACK |
| 118344246280 | 101 | `i2c_byte` | 0xCD ACK |
| 118344291280 | 101 | `i2c_byte` | 0x3E ACK |
| 118344297530 | 101 | `i2c_stop` | STOP |

Channel 101 is the I2C data logger. It decoded the stimulus write: START, the bytes 0xA0, 0xAB, 0xCD and 0x3E, each acknowledged, and STOP. The `uart_disabled` and `i2c_enabled` records mark the loggers being switched for the test. The times differ from run to run. The capture client writes its own record of the frames to `capture.log`. The other board-alone sources: [In-system self-test](self_test.md).

Expected warnings of step 3: the Vivado log of every Zybo Z7-20 build carries the critical warnings PSU-1 to PSU-4,
`PCW_UIPARAM_DDR_DQS_TO_CLK_DELAY_0` to `_3` `has negative value` (-0.050, -0.044, -0.035 and -0.100). These are the
DDR DQS-to-clock delays of the Zybo Z7-20 board preset that RouteRTL ships, and the board's DDR works with them.

Host requirements of step 4, on Ubuntu and Debian:

- `rr linux tools install` installs the programs Buildroot's dependency check requires and the tools `rr linux build` needs (it uses `sudo apt-get`). Without them, `sw/linux/build_buildroot.sh` stops at its pre-check with exit 2 and names the missing programs.
- Buildroot's own dependency check (`support/dependencies/dependencies.sh` of the pinned release) requires these programs on the host: `make`, `gcc`, `g++`, `bash`, `git`, `patch`, `perl`, `tar`, `wget`, `cpio`, `unzip`, `rsync`, `bc`, `cmp`, `find`, `xargs`, `which`, `sed` and `file`. A stock Ubuntu 24.04 install lacks some of them (`cpio` was missing on a WSL host). On a host where `rr` cannot run `apt-get` (no `sudo` for it), one line installs all of them:

  ```bash
  sudo apt-get install -y build-essential cpio unzip rsync bc wget file patch perl git diffutils findutils
  ```

  Buildroot builds the other host tools it needs (`bison`, `flex`, `dtc`, `pkg-config`, OpenSSL) itself, so none of them is a host requirement of `build_buildroot.sh`.
- On a host without a display (a server, a container), Vitis stops with `Xvfb is not available on the system` when `rr linux build` makes the first-stage boot loader and the device tree: `sudo apt-get install -y xvfb` installs it.
- `rr linux tools status` lists the tools `rr linux build` needs on the host: the ARM cross-compiler (`arm-linux-gnueabihf-gcc`), `mkimage`, `dtc` and the kernel build packages. Without them, `rr linux build` stops while compiling BusyBox with `arm-linux-gnueabihf-gcc: command not found`.
- Without sudo, `rr linux tools install --prefix ~/.local` installs the tools into `~/.local`. With it and `rr install linux --prefix ~/.local`, every step through `rr linux build` returned 0 on a fresh Ubuntu host under WSL with `routertl 5.8.1`, and `rr linux tools status` reported 36 tools on `PATH` and one missing, the optional `xpack-riscv-none-elf-gcc`.
- U-Boot's build generates its Python libfdt bindings with `swig`. `rr install linux --prefix ~/.local` installs swig 4.2.1, and `rr linux tools status` then lists it on `PATH`. Without swig on `PATH`, `rr linux build` stops before it builds and names it. swig 4.3 and later fail on U-Boot's `libfdt.i`, so a distribution package of 4.3 or later does not work.
- Without `uboot_ethaddr` in `runtimes/hw.local.yml` (step 4), `rr linux build` prints "uboot.env not staged: no uboot_ethaddr declared … U-Boot keeps its default environment." The card then carries no U-Boot environment file, and the board takes the device tree's MAC address 00:0a:23:00:00:00, the same on every board built this way; the board's IP address is unchanged ([First boot](first_boot.md)).
- WSL: a default WSL install appends the Windows `PATH` to the Linux one, and entries such as `/mnt/c/Program Files/...` contain a space. Buildroot refuses a `PATH` with a space and stops within seconds with `Your PATH contains spaces, TABs, and/or newline characters`. This line removes the entries with whitespace from the `PATH` of the current shell; a new shell restores them:

  ```bash
  export PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '[[:space:]]' | paste -sd:)"
  ```

  It runs before `sw/linux/build_buildroot.sh`. Vivado, put on the `PATH` earlier for step 3, is not needed by step 4 itself; if its install directory contains a space, the line removes it from the `PATH` and the `XILINX_VIVADO` variable still locates it.

RouteWave shows edge records in its Edge Scope. `stream status --json` in the RouteWave console reports the connection state.

In the RouteWave console, `export <file.vcd>` saves the session, and `open <file>` opens a saved capture (VCD, FST or ltrace).

The bitstream reaches the fabric from the card at boot, so a new bitstream goes to the board in a new card image.

The first boot, the network address and SSH: [First boot](first_boot.md).

## Connecting signals

**The inputs are 3.3 V logic. They are not 5 V tolerant.** Signals above 3.3 V need a level converter in front of the
board.

| Pmod pin | Use |
|---|---|
| 5 and 11 | Ground. One of them is connected to the ground of the observed circuit |
| 6 and 12 | 3.3 V supply of the board. They stay unconnected: a ground wire there short-circuits the supply |

The self-test needs no wiring. For other signals, the standard build uses the Pmod connectors JA and JB:

| Connector pin | Data logger | Signal |
|---|---|---|
| JA pin 1 | I2C 4 | SCL |
| JA pin 2 | I2C 4 | SDA |
| JA pin 3 | I2C 5 | SCL |
| JA pin 4 | I2C 5 | SDA |
| JA pin 7 | SPI 8 | CS |
| JA pin 8 | SPI 8 | MOSI |
| JA pin 9 | SPI 8 | MISO |
| JA pin 10 | SPI 8 | SCLK |
| JB pin 1 | UART 12 | RX, the line to listen to |
| JB pin 2 | UART 13 | RX, the line to listen to |
| JB pin 3 | Edge 1 | any signal |
| JB pin 4 | Edge 2 | any signal |
| JB pin 7 | Edge 3 | any signal |
| JB pin 8 | CAN 20 | RX output of a CAN transceiver |

The data loggers only listen. They do not drive the lines, and each input has a weak pull-up in the FPGA, so an open
input reads high. A CAN bus needs a CAN transceiver with a 3.3 V output between the bus and the board: the two wires of
the bus are not connected to the header. [Data logger configuration](datalogger_mix.md) describes other sets of data
loggers.

Sources: Digilent board file `zybo-z7-20` A.0 for the signal pins. The ground and supply pins are those of every 12-pin
Pmod connector, as printed in the Digilent reference manual of the earlier ZYBO board, 2017-02-27, section 16.
