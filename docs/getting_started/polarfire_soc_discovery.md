# Build and run on the PolarFire SoC Discovery Kit

RouteRTL installed in a Python 3.11 virtual environment, that environment active, and the clone as the current
directory, as in [Install RouteRTL and clone the repository](host_setup.md#install-routertl-and-clone-the-repository).

Preconditions:

| Item | Required value |
|---|---|
| Libero SoC | 2025.2, with a licence that covers the MPFS095T |
| Kit eNVM | the Hart Software Services (HSS) of Microchip's `polarfire-soc-discovery-kit-reference-design`, programmed once with that release's FlashPro Express job. The DeepSkopion build does not write the eNVM. |
| microSD card | at least 1 GB, in a card reader on the build host |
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

# 3. Build the FPGA design (Libero SoC); the result is a FlashPro Express job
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
#    rr linux tools install installs the host tools of steps 6 and 7 (it uses sudo apt-get).
#    CARD is the whole card (`lsblk` lists it as TYPE disk), with none of its partitions mounted. The last command
#    shows the card, asks for its serial (or its kernel name when it reports none) before it erases anything,
#    refuses a mounted or non-removable disk, and reads the card back.
CARD=/dev/sdX
rr linux tools install &&
  sw/linux/pfsoc/build_python_overlay.sh &&
  rr linux build &&
  rr linux flash-sd --image --device "$CARD"

# 9. Put the card in the kit (J17), power it on, then attach RouteWave.
#    BOARD_IP is the address the kit takes at first boot (see First boot).
#    RW is RouteWave as `rr ws update-viewer` installs it (README, RouteWave).
BOARD_IP=board-ip
RW=~/.routertl/bin/routewave/routewave
"$RW" -c "stream attach $BOARD_IP:7475"
```

The fabric stays programmed across power cycles; step 4 is repeated only for a new FPGA build. The card holds the
kernel, the root file system and the capture daemon. The first boot follows [First boot](first_boot.md).
