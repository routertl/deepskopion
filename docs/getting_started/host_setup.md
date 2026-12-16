# Host setup

The build host needs these packages and fixes before the board guides. The versions of every tool are in the table
under [Requirements](#requirements).

The steps assume a host with `python3`, `python3-venv`, `pip`, `git`, `sudo` and the `en_US.UTF-8` locale. On
Ubuntu and Debian (a minimal or container image runs these as root, without the `sudo` prefix, and adds `sudo` to
the list):

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip git locales curl libopengl0
sudo locale-gen en_US.UTF-8
```

Only these package commands run as root. The Linux image is built by an ordinary user: the Buildroot step of the board
guides refuses to run as root.

Vivado 2024.1 stops with exit code 134 (`locale::facet::_S_create_c_locale name not valid`) on a host without the
`en_US.UTF-8` locale, as a minimal or container image is.

On Ubuntu 24.04, Vivado 2024.1 stops at start with `couldn't load file librdi_commontasks.so: libtinfo.so.5: cannot
open shared object file`: Ubuntu 24.04 ships only `libtinfo.so.6`. This link gives Vivado the name it loads:

```bash
sudo ln -s /usr/lib/x86_64-linux-gnu/libtinfo.so.6 /usr/lib/x86_64-linux-gnu/libtinfo.so.5
```

## Python 3.11 on Ubuntu 22.04

RouteRTL needs Python 3.11 or newer. On Ubuntu 24.04, `python3` is 3.12 and the quick starts run as written. On
Ubuntu 22.04, `python3` is 3.10 and the distribution has no released Python 3.11 package, so these three commands
replace each quick start's `python3 -m venv .venv` line. They install a user-local Python 3.11 through uv and need no
sudo:

```bash
python3 -m venv .uv && .uv/bin/pip install uv
.uv/bin/uv python install 3.11
.uv/bin/uv venv --seed --python 3.11 .venv
```

`--seed` puts pip into the environment, so the following `pip install` lines install into Python 3.11.

## Install RouteRTL and clone the repository

Each board's build below starts from this, in the same shell:

```bash
python3 -m venv .venv          # Ubuntu 22.04: the three commands of "Python 3.11 on Ubuntu 22.04" instead
source .venv/bin/activate
pip install routertl
git clone https://github.com/routertl/deepskopion.git deepskopion
cd deepskopion
```

The Python environment stays outside the clone, as these commands put it. With `.venv` inside the clone,
`rr sim run` stops: it finds a second copy of some VHDL files in the RouteRTL package in `.venv`.

With an unpacked archive instead of the clone, `cd` into its folder in place of the last two lines. The simulations
need the clone. A board build from the archive runs, but its bitstream carries no build stamp, so `rr hw bit-sha`
cannot confirm that build on the board.

DeepSkopion needs `routertl` 5.9.0 or later: the target locks record 5.9.0, and `rr lint` runs the generators the
target files declare as `hooks.pre_lint`. With `routertl` 5.9.0 from a fresh clone, `rr pkg install` leaves the tree
clean, `rr sim run test_i2c_datalogger` passes, and `rr lint` passes on the DE25 and Zybo Z7-20 targets.
`rr lint` needs GHDL, which `rr eda install ghdl` builds from source (7 minutes on 2026-12-15 on a PC with an Intel Core
Ultra 7 258V, 8 cores).

## Requirements

> RouteRTL is the author's own tool. RouteRTL is free for individuals; organizations need a RouteRTL licence after
> its evaluation period (see [RouteRTL's licence terms](https://pypi.org/project/routertl/)). No separate licence is
> needed to build DeepSkopion. The vendor tools (Vivado, Quartus Prime Pro, Libero SoC) carry their own licences.

| Item | Version |
|---|---|
| RouteRTL | `routertl >= 5.9.0` |
| Python | `>= 3.11, < 3.15` |
| RouteWave | `>= 2.4.0`, installed through RouteRTL (see below) |
| Vivado (Zybo Z7-20) | `2024.1`, ML Standard or ML Enterprise |
| Quartus Prime Pro (DE25) | `25.3.1` with patch 1.02, and a licence that covers Agilex 5 E-Series: Quartus offers a no-cost one ([details](../SUPPORTED_ENVIRONMENT.md#toolchain)) |
| Libero SoC (PolarFire SoC Discovery Kit) | `2025.2`, and a FlexLM licence that covers the MPFS095T, named by `LM_LICENSE_FILE` ([Vendor tools](#vendor-tools)) |
| NVC (simulation only) | `>= 1.19.3` |
| Host | x86_64 Linux, 24 GB RAM as the OS sees it (under WSL2: the `.wslconfig` limit), 60 GB free disk |

The target locks record `routertl` 5.9.0. With an older `routertl`, `rr lock --check` reports them stale and `rr lint`
does not run the `hooks.pre_lint` generators the target files declare
([Install RouteRTL and clone the repository](#install-routertl-and-clone-the-repository)). With a newer
`routertl`, `rr lock --check` ends with exit 1 and says that only the RouteRTL version changed; the builds do not need
another step.

## Vendor tools

RouteRTL finds each vendor tool on `PATH` or in its default install location under `/opt`, `/tools` or `$HOME` (the
value of `$HOME` when `rr` runs): `Xilinx/Vivado/<release>`, `altera_pro/<release>/quartus`,
`microchip/<name>/Libero_SoC`, for example `/opt/microchip/libero_soc/Libero_SoC` or
`$HOME/microchip/libero_soc/Libero_SoC`. An install elsewhere is named by the vendor's environment variable, exported
before the build, or by its binary directory on `PATH` (Libero SoC: `<install>/Libero_SoC/Designer/bin64`); the paths
below are examples:

```bash
export XILINX_VIVADO=/srv/eda/Xilinx/Vivado/2024.1                 # Vivado
export QUARTUS_ROOTDIR=/srv/eda/altera_pro/25.3/quartus            # Quartus Prime Pro
export LIBERO_DIR=/srv/eda/microchip/libero_soc/Libero_SoC         # Libero SoC
rr eda discover                                                    # lists every install RouteRTL finds
```

Expected from `rr eda discover`: a line with the tool of the board and its folder, `vivado-2024.1`, `quartus-pro-25.3` or
`libero-2025.2`. Without that line the variable names the wrong folder, or a container holds only a part of the
installation. `tools/preflight/ds_preflight.py` checks the Vivado version; for Quartus Prime Pro and Libero SoC it does not
look for the tool.

The Libero SoC licence is read from `LM_LICENSE_FILE`: a FlexLM licence file or a licence server (`port@host`) that
covers the MPFS095T, exported in the same shell as `rr` before the build. A fresh `$HOME` holds no licence pointer of
its own. One floating seat serves one Libero SoC run at a time; while the seat is in use, Libero SoC reports
"Cannot locate license file".

## RouteWave

RouteWave, the waveform viewer, is installed through RouteRTL:

```bash
pip install routertl
rr ws update-viewer    # installs RouteWave in ~/.routertl/bin/routewave/
rr routewave           # opens it
```

RouteRTL does not verify this download yet. The binaries for Linux and Windows, with `SHA256SUMS.txt` and its
signature, are on the [release page](https://github.com/djmazure/routewave/releases) for a direct download and a
manual check.

## Simulation

Every block can be simulated with NVC, in a git clone of the repository with RouteRTL installed
([Install RouteRTL and clone the repository](#install-routertl-and-clone-the-repository)). `rr eda install nvc`
asks for `sudo`; a host with NVC 1.19.3 or newer on `PATH` skips it. `rr pkg install` fetches the IP packages
`ip.lock` pins.

```bash
rr eda install nvc
rr pkg install
pip install -r requirements.txt
rr sim list
rr sim run test_i2c_datalogger
```

`rr sim list` marks some tests MISSING_MAIN: tests whose `__main__` calls a project wrapper (`run_core_seam`,
`run_stimulus_gen_loop`) instead of `run_simulation`. These tests run normally with `rr sim run`; the listing is being
fixed in RouteRTL.

These commands simulate the default DE25 target. Simulations of the Zybo Z7-20 target (`rr target set
zybo_datalogger`) also need VHDL models of the Xilinx XPM macros: `rr eda install-xpm` downloads them once from GitHub
into `~/.routertl/vendor_libs/xpm` ([Zybo Z7-20 guide](zybo_z7_20.md), step 1).

Each test writes an FST waveform, which RouteWave opens; the [README](https://github.com/routertl/deepskopion/blob/main/README.md#first-steps) names its folder.
