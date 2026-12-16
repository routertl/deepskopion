# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""The PolarFire guides do not promise that an address set on the console survives a power-off.

Measured on the PolarFire SoC Discovery Kit (2026-12-12, guide image from a fresh public clone): the kernel boots the
root filesystem it carries in RAM ("rootfs on / type rootfs", `df /` finds no mount point, the card's third partition is
not mounted), so /etc/deepskopion/network.conf written on the console, even after `sync`, was gone at the next boot.
The guides must therefore say the console address lasts for that boot only, and must not claim the PolarFire root is
the card's partition.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "getting_started" / "polarfire_soc_discovery.md"
FIRST_BOOT = ROOT / "docs" / "getting_started" / "first_boot.md"


def _flat(path: Path) -> str:
    return re.sub(r"[\s#]+", " ", path.read_text(encoding="utf-8"))


def _step9() -> str:
    block = re.findall(r"```bash\n(.*?)```", GUIDE.read_text(encoding="utf-8"), re.S)[0]
    return re.sub(r"[\s#]+", " ", block[block.index("# 9."):block.index("# 10.")])


def test_the_guide_does_not_promise_the_console_address_persists():
    assert "persists" not in _flat(GUIDE), "the PolarFire guide promises that a console setting persists"


def test_step_9_says_the_console_address_lasts_for_this_boot_only():
    step = _step9()
    assert "network.conf" in step, "step 9 no longer sets the address on the console"
    assert "lost at power-off" in step, f"step 9 does not say the console address is lost at power-off: {step[:300]}"


def test_first_boot_says_the_polarfire_root_is_held_in_ram():
    text = _flat(FIRST_BOOT)
    sentence = re.search(r"On the PolarFire SoC Discovery Kit the root filesystem[^.]*\.", text)
    assert sentence, "first_boot.md no longer describes the PolarFire root filesystem"
    assert "card's third partition" not in sentence.group(0), f"first_boot.md still names p3 as the root: {sentence.group(0)}"
    assert "RAM" in sentence.group(0) and "power-off" in sentence.group(0), sentence.group(0)
