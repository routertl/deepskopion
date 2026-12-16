<!-- rr:fdd v1 ip=de25_linux_image -->
<!-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# de25_linux_image — Firmware Design Document

<!-- rr:fdd:generated:begin -->
<!-- rr:fdd:inputs sha256:12d57b65c9eb45d3 -->
<!-- rr:fdd:projection v3 -->
> Machine-owned block — scaffolded by `rr fdd init`, refreshed by
> `rr fdd generate`. Do not edit inside the markers;
> edit the canonical declarative files it references. FDD state is
> documentation completeness only — never behavioral proof.

**IP:** `de25_linux_image` v1.0

## Canonical References

- **Requirements** — `requirements.yml`: DE-L0-IN-001 (behavioral), DE-L0-BUILD-001 (behavioral), DE-L0-NEG-003 (negative), DE-L0-BUILD-002 (behavioral), DE-L0-IN-002 (behavioral), DE-L0-IN-003 (behavioral), DE-L0-BUILD-003 (behavioral), DE-L0-NEG-005 (negative), … (+9 more — see the Requirements table below)
- **Interfaces** — `requirements.yml` port_contract:
  - none declared
  - _contract_: declared here from the contract — not proof the HDL matches; verify with `rr sim contract-check`
- **Registers** — none declared
- **Dependencies** — no `ip.yml`: none declared
- **Decisions** — no `decisions.yml`

## Requirements

| ID | Kind | Requirement |
|---|---|---|
| DE-L0-IN-001 | behavioral | INPUT DOMAIN. The DE25 HPS executes AArch64 binaries; the ARMv7 Xilinx Python overlay is not a valid image input. Python and every native dependency in the DE25 rootfs must be AArch64 or architecture-neutral. |
| DE-L0-BUILD-001 | behavioral | rr linux build for de25_datalogger constructs an fpga-first SD boot set from the GSRD-25.3-pinned ATF, U-Boot and Linux sources: a bootable P1 FAT32 partition (u-boot.itb, kernel Image, board DTB, boot script) plus a real P2 ext4 rootfs partition (linux.sdcard.rootfs: partition) — matching the rr-ddr-stream de25_agilex5_ddr_validator BENCH_RUNBOOK.md CHILD-1 step 4 recipe. There is no type-A2 raw partition on this Agilex 5 / SDM chain: the SDM boots from FAT files, not a BootROM+A2 raw loader area, so DE-L0-NEG-003 below prohibits reintroducing that assumption. |
| DE-L0-NEG-003 | negative | The emitted sdcard.img has no type-A2 raw partition and the SD layout config never claims one; a defect report that assumes a BootROM+A2 first stage on this Agilex 5 / SDM chain is describing the wrong chip family and must not be "fixed" by adding one. |
| DE-L0-BUILD-002 | behavioral | Because targets/de25_datalogger.yml declares linux.sdcard.config_order: fpga-first, the SDM configures the fabric before the HPS boots and the U-Boot SPL rides embedded INSIDE the .sof (quartus_pfg hps_path=, `rr linux sof`). That fabric config reaches the SDM via JTAG / persistent config flash (`rr program`), not the SD card: the SPL-embedded, fabric-configuring .sof must land in out/ as a tracked build artifact, but two independent silicon-proven cards (boot17-era and the boot21 rebuild) both booted cleanly from cold reset with no .sof on the SD card's P1 FAT32 partition. A card missing the sof from out/ has no fabric configuration data for out-of-band `rr program` bring-up, which this project measured as total UART silence; DE-L0-NEG-004 below prohibits treating the SD card's FAT itself as needing that .sof. |
| DE-L0-IN-002 | behavioral | INPUT DOMAIN. The silicon-proven U-Boot 2025.07 QPDS25.3 default distro boot flow loads Image and the board DTB by their default FAT names. The DTB /chosen node produced by `rr linux dtb` is the canonical carrier for all target bootargs; boots 17, 18, and the card-restore boot20 prove this hands-off path. |
| DE-L0-IN-003 | behavioral | INPUT DOMAIN. A deployment that needs static DE25 networking declares de25_bench.cmdline_ip_key: ds_ip and exactly one kind: bench_ip resource with an IPv4 addr (and an optional prefix, default 24) in its ignored runtimes/hw.local.yml. The public target contains no address or fallback bench identity. |
| DE-L0-BUILD-003 | behavioral | A fresh DE25 image build runs `rr linux dtb` after the kernel build so the emitted board DTB's /chosen/bootargs contains the declared console, earlycon, P2 rootfs, memory/SMP/KVM, and ds_* settings consumed by the default distro boot flow. At this image-build boundary it resolves the deployment address from runtimes/hw.local.yml and invokes `rr linux dtb --bootargs` with exactly one ds_ip=<addr>/<prefix> token. The builder emits and stages no uboot.env. |
| DE-L0-NEG-005 | negative | The provenance lock must fail closed if any /uboot.env is present on the emitted card's P1 FAT. A CRC-valid persistent environment replaces the working default distro bootcmd; the former boot.scr override then loses the default load-address variables and strands the board at U-Boot (boot19). Validating a particular environment size or CRC must never be accepted as a substitute for this prohibition. |
| DE-L0-NEG-004 | negative | The SPL-embedded .sof-derived boot artifact is hash-gated in out/ exactly like every other boot-set file: `rr linux lock --check` must fail closed when that file is missing from out/, or present but not byte-identical to the tracked build output — a generic-GSRD or stale prebuilt substitution must never pass silently. It is NOT a member of the SD card's FAT partition (corrected this after measuring that routertl's real assembler never stages it there and two silicon-proven cards booted without one): `lock --check` must NOT demand the .sof's presence on the card, and reintroducing that FAT membership expectation is the defect this requirement now prohibits. |
| DE-L0-MAP-001 | behavioral | The deployed daemon starts with the DE25 lightweight-bridge CSR base 0x20000000 and discovers the 256 MiB f2sdram ring at CPU physical address 0xA0000000 from the regbank. |
| DE-L0-NEG-001 | negative | No boot-set input or emitted image contains a developer identity, fixed private-network address, cable identity, credential or private key. |
| DE-L0-NEG-007 | negative | The image build must refuse a missing, malformed, wrong-key, or non-IPv4 DE25 address declaration. It must never silently emit an address-less image for this no-DHCP deployment, and no fixed address or ds_ip=/bench_ip= token may reappear in targets/de25_datalogger.yml. |
| DE-L0-NEG-002 | negative | A missing or checksum-corrupted pinned userspace dependency must terminate the declared rootfs stage command non-zero before it replaces the last known-good DE25 overlay; stale output must never be reported as rebuilt. |
| DE-L0-BUILD-004 | behavioral | U-Boot's own control DTB (binman-embedded into u-boot.itb at build time, separate from the kernel board DTB run_socfpga_dtb patches) ships the GSRD default EMAC0/gmac0 MDIO child at reg=0. The DE25 KSZ9031 is strapped at MDIO address 1 (same fact the kernel-side /soc@0/ethernet@10810000/mdio0/ethernet-phy@0 dt_nodes override already encodes), but routertl's u-boot control-DTB patch surface (_patch_uboot_control_dtb_disable_nodes / _patch_uboot_control_dtb_console) has no analogous additive/override hook, so the kernel-side dt_nodes fix never reached U-Boot. A build for de25_datalogger must patch the U-Boot control DTB's ethernet-phy@0 node to reg=1 and rebuild u-boot.itb from that patched source before shipping it, so U-Boot's own phy_connect() probes the KSZ9031 at its real strapped address instead of address 0. |
| DE-L0-NEG-006 | negative | The emitted u-boot.itb must never ship with U-Boot's control DTB still pointing gmac0's phy at the GSRD default reg=0 — that state is exactly the measured defect (tftpboot: "Could not get PHY for ethernet@10810000: addr 0 / phy_connect() failed") and must never be silently accepted as "built successfully". |
| DE-L0-BUILD-005 | behavioral | U-Boot writes its environment bootargs into /chosen at booti (boot/fdt_support.c), replacing the dtb's string, and the card carries no uboot.env, so U-Boot's compiled-in default (CONFIG_BOOTARGS) is the kernel command line of a hands-off boot. The build passes the same composed deployment bootargs (target linux.bootargs plus the one ds_ip= token) to `rr linux uboot --bootargs` as to `rr linux dtb --bootargs`. |
| DE-L0-NEG-008 | negative | The shipped u-boot.itb never carries a default-env bootargs other than exactly the composed deployment bootargs: no entry, two entries, or a different string (the DE25 C3 card's had ds_ip but no ds_ring_word_bytes, so the daemon reported every PL zero-pad word as zs_resync) fails the build before the card is assembled. |

## Register Map

none declared

## Block Diagram

```mermaid
graph TD
  de25_linux_image["de25_linux_image"]
```

## Decision Index

none declared
<!-- rr:fdd:generated:end -->

## Overview

Facts verified against `a619c8fe` on 2026-12-04.

`de25_linux_image` is the Linux boot set of the DE25 board: an AArch64 image for the Agilex 5 hard processor system (HPS) that runs the DeepSkopion stream daemon against the fabric capture design.

This directory holds the declarative inputs of that image and the checks on them. The build itself runs through `rr linux` steps sequenced by `tools/de25_linux_image.py`, with the board target `targets/de25_datalogger.yml`.

| Item | Value | Source |
|---|---|---|
| Architecture | `aarch64` | `linux.lock.frozen:2` |
| Target | `de25_datalogger` | `linux.lock.frozen:54` |
| Boot media | SD card: P1 FAT32 boot partition, P2 ext4 rootfs partition | `requirements.yml` DE-L0-BUILD-001 |
| Fabric configuration order | `fpga-first` | `targets/de25_datalogger.yml` `linux.sdcard.config_order` |
| Requirement set version | 1.0 | `requirements.yml:2` |

The directory also contains a separate tool image, the P2 writer (`p2writer/`). It boots into a RAM root and rewrites the SD rootfs partition from an image served over TFTP.

## Theory of Operation

### Boot chain

| Stage | Content | Source |
|---|---|---|
| Fabric and first stage | The SDM configures the fabric before the HPS boots. The U-Boot SPL is embedded in the `.sof` (`de25_datalogger_hps.sof`), which reaches the SDM over JTAG or configuration flash, not from the SD card. | DE-L0-BUILD-002, DE-L0-NEG-004 |
| ATF | `bl31.bin`, from `arm-trusted-firmware` | `linux.lock.frozen:8-11`, `:50` |
| U-Boot | `u-boot.itb`, from `u-boot-socfpga`; its control DTB has the EMAC0 PHY node at `reg = 1` | DE-L0-BUILD-004 |
| Boot flow | U-Boot default distro boot loads `Image` and the board DTB by their default FAT names. No `uboot.env` is on the card. | DE-L0-IN-002, DE-L0-NEG-005 |
| Kernel command line | U-Boot's compiled-in default `bootargs` replaces `/chosen/bootargs` at `booti`. The DTB and U-Boot carry the same composed string. | DE-L0-BUILD-005, DE-L0-NEG-008 |
| Kernel | `Image`, from `linux-socfpga`, `kernel_branch` `rel_socfpga-6.18.2-lts_26.04.01_pr` | `targets/de25_datalogger.yml` `linux.kernel_branch` |
| Board DTB | `socfpga_agilex5_socdk.dtb`, built from the same kernel tree and patched by `rr linux dtb` | target `linux.dt_nodes` |
| Userspace | `init=/init` on the ext4 root `/dev/mmcblk0p2`; init scripts under `/etc/init.d` | target `linux.bootargs` |

The ATF and U-Boot sources follow GSRD version `25.3` (`linux.gsrd_version`). Source commits recorded in `linux.lock.frozen:49-53` (historical; see Provenance lock):

| Source | Commit |
|---|---|
| `arm-trusted-firmware` | `116f2f97fa533e3540be97a2d9ec828f2a2b68aa` |
| `u-boot-socfpga` | `e5f40a8ed1ec65f20c4e2491bfe8e738efce6d94` |
| `linux-socfpga` | `3234b1ed89566a5e8b6c22c68bdfd36347174267` |

### SD card layout

| Partition | Offset | Size | Content | Source |
|---|---|---|---|---|
| P1 FAT32 | 4 MiB | 256 MiB | `Image`, `boot.scr`, `socfpga_agilex5_socdk.dtb`, `u-boot.itb` | `tools/de25_linux_image.py` `SDCARD_CONTENTS`, `SDCARD_FAT_OFFSET_BYTES` |
| P2 ext4 | 260 MiB | contents plus headroom (`rootfs_mib: 0`) | root filesystem | `SDCARD_ROOTFS_OFFSET_BYTES`, target `linux.sdcard` |

The card has no type-A2 raw partition (DE-L0-NEG-003) and no `.sof` (DE-L0-NEG-004). Two checks read P2 back. The build's image gate (`rootfs_image_problems()`, `tools/de25_linux_image.py:1493-1526`) extracts P2, requires `etc/init.d/S99deepskopion-stream` and audits the rootfs. The provenance lock (`_sdcard_content_sha()`, `:2231-2318`, called from `build_lock()` at `:3048` for `lock` and `lock --check`) reads back `etc/init.d/S99deepskopion-stream` and `usr/local/share/deepskopion/sw/stream/__main__.py` (`SDCARD_ROOTFS_CONTENTS`) and compares each byte for byte with the build output. A successful build alone does not include the second check.

### Kernel command line

Target `bootargs` (`targets/de25_datalogger.yml` `linux.bootargs`):

| Token | Purpose |
|---|---|
| `console=ttyS1,115200` | console on HPS UART1, the UART routed to USB |
| `earlycon=uart8250,mmio32,0x10c02100,115200n8` | early console on the same UART |
| `root=/dev/mmcblk0p2 rootwait rw` | ext4 root on SD partition 2 |
| `nosmp` | SMP disabled |
| `kvm-arm.mode=nvhe` | KVM in nVHE mode |
| `mem=512M` | Linux uses the lower 512 MiB of DDR |
| `uio_pdrv_genirq.of_id=generic-uio` | binds `generic-uio` DT nodes to the UIO driver |
| `ds_source=ddr` | daemon reads the DDR ring |
| `ds_ring_word_bytes=32` | ring word size for the daemon |
| `ds_mmio_base=0x20000000` | daemon CSR base address |
| `ds_clk_hz=100000000` | fabric sample clock, 100 MHz |
| `init=/init` | starts the overlay `/init`, not `/sbin/init` |

The image build adds one `ds_ip=<addr>/<prefix>` token (DE-L0-BUILD-003). The address comes from the deployment file `runtimes/hw.local.yml`, which is not tracked; the prefix defaults to 24 (DE-L0-IN-003). The public target carries no address, and the build refuses a missing, malformed, wrong-key or non-IPv4 declaration (DE-L0-NEG-007).

### Kernel configuration

`kernel_de25.config-fragment` is applied on top of the base defconfig (target `linux.kernel_config_fragments`). All entries are built in, because the image loads no modules (`kernel_de25.config-fragment:9-12`).

| Option | Value | Function |
|---|---|---|
| `CONFIG_DEVMEM` | y | `/dev/mem` access |
| `CONFIG_UIO` | y | userspace I/O |
| `CONFIG_UIO_PDRV_GENIRQ` | y | generic UIO platform driver |
| `CONFIG_CAN` | y | CAN core |
| `CONFIG_CAN_DEV` | y | CAN device interface |
| `CONFIG_CAN_CTUCANFD` | y | CTU CAN-FD driver |
| `CONFIG_CAN_CTUCANFD_PLATFORM` | y | CTU CAN-FD platform binding |
| `CONFIG_CAN_RAW` | y | raw CAN sockets |
| `CONFIG_CAN_BCM` | y | CAN broadcast manager sockets |
| `CONFIG_STMMAC_ETH` | y | Ethernet MAC driver |
| `CONFIG_DWMAC_SOCFPGA` | y | SoC FPGA glue for the MAC |
| `CONFIG_IKCONFIG` | not set | `.config` is not embedded in the kernel |

### Device tree changes

Applied to the SoCDK board DTB from target `linux.dtb_disable_nodes` and `linux.dt_nodes`:

| Node | Change | Function |
|---|---|---|
| `spi@108d2000`, `ethernet@10830000` | disabled | peripherals the DE25 pinmux leaves unconnected |
| `/soc@0/nand-controller@10b80000` | `status = disabled` | NAND not used |
| `/reserved-memory/deepskopion-ring@a0000000` | created, `reg` 0xA0000000 size 0x10000000, `no-map` | reserves the 256 MiB capture ring |
| `/clocks/deepskopion-clk` | created, `fixed-clock`, 100000000 Hz | fabric sample clock |
| `/soc@0/ring-watermark@20000000` | created, `generic-uio`, `reg` 0x20000000 size 0x1000, interrupt `[0, 17, 4]` | CSR window and ring watermark interrupt for userspace |
| `/soc@0/ethernet@10810000` | `status = okay`, `phy-mode = rgmii` | EMAC0 |
| `/soc@0/ethernet@10810000/mdio0/ethernet-phy@0` | `reg = 1` | KSZ9031 PHY at MDIO address 1 |
| `/soc@0/regulator-1p8v` | min = max = 3 300 000 µV, `states = [3300000, 1, 1800000, 0]`, boot-on, always-on | holds the SD I/O rail at 3.3 V |
| `/soc@0/mmc0@10808000` | `no-1-8-v` | no 1.8 V UHS signalling on SD |

This target declares no CTU CAN-FD nodes. The build refuses an enabled `linux.dt_nodes` entry of the active target whose register window or unit address overlaps the lightweight HPS-to-FPGA aperture and is not declared in `system_memory_map.yml` and decoded by the fabric address decoder (`check_lwh2f_dt_nodes_are_decoded`, `tools/de25_linux_image.py:2650-2664`; nodes outside the aperture and nodes inherited from the base DTB are not checked), and refuses an enabled `ctu,ctucanfd` node unless the fabric decoder has its completion watchdog (`check_ctucanfd_probe_is_bounded`).

### Userspace memory map

`system_memory_map.yml` (target `agilex5-hps`, version `1.0.0`):

| Device | Base | Span | Binding | Note |
|---|---|---|---|---|
| `system_regs` | 0x20000000 | 0x1000 | `generic-uio` | lightweight HPS-to-FPGA aperture; regbank `project_regbank.yml` |
| `ddr_ring` | 0xA0000000 | 0x10000000 | `generic-uio` | fabric-to-SDRAM capture ring, 256 MiB |
| `canfd0` | 0x20010000 | 0x10000 | kernel driver (`uio: false`) | requires bridge `lwh2f` |
| `canfd1` | 0x20020000 | 0x10000 | kernel driver (`uio: false`) | requires bridge `lwh2f` |

The fabric decoder selects on address bits [17:16]: selectors 0, 1 and 2 are 0x20000000, 0x20010000 and 0x20020000; selector 3 (0x20030000) returns a decode error (`system_memory_map.yml:26-28`). The daemon starts with CSR base 0x20000000 and reads the ring location 0xA0000000 from the regbank (DE-L0-MAP-001).

### Root filesystem

The rootfs is staged by the target `linux.rootfs.stage_command`: `./sw/linux/stage_daemon.sh && python3 tools/de25_linux_image.py stage`. The `stage` step builds the overlay in a temporary directory and replaces the previous overlay only after every pinned input has passed its sha256 check (DE-L0-NEG-002; `tools/de25_linux_image.py:1996-2011`, `:2058-2063`).

| Content | Image path | Origin |
|---|---|---|
| Shared overlay | `/init`, `/etc/init.d/S01hostname`, `S40network`, `S99deepskopion-stream`, `/etc/hostname`, `/etc/profile`, `/usr/local/bin/deepskopion-self-test`, the `smbus2` package | tracked files of `sw/linux/rootfs_overlay`, minus `S49dropbear` and `deepskopion-authorize-key` (`DE25_OVERLAY_EXCLUDE`) |
| Stream daemon | `/usr/local/share/deepskopion/sw/stream` | `sw/stream`, without `tests` and `testbench` |
| Stream contract | `/usr/local/share/deepskopion/contracts/wave_stream_v1` | `contracts/wave_stream_v1` |
| Python | CPython 3.13.1 (`python-build-standalone` 20241219), AArch64 | pinned archive, sha256 in `linux.lock.frozen:34` |
| glibc runtime | `/lib/ld-linux-aarch64.so.1` and runtime libraries | Arm GNU toolchain 13.3.rel1 archive |
| msgpack | 1.1.1 | pinned archive, sha256 in `linux.lock.frozen:35` |
| Native edge library | `/usr/local/lib/deepskopion/libds_edge_drain.so` | `sw/stream/native/edge_drain.c`, built with `-O2 -std=c11 -mcpu=cortex-a55` |
| iproute2 6.18.0 | `/usr/sbin/ip` | pinned archive |
| can-utils 2025.01 | `/usr/bin/cansend`, `candump`, `cangen` | pinned archive |
| Input stamp | `/etc/deepskopion-inputs` | versions and sha256 of the native and pinned inputs |

`S40network` reads `ds_ip=` from the kernel command line; `S99deepskopion-stream` starts the stream daemon (target `linux.bootargs` comment).

The image gate scans every init script (`etc/init.d/S*`, `tools/de25_linux_image.py:1421`) for the programs it runs. `rootfs_warn_accept.json` lists the warnings of that scan accepted after review, one entry per exact script line. Any warning not listed fails `check-rootfs` and the build (`tools/de25_linux_image.py:1477-1491`, `:3017-3019`, `:3156-3160`). The current list has one entry: `S99deepskopion-stream` line 141, `. "${EXPECT_FILE}"`, which sources the optional file `/etc/deepskopion-expect` (not in the image) that sets `DS_EXPECTED_GIT_HASH` and `DS_EXPECTED_DAEMON_VERSION`.

### Build sequence

`tools/de25_linux_image.py build` (`:2916-3011`) runs with fixed reproducibility settings: `SOURCE_DATE_EPOCH` 1758780332, `KBUILD_BUILD_TIMESTAMP` `2025-09-25 06:05:32 +0000`, user `routertl`, host `reproducible`, version 1.

| Step | Action |
|---|---|
| 1 | Refuse enabled DT nodes on undecoded fabric windows |
| 2 | Compose the bootargs: target `bootargs` plus `ds_ip=` |
| 3 | `rr linux rootfs --mode partition --size-mb 512 --refresh` |
| 4 | `rr linux uboot --refresh --bootargs <composed>` |
| 5 | Rebuild `u-boot.itb` with the control DTB PHY at `reg = 1`, then check its default `bootargs` equals the composed string |
| 6 | Stage the bitstream under the target name; `rr linux sof --refresh` writes `de25_datalogger_hps.sof` |
| 7 | Normalise provenance in the staged rootfs |
| 8 | `rr linux kernel --refresh` |
| 9 | `rr linux dtb --bootargs <composed>`; check the DTB carries every declared `dt_nodes` entry (`:2736-2810`, called at `:2991`); check CTU CAN-FD nodes are bounded |
| 10 | `rr linux bootscr --refresh` |
| 11 | Delete `uboot.env` and `env.txt` from the output; normalise artifact mtimes |
| 12 | `rr linux sdcard --no-deps --refresh` |
| 13 | Check the P2 rootfs of the assembled `sdcard.img` |

### Provenance lock

`linux.lock.frozen` is the frozen JSON manifest that `tools/de25_linux_image.py lock --check` compares byte for byte against the live build. Any difference fails as provenance drift (`:3071-3085`).

The frozen file does not match a build of this tree. It records `linux-socfpga` at `3234b1ed`, which `targets/de25_datalogger.yml:514-520` names as the GSRD 25.3 kernel, while the target selects `kernel_branch` `rel_socfpga-6.18.2-lts_26.04.01_pr` (`be94a41df`). It also lacks the toolchain-archive input and the `<stem>_hps.sof` artifact that `build_lock()` writes (`tools/de25_linux_image.py:3032`, `:2212-2216`). Because `lock()` compares the whole JSON text (`:3078`), `lock --check` against it fails as provenance drift. Its commits and artifact sizes below are historical.

| Section | Content |
|---|---|
| `inputs` | sha256 of the target file, the memory map, the config fragment, the builder script, the CPython and msgpack archives |
| `sources` | git commits of the three source trees |
| `artifacts` | sha256 and size of each boot-set file; `sdcard.img` by content sha256 |
| `kernel_build_identity`, `source_date_epoch`, `mtools_date_string` | reproducibility settings |

Artifact sizes recorded in the frozen lock, historical (`linux.lock.frozen:3-32`):

| Artifact | Size (bytes) |
|---|---|
| `Image` | 46 768 640 |
| `bl31.bin` | 61 504 |
| `boot.scr` | 380 |
| `sdcard.img` | 455 081 984 |
| `socfpga_agilex5_socdk.dtb` | 24 776 |
| `u-boot-spl-dtb.hex` | 526 275 |
| `u-boot.itb` | 937 776 |

### P2 writer tool image

The P2 writer is a separate image with an initramfs root (`root=/dev/ram0`). It is not a product image: no daemon, no Python, no login service (`p2writer/overlay/init:4-8`).

`/init` mounts `proc`, `sysfs`, `devtmpfs` and a `tmpfs` on `/tmp`, configures `eth0` from `ds_ip=` and waits up to 30 s for carrier, runs `p2write.sh` once, then idles until power-off. The SD card is never mounted: the only `mount` calls are the four above (`p2writer/overlay/init:9-12`), and `p2write.sh` has none.

`p2write.sh` parameters, all from the kernel command line:

| Parameter | Meaning |
|---|---|
| `p2w_host` | TFTP server and rollback listener address |
| `p2w_img` | TFTP path of the image |
| `p2w_sha` | sha256 of the image, 64 hex digits |
| `p2w_bytes` | image size in bytes |
| `p2w_port` | TCP port of the rollback listener, or `none` |

Sequence on `/dev/mmcblk0p2`. Each step prints one console line with prefix `P2W `; the first refusal prints `P2W REFUSE <reason>` and exits 1:

| Step | Check or action |
|---|---|
| Parameters | all five present; `p2w_sha` is 64 hex digits; `p2w_bytes` is decimal |
| R1 | P2 is not mounted, is a block device, and the image fits |
| Rollback | stream the current P2 to `p2w_host:p2w_port` and print its sha256 (skipped for `none`) |
| R2 | stream the served image once and compare sha256 and size with the parameters; nothing is written before this passes |
| Write | TFTP the image onto P2, `sync` |
| R3 | read back the first `p2w_bytes` of P2 and compare the sha256 |

`p2writer/check_applets.py <rootfs dir>` refuses a built writer rootfs that lacks any of the 20 external commands used by `/init` and `p2write.sh` (`p2writer/check_applets.py:18-31`, `:38-41`).

## Architecture

| File | Role |
|---|---|
| `requirements.yml` | image contract: input domain, build behaviour, prohibitions |
| `kernel_de25.config-fragment` | built-in kernel options added to the base defconfig |
| `system_memory_map.yml` | userspace MMIO map; cross-checked against DT nodes and the fabric decoder |
| `linux.lock.frozen` | frozen provenance manifest of inputs, sources and boot-set artifacts |
| `rootfs_warn_accept.json` | reviewed init-script scan warnings |
| `p2writer/overlay/init` | `/init` of the P2 writer image |
| `p2writer/overlay/usr/sbin/p2write.sh` | P2 write procedure |
| `p2writer/check_applets.py` | command-presence check for the writer rootfs |
| `test_de25_linux_image.py` | image contract tests at the CLI and configuration level (38 tests) |
| `test_de25_toolchain_stage.py` | pinned, atomic staging of the AArch64 cross toolchain and detection of the compiler `rr linux` invokes (18 tests) |
| U-Boot default-bootargs test file (3 tests) | composed bootargs reach U-Boot's default environment |
| P2 writer host test file in `p2writer/` | refusals and write effect of `p2write.sh` against host stubs |
| A bench-only test file (not in the public tree) | one test for a CAN-enabled DE25 variant target |

External files the image depends on:

| File | Role |
|---|---|
| `targets/de25_datalogger.yml` | board target: `linux.*` boot chain, bootargs, SD layout, rootfs stage command, DT changes |
| `tools/de25_linux_image.py` | `stage`, `build`, `lock`, `check-rootfs` and DT cross-check commands |
| `tools/de25_toolchain_stage.py` | pinned Arm GNU AArch64 toolchain |
| `runtimes/hw.local.yml` | deployment-only address declaration, not tracked |

Data flow: the target and this directory declare the image; `tools/de25_linux_image.py build` drives the `rr linux` steps and the checks; `lock --check` binds the outputs to `linux.lock.frozen`.

## Items to confirm

- The card carries `boot.scr`, and DE-L0-IN-002 states that the distro boot flow loads `Image` and the DTB by their default names. Whether the distro flow runs `boot.scr` or bypasses it is not stated.
- The kernel fragment comment refers to an initramfs loading modules, while the image boots from the ext4 partition with no initrd. The fragment content is unaffected.
- The init scripts themselves (`S01hostname`, `S40network`, `S99deepskopion-stream`) are outside this directory; their behaviour is not described here beyond the bootargs they consume.
