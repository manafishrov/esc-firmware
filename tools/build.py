#!/usr/bin/env python3
"""Build ESC images into build/images/<engine>/<board>.bin.

Each image is checked before it is written: it must carry its own board name and
stay clear of the bootloader. A JSON file beside it records where it belongs in
flash.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.asm51.assembler import assemble
from tools.boards import (
    AM32,
    BLUEJAY,
    BLUEJAY_PWM_KHZ,
    ROOT,
    Board,
    am32_boards,
    bluejay_boards,
)

BUILD = ROOT / "build"
IMAGES = BUILD / "images"

ASEM51_URL = "https://plit.de/asem-51/asem51-1.3-ELF.tar.gz"
ASEM51_SHA256 = "5309ac4166d7c684efaa0a1c553daaccbefb51d297af5d1bff6154b3c50b91df"

_AM32_NAME_SIZE = 32
_AM32_VERSION_MAGIC = b"MANAESC1:"

# Settings page and bootloader start, from bluejay/src/Modules/Codespace.asm.
_BLUEJAY_FLASH = {"EFM8BB21": (0x1A00, 0x1C00), "EFM8BB51": (0x3000, 0xF000)}
_BLUEJAY_SETTINGS_SIZE = 0x200
_BLUEJAY_LAYOUT_TAG = 0x40


def read_hex(text: str) -> dict[int, int]:
    """Return the bytes of an Intel HEX file by absolute address."""
    memory: dict[int, int] = {}
    base = 0
    ended = False
    for line in text.split():
        record = bytes.fromhex(line.removeprefix(":"))
        if ended or not line.startswith(":") or len(record) != record[0] + 5:
            msg = "Malformed Intel HEX record"
            raise ValueError(msg)
        if sum(record) & 0xFF:
            msg = "Intel HEX checksum mismatch"
            raise ValueError(msg)
        address, kind, data = int.from_bytes(record[1:3], "big"), record[3], record[4:-1]
        if kind == 0:
            for offset, value in enumerate(data):
                if memory.setdefault(base + address + offset, value) != value:
                    msg = "Intel HEX records overlap"
                    raise ValueError(msg)
        elif kind == 1:
            ended = True
        elif kind in (2, 4):
            base = int.from_bytes(data, "big") << (4 if kind == 2 else 16)
    if not ended:
        msg = "Intel HEX has no end record"
        raise ValueError(msg)
    return memory


def check_am32_image(image: bytes, board: Board, version: str) -> None:
    """Refuse an AM32 image that names another board or another version."""
    name = image[-_AM32_NAME_SIZE:].split(b"\0")[0].decode("ascii", "replace")
    if name != board.name:
        msg = f"{board.name}: image is for {name!r}"
        raise ValueError(msg)
    if image.count(_AM32_VERSION_MAGIC + version.encode("ascii") + b"\0") != 1:
        msg = f"{board.name}: image does not report version {version}"
        raise ValueError(msg)


def bluejay_image(memory: dict[int, int], board: Board) -> bytes:
    """Return the application and settings page, leaving out the bootloader."""
    settings, bootloader = _BLUEJAY_FLASH[board.mcu]
    end = settings + _BLUEJAY_SETTINGS_SIZE
    if any(end <= address < bootloader for address in memory):
        msg = f"{board.name}: image has data between its settings and bootloader"
        raise ValueError(msg)
    image = bytes(memory.get(address, 0xFF) for address in range(end))
    tag = image[settings + _BLUEJAY_LAYOUT_TAG :][:16].decode("ascii", "replace")
    if tag.strip() != f"#{board.name}#":
        msg = f"{board.name}: image is for {tag.strip()!r}"
        raise ValueError(msg)
    return image


def _write(board: Board, image: bytes, address: int) -> None:
    folder = IMAGES / board.engine
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{board.name}.bin").write_bytes(image)
    details = {
        "address": f"0x{address:08X}",
        "size": len(image),
        "sha256": hashlib.sha256(image).hexdigest(),
    }
    (folder / f"{board.name}.json").write_text(json.dumps(details) + "\n")


def build_am32(boards: list[Board], version: str, jobs: int) -> None:
    """Build AM32 images with the toolchain from `make -C am32 arm_sdk_install`."""
    # Make does not see a changed version, so never reuse earlier output.
    shutil.rmtree(AM32 / "obj", ignore_errors=True)
    subprocess.run(
        [
            "make",
            "-C",
            str(AM32),
            f"-j{jobs}",
            f"MANAFISH_RELEASE_VERSION={version}",
            *(board.name for board in boards),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    for board in boards:
        (binary,) = (AM32 / "obj").glob(f"AM32_{board.name}_[0-9]*.bin")
        image = binary.read_bytes()
        memory = read_hex(binary.with_suffix(".hex").read_text(encoding="ascii"))
        check_am32_image(image, board, version)
        if max(memory) + 1 - min(memory) != len(image):
            msg = f"{board.name}: HEX and BIN files differ in size"
            raise ValueError(msg)
        _write(board, image, min(memory))


def asem51() -> Path:
    """Return the pinned ASEM-51 assembler, downloading it once."""
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "i686"):
        msg = "Bluejay builds need x86 Linux, because ASEM-51 only runs there"
        raise SystemExit(msg)
    folder = BUILD / "asem51"
    executable = folder / "asem51" / "asem"
    if not executable.is_file():
        with urllib.request.urlopen(ASEM51_URL, timeout=60) as response:
            archive = response.read()
        if hashlib.sha256(archive).hexdigest() != ASEM51_SHA256:
            msg = "ASEM-51 download does not match its pinned checksum"
            raise SystemExit(msg)
        with tarfile.open(fileobj=io.BytesIO(archive)) as package:
            package.extractall(folder, filter="data")
        executable.chmod(0o755)
    return executable


def build_bluejay(boards: list[Board], jobs: int) -> None:
    """Build Bluejay images with ASEM-51."""
    executable = asem51()

    def build(board: Board) -> None:
        layout, mcu, dead_time = board.name.split("_")
        defines = {
            "ESCNO": 27 if layout == "OA" else ord(layout) - ord("A") + 1,
            "MCU_TYPE": {"H": 1, "X": 2}[mcu],
            "DEADTIME": int(dead_time),
            "PWM_FREQ": {24: 0, 48: 1, 96: 2}[BLUEJAY_PWM_KHZ],
        }
        with tempfile.TemporaryDirectory(prefix="bluejay-") as work:
            result = assemble(
                BLUEJAY / "src",
                "Bluejay.asm",
                defines,
                executable,
                work,
                include=[BLUEJAY / "src" / "Settings"],
            )
            memory = read_hex(result.read_text(encoding="ascii"))
        _write(board, bluejay_image(memory, board), 0)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(build, boards))


def main() -> None:
    """Build one engine, or a part of it."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=("am32", "bluejay"))
    parser.add_argument("--only", default="", help="regular expression for board names")
    parser.add_argument("--shard", default="1/1", help="build part N of M, as N/M")
    parser.add_argument("--version", help="defaults to VERSION with -dev added")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args()

    version = args.version or (ROOT / "VERSION").read_text().strip() + "-dev"
    part, parts = (int(value) for value in args.shard.split("/"))
    boards = am32_boards() if args.engine == "am32" else bluejay_boards()
    boards = [board for board in boards if re.search(args.only, board.name)]
    boards = boards[part - 1 :: parts]
    if not boards:
        parser.error("no board matches")
    if args.engine == "am32":
        build_am32(boards, version, args.jobs)
    else:
        build_bluejay(boards, args.jobs)
    print(f"Built {len(boards)} {args.engine} images")


if __name__ == "__main__":
    main()
