# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P3.521: the Zybo target declares the six U-Boot variables the guide's stable-MAC step needs.

Step 4 of the Zybo Z7-20 guide sets uboot_ethaddr, so `rr linux build` stages a complete uboot.env. On Zynq-7000 a loaded
environment skips the board code that sets modeboot, boot_targets, scriptaddr, script_offset_f, bootm_low and bootm_size
on a default-environment boot only, and routertl 5.8.1 refuses the image ("❌ sdcard: This U-Boot build sets ... only for
a default environment ... Declare their values under linux.uboot_env.runtime in the target yml"). Measured 2026-12-13:
the guide's step 4 as landed ended there with exit 2. The values below were read on the zybo-z7-20 with the pinned
U-Boot (2026.01-ga87a5c15c1c3) on a default-environment boot.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "getting_started" / "zybo_z7_20.md"
TARGET = ROOT / "targets" / "zybo_datalogger.yml"
MEASURED = {
    "modeboot": "sdboot",
    "boot_targets": "mmc0 jtag mmc0 mmc1 qspi nand nor usb0 usb1 pxe dhcp",
    "scriptaddr": "3000000",
    "script_offset_f": "fc0000",
    "bootm_low": "0",
    "bootm_size": "30000000",
}


def _runtime() -> dict:
    linux = yaml.safe_load(TARGET.read_text(encoding="utf-8")).get("linux") or {}
    return (linux.get("uboot_env") or {}).get("runtime") or {}


def test_the_guide_still_sets_the_mac_this_file_guards():
    step = re.sub(r"[\s#]+", " ", GUIDE.read_text(encoding="utf-8"))
    assert "uboot_ethaddr" in step and "bench.targets.z7_20_primary" in step, (
        "the Zybo guide no longer sets uboot_ethaddr: revisit whether the target still needs linux.uboot_env.runtime")


def test_the_target_declares_every_default_environment_variable():
    runtime = _runtime()
    missing = [name for name in MEASURED if str(runtime.get(name, "")).strip() == ""]
    assert not missing, (f"{TARGET.name} linux.uboot_env.runtime lacks {missing}: with the guide's uboot_ethaddr, "
                         f"rr linux build refuses the SD card")


def test_the_declared_values_are_the_ones_read_on_the_board():
    runtime = _runtime()
    got = {name: str(runtime.get(name, "")).strip() for name in MEASURED}
    assert got == MEASURED


def test_the_target_declares_no_board_identity():
    runtime = _runtime()
    assert not {"ethaddr", "serial#"} & set(runtime), "a MAC or serial in a tracked target is shared by every board"
