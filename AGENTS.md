# Instructions for AI agents

This file is for AI agents that build DeepSkopion. The [README](README.md) describes the project.

## Board

| Task | Target | Guide |
|---|---|---|
| Names no board, or names the Zybo Z7-20 | `zybo_datalogger` | [Zybo Z7-20](docs/getting_started/zybo_z7_20.md) |
| Names the DE25 | `de25_datalogger` | [DE25](docs/getting_started/de25.md) |
| Names the PolarFire SoC Discovery Kit | `pfsoc_datalogger` | [PolarFire SoC Discovery Kit](docs/getting_started/polarfire_soc_discovery.md) |

The Zybo Z7-20 is the board for a task without a name: the free edition of Vivado builds it, and the whole path has been tested, from a fresh clone to a
board that booted from the new card. A fresh clone is set to `de25_datalogger`, so the first step selects the target in every case.

## Preconditions

| Needed | Where it is described |
|---|---|
| Linux PC, x86_64, with a supported Ubuntu release, 24 GB RAM and 60 GB free disk | [Supported environment](docs/SUPPORTED_ENVIRONMENT.md) |
| Ubuntu packages, Python 3.11 or newer, NVC for the simulation | [Host setup](docs/getting_started/host_setup.md) |
| The FPGA tool of the board, in the version of the table, with its licence where it needs one | [Requirements](docs/getting_started/host_setup.md#requirements) |
| An ordinary user account with `sudo`. The Linux image is not built as root | [Host setup](docs/getting_started/host_setup.md) |
| Without a terminal: `sudo` that asks for no password. Otherwise the installers of RouteRTL refuse | |

The Ubuntu packages and the link for `libtinfo.so.5` in Host setup are part of the work. A missing FPGA tool, a missing licence, another operating system
or too little memory or disk space is not worked around: the agent reports what is missing and stops.

## FPGA tool

`rr eda discover` (after step 4) lists the FPGA tools RouteRTL finds. Before the first build command it must show the line of the board, with a folder:

| Board | Line | Command when the line is missing, in the shell that runs the build |
|---|---|---|
| Zybo Z7-20 | `vivado-2024.1` | `export XILINX_VIVADO=<folder>/Vivado/2024.1; export PATH="$XILINX_VIVADO/bin:$PATH"` |
| DE25 | `quartus-pro-25.3` | `export QUARTUS_ROOTDIR=<folder>/25.3/quartus` |
| PolarFire SoC Discovery Kit | `libero-2025.2` | `export LIBERO_DIR=<folder>/Libero_SoC` |

`<folder>` is where the tool was installed, for example `/tools/Xilinx` for Vivado. The person is asked for it when the line is missing. The tool is reported as
missing only when the person has named the folder, or there is no such folder, and `rr eda discover` still does not show the line. A search of the disk that finds
nothing is not enough: the report names the folder that was asked for and the answer of `rr eda discover`.

## Steps

The commands are for the Zybo Z7-20. The other boards use their own target name, and the commands and signs of success in their guides for steps 7 and 8.
Each command runs after the previous one has returned 0. The times of steps 7 and 8 were measured on 2026-12-15, on a PC with an Intel Core Ultra 7 258V,
8 cores, under WSL2.

| Step | Command | Time | Sign of success |
|---|---|---|---|
| 0. Host | The first command blocks of [Host setup](docs/getting_started/host_setup.md): `sudo apt-get update`, Ubuntu packages, locale, and on Ubuntu 24.04 the `libtinfo.so.5` link | | `python3 -c "import ensurepip, venv"` returns 0, and `locale -a` lists `en_US.utf8` |
| 1. RouteRTL | `python3 -m venv .venv` (Ubuntu 22.04: the commands of [Python 3.11 on Ubuntu 22.04](docs/getting_started/host_setup.md#python-311-on-ubuntu-2204) instead), `. .venv/bin/activate`, `pip install routertl`. In a folder outside the repository; when the repository is already there: `../.venv` | 1 min | `rr --version` prints 5.9.0 or newer |
| 2. Repository | `git clone https://github.com/routertl/deepskopion.git`, `cd deepskopion` | 1 min | |
| 3. Target | `rr target set zybo_datalogger` | 1 min | `rr target` prints `targets/zybo_datalogger.yml` |
| 4. Packages | `rr pkg install`, `pip install -r requirements.txt`, `rr eda install-xpm` (Zybo only) | 1 min | `5 libraries, 64 source file(s) resolved` |
| 5. Simulation | `rr eda install nvc --yes` when `nvc --version` is missing or older than 1.19.3, then `rr sim run test_i2c_datalogger` | 1 min, without the installation | `9 tests passed` and `0 test files FAILED` |
| 6. Tool and host | `rr eda discover`, then `python3 tools/preflight/ds_preflight.py --stage build` | 1 min | The line of the table above, and a last line that starts with `preflight PASS` |
| 7. FPGA design | `rr synth run`, `rr implementation run`, `rr bitstream run` | 23 min (DE25: 36 min, PolarFire: 67 min) | See below |
| 8. Card files | Step 4 of the Zybo guide, up to and including `rr linux build` | 64 min | See below |

Step 7 has worked when `build/zybo_datalogger/BUILD_INFO.txt` shows all of these:

- `target_yml:` is the selected target
- `git_sha:` is the commit of the clone (`git rev-parse --short=8 HEAD`)
- `timing:` starts with `MET` (the same line on the DE25)

and `build/zybo_datalogger/bitstream/deepskopion.bit` exists. A design with another timing result is not used. The constraints are not changed to reach
`MET`: the agent reports the result.

Step 8 has worked when `rr linux build` returned 0 and printed `BOOT.bin assembled:` with a path. The folder of that path has a subfolder `sdcard` with
`BOOT.bin`, `boot.scr`, `uImage`, `system.dtb` and `devicetree.dtb`.

## Known traps

| Trap | What to do |
|---|---|
| Steps 7 and 8 take longer than the time limit of many command tools | Run them in the background with the output in a file, and wait for the process to end. A time limit of the tool is not a failed build |
| `rr linux tools install` seems to hang | It downloads several hundred MB (one package alone had 463 MB on 2026-12-16). It is left running, half an hour or more. The package system is not repaired by hand: a download that really stopped is reported |
| A second build in the same clone, or beside another FPGA tool | One build at a time. The command below the table shows whether the first one still runs |
| `Refusing to launch vivado` | When the command below the table shows another FPGA tool: wait for it to end, then run the command again. When it shows none: report the message and stop |
| `should not run configure as root` in the Buildroot step | Run the step as an ordinary user. The check is not switched off |
| An installer asks `Continue?` and stops, because there is no terminal | `--yes`: `rr eda install nvc --yes`, `rr linux tools install --yes` |
| `rr install linux --prefix ~/.local` can change `~/.bashrc` | `rr install linux --prefix ~/.local --yes --no-shell-rc`, then `export PATH="$HOME/.local/bin:$PATH"` before the next command |
| The guide sets a MAC address and a static address, and no board is there | Both are left out and reported as open. The Zybo and PolarFire images then ask a DHCP server for an address; the DE25 image has no DHCP and needs the person's address |
| `conflicting non-identical copies of 'edge_counter.vhd'` | The Python environment is inside the repository. Make a new one outside it. The one inside is removed only if the agent made it; otherwise this is reported |
| `ERROR: Xvfb is not available on the system` in `rr linux build` for the Zybo Z7-20 | Vitis needs it on a host without a display: `sudo apt-get install -y xvfb` |
| `RR_TARGET` is set in the shell | It overrides `rr target set`. `unset RR_TARGET` |
| `couldn't load file librdi_commontasks.so: libtinfo.so.5` on Ubuntu 24.04 | The link in [Host setup](docs/getting_started/host_setup.md) |

```bash
ps -eo pid,etime,args | grep -E "vivado|quartus|libero" | grep -v grep
```

## Only with a yes from the person

- writing a microSD card or any other block device (`rr linux flash-sd`)
- programming a board (`rr program run`)
- accepting a licence, or requesting one in the person's name. The terms of RouteRTL and of the FPGA tools are in
  [Requirements](docs/getting_started/host_setup.md#requirements)

Before a card is written, the person names the device. A device name is not guessed.

## Report at the end

- the board, the commit and the versions of RouteRTL and of the FPGA tool
- the last step that worked, with its sign of success
- for a step that failed: the command, its exit code and the first error line
- every command that differed from the guide

A step that was not run is reported as not run.
