# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P3.521: the Zybo Z7-20 guide gives a new user's board one MAC address across boots.

This board's U-Boot keeps its environment in uboot.env on the card (CONFIG_ENV_IS_IN_FAT) and otherwise draws a random
MAC at every boot (CONFIG_NET_RANDOM_ETHADDR). routertl stages uboot.env with a fixed MAC only when the board's bench
target in a HOST-layer descriptor declares uboot_ethaddr (routertl 5.8.1, linux_steps/sdcard.py _bench_ethaddr); a
tracked project descriptor is refused. DeepSkopion's runtimes/hw.yml extends runtimes/hw.local.yml (ignored by git),
which routertl loads as the host layer, and runtimes/hw.example.yml declares the Zybo bench target z7_20_primary.
So the guide's image step creates hw.local.yml from the example and sets uboot_ethaddr under that target before
`rr linux build`. Measured 2026-12-13 with PyPI routertl 5.8.1, a fresh clone and an empty HOME: that file resolves the
MAC on bench target 'z7_20_primary'.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "getting_started" / "zybo_z7_20.md"
EXAMPLE = ROOT / "runtimes" / "hw.example.yml"
COPY = "[ -e runtimes/hw.local.yml ] || cp runtimes/hw.example.yml runtimes/hw.local.yml"


def _block() -> list[str]:
    blocks = re.findall(r"```bash\n(.*?)```", GUIDE.read_text(encoding="utf-8"), re.S)
    steps = [b for b in blocks if "# 4." in b and "rr linux build" in b]
    assert len(steps) == 1, f"expected one bash block holding step 4 and rr linux build, found {len(steps)}"
    return steps[0].splitlines()


def test_the_image_step_creates_the_descriptor_before_the_linux_build():
    lines = _block()
    copy = [i for i, line in enumerate(lines) if line.strip() == COPY]
    build = [i for i, line in enumerate(lines) if line.strip() == "rr linux build"]
    assert copy, f"the Zybo guide's commands never create runtimes/hw.local.yml from the example ({COPY!r})"
    assert build and copy[0] < build[0], "the guide creates hw.local.yml after rr linux build, so the MAC is not staged"


def test_the_image_step_names_the_mac_key_and_its_bench_target():
    step = "\n".join(_block())
    step4 = re.sub(r"[\s#]+", " ", step[step.index("# 4."):step.index("# 5.")])
    assert "uboot_ethaddr" in step4 and "bench.targets.z7_20_primary" in step4, (
        "step 4 does not say to set uboot_ethaddr under bench.targets.z7_20_primary")
    assert "locally administered" in step4, "step 4 does not say which kind of MAC to choose"


def test_the_example_carries_the_key_commented_under_the_zybo_target():
    text = EXAMPLE.read_text(encoding="utf-8")
    target = yaml.safe_load(text)["bench"]["targets"]["z7_20_primary"]
    assert target["board"] == "zybo-z7-20"
    assert "uboot_ethaddr" not in target, "the example sets a MAC: everyone who copies it would share one"
    assert re.search(r"^\s+#\s*uboot_ethaddr:", text[text.index("    z7_20_primary:"):text.index("    de25_bench:")], re.M), (
        "runtimes/hw.example.yml does not show uboot_ethaddr (commented) under z7_20_primary")


def test_git_ignores_the_descriptor_the_guide_writes():
    proc = subprocess.run(["git", "check-ignore", "-q", "--no-index", "runtimes/hw.local.yml"], cwd=ROOT,
                          capture_output=True, text=True, check=False)
    assert proc.returncode == 0, "runtimes/hw.local.yml is not ignored: a user's MAC could be committed"


def test_the_not_staged_bullet_names_its_condition():
    text = re.sub(r"\s+", " ", GUIDE.read_text(encoding="utf-8"))
    bullet = re.search(r"- [^-]{0,200}?\"uboot\.env not staged: no uboot_ethaddr declared.*?\(\[First boot\]", text)
    assert bullet, "the guide's 'uboot.env not staged' bullet is gone or reworded past recognition"
    assert "uboot_ethaddr" in bullet.group(0) and "step 4" in bullet.group(0), (
        f"the bullet does not say the message appears only without uboot_ethaddr (step 4): {bullet.group(0)[:300]}")
