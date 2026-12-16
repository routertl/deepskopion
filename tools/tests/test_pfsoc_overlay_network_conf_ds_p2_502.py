# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""The PolarFire guide puts a persistent board address into the image before the build, and git ignores it.

An address set on the PolarFire console lasts only until power-off (the root filesystem is held in RAM, measured
2026-12-12). The persistent route is a network.conf placed under the root filesystem overlay before the image build:
S40network reads it at every boot. That file holds a deployment address, so git must ignore it, as it does the
overlay's authorized_keys.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "getting_started" / "polarfire_soc_discovery.md"
OVERLAY_CONF = "sw/linux/rootfs_overlay/etc/deepskopion/network.conf"


def _block() -> list[str]:
    return re.findall(r"```bash\n(.*?)```", GUIDE.read_text(encoding="utf-8"), re.S)[0].splitlines()


def test_git_ignores_a_guide_written_overlay_network_conf():
    proc = subprocess.run(["git", "check-ignore", "-q", "--no-index", OVERLAY_CONF], cwd=ROOT,
                          capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"{OVERLAY_CONF} is not ignored by git, so a user could commit their address"


def test_control_an_ordinary_overlay_file_is_not_ignored():
    """Control: the ignore rule covers the address file only, not the overlay's tracked scripts."""
    proc = subprocess.run(["git", "check-ignore", "-q", "--no-index", "sw/linux/rootfs_overlay/etc/init.d/S40network"],
                          cwd=ROOT, capture_output=True, text=True, check=False)
    assert proc.returncode == 1, "the ignore rule also hides the tracked S40network"


def test_the_guide_writes_the_overlay_address_before_the_image_build():
    lines = _block()
    overlay, conf = OVERLAY_CONF.split("/etc/", 1)
    writes = [i for i, line in enumerate(lines)
              if f"cd {overlay}" in line and f"> etc/{conf}" in line and "address=" in line]
    build = next(i for i, line in enumerate(lines) if "rr linux build" in line)
    assert writes, f"the PolarFire guide has no step that writes {OVERLAY_CONF}"
    assert writes[0] < build, "the guide writes the overlay address after the image build, so the image lacks it"


def test_step_9_tells_a_baked_address_needs_no_console_step():
    block = "\n".join(_block())
    step9 = re.sub(r"[\s#]+", " ", block[block.index("# 9."):block.index("# 10.")])
    assert "user-supplied static address" in step9, (
        "step 9 does not say what the console shows when the address was written into the image")
