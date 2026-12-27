"""Every ESC board the engines can build, named the way the ESC reports itself."""

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import tomllib

ROOT = Path(__file__).resolve().parents[1]
AM32 = ROOT / "am32"
BLUEJAY = ROOT / "bluejay"

# The board name does not include Bluejay's PWM frequency, so the ROV could not
# choose between several. 48 kHz is the only one we ship.
BLUEJAY_PWM_KHZ = 48
_BLUEJAY_MCUS = {"H": "EFM8BB21", "X": "EFM8BB51"}


@dataclass(frozen=True, order=True)
class Board:
    """One flashable image: its engine and the name stored in the ESC's flash."""

    engine: str
    name: str
    mcu: str


def am32_boards() -> list[Board]:
    """Return AM32's hardware targets, without CAN and simulator builds.

    CAN builds use another flash layout and are not flashed over the signal wire.
    """
    output = subprocess.run(
        ["make", "-s", "-C", str(AM32), "targets"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    boards = []
    for target in output.splitlines()[-1].split():
        if target.endswith("_CAN") or "_SITL" in target:
            continue
        mcu = re.findall(r"_([A-Z]\d{3})(?=_|$)", target)
        if not mcu:
            msg = f"Cannot tell the chip of AM32 target {target}"
            raise ValueError(msg)
        boards.append(Board("am32", target, mcu[-1]))
    return sorted(boards)


def _make_list(makefile: str, variable: str) -> list[str]:
    match = re.search(
        rf"^{variable}[ \t]*=((?:.*\\\n)*.*)$", makefile, re.MULTILINE
    )
    if match is None:
        msg = f"bluejay/Makefile no longer defines {variable}"
        raise ValueError(msg)
    return match[1].replace("\\", " ").split()


def bluejay_boards() -> list[Board]:
    """Return every Bluejay layout and dead time, as named by its layout tag."""
    makefile = (BLUEJAY / "Makefile").read_text(encoding="utf-8")
    dead_times = [int(value) for value in _make_list(makefile, "DEADTIMES")]
    return sorted(
        Board("bluejay", f"{layout}_{mcu}_{dead_time:02d}", _BLUEJAY_MCUS[mcu])
        for mcu, variable in (("H", "LAYOUTS"), ("X", "LAYOUTS_X"))
        for layout in _make_list(makefile, variable)
        for dead_time in dead_times
    )


def all_boards() -> list[Board]:
    """Return every board of both engines."""
    return am32_boards() + bluejay_boards()


def tested_boards() -> dict[tuple[str, str], str]:
    """Return the display names from boards/, keyed by engine and board name."""
    tested = {}
    for path in sorted((ROOT / "boards").glob("*.toml")):
        entry = tomllib.loads(path.read_text(encoding="utf-8"))
        tested[entry["engine"], entry["board"]] = entry["name"]
    return tested
