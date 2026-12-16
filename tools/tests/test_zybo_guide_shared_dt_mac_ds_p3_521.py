# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P3.521: the Zybo docs say why the board needs its own MAC: without uboot.env every board shares the device tree's.

Measured 2026-12-13 on the zybo-z7-20 with an image built by the Zybo guide at deepskopion 204732ad: two cold boots
without uboot.env both came up with Linux eth0 00:0a:23:00:00:00, the generated device tree's local-mac-address
(SDTGen pcw.dtsi), and U-Boot printed no random-MAC line. The docs had said U-Boot draws a new random MAC at every
boot, which holds only for an older U-Boot whose device tree has no local-mac-address (the 2026-08-10 build).
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "getting_started" / "zybo_z7_20.md"
DT_MAC = "00:0a:23:00:00:00"


def _flat(path: Path) -> str:
    return re.sub(r"[\s#]+", " ", path.read_text(encoding="utf-8"))


def _step4() -> str:
    text = _flat(GUIDE)
    return text[text.index(" 4. Build the Linux image"):text.index(" 5. Boot the board")]


def test_step_4_names_the_shared_device_tree_mac_and_the_collision():
    step = _step4()
    assert DT_MAC in step and "every board built" in step and "collide" in step, (
        "step 4 does not say that without uboot.env every board takes the device tree's MAC and boards collide")


def test_step_4_no_longer_claims_a_random_mac():
    assert "random" not in _step4(), "step 4 still says the MAC is random; measured: the device tree's fixed MAC"


def test_the_not_staged_bullet_names_the_device_tree_mac():
    bullet = re.search(r"- [^-]{0,200}?\"uboot\.env not staged: no uboot_ethaddr declared.*?\(\[First boot\]", _flat(GUIDE))
    assert bullet and DT_MAC in bullet.group(0) and "random" not in bullet.group(0), (
        bullet.group(0)[:300] if bullet else "the 'uboot.env not staged' bullet is gone")
