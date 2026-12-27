#!/usr/bin/env python3
"""Pack every built image and a manifest into one release bundle."""

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.boards import ROOT, Board, all_boards, tested_boards
from tools.images import FLASH, check_hex_matches, check_image, read_hex

SCHEMA_VERSION = 1


def load_images(boards: list[Board], folder: Path, version: str) -> dict[Board, bytes]:
    """Read and check every image, refusing missing or unexpected ones."""
    expected = {(board.engine, board.name) for board in boards}
    built = {(path.parent.name, path.stem) for path in folder.glob("*/*.bin")}
    if expected != built:
        missing = sorted(expected - built)
        extra = sorted(built - expected)
        msg = f"Image set is wrong: missing {missing}, unexpected {extra}"
        raise ValueError(msg)
    images = {}
    for board in sorted(boards):
        path = folder / board.engine / f"{board.name}.bin"
        image = path.read_bytes()
        check_image(board, image, version)
        if board.engine == "am32":
            linked = path.with_suffix(".hex").read_text(encoding="ascii")
            check_hex_matches(board, read_hex(linked), image)
        images[board] = image
    return images


def image_file(board: Board) -> str:
    """Return an image's path inside the bundle."""
    return f"images/{board.engine}/{board.name}.bin"


def build_manifest(
    images: dict[Board, bytes], version: str, tested: dict[tuple[str, str], str]
) -> dict[str, object]:
    """Describe every image, so the ROV can match one to an ESC by board name."""
    known = {(board.engine, board.name) for board in images}
    if unknown := sorted(tested.keys() - known):
        msg = f"boards/ lists boards that are not built: {unknown}"
        raise ValueError(msg)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "version": version,
        "images": [
            {
                "board": board.name,
                "name": tested.get((board.engine, board.name)),
                "engine": board.engine,
                "mcu": board.mcu,
                "tested": (board.engine, board.name) in tested,
                "file": image_file(board),
                "address": f"0x{FLASH[board.mcu][0]:08X}",
                "size": len(image),
                "sha256": hashlib.sha256(image).hexdigest(),
            }
            for board, image in images.items()
        ],
    }


def write_bundle(
    manifest: dict[str, object], images: dict[Board, bytes], output: Path
) -> None:
    """Write a bundle whose bytes depend only on its contents."""
    files = {
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
        "manifest.json": (json.dumps(manifest, indent=2) + "\n").encode(),
        **{image_file(board): image for board, image in images.items()},
    }
    folder = output.name.removesuffix(".tar.gz")
    output.parent.mkdir(parents=True, exist_ok=True)
    with (
        output.open("wb") as raw,
        gzip.GzipFile("", "wb", fileobj=raw, mtime=0) as compressed,
        tarfile.open(fileobj=compressed, mode="w") as bundle,
    ):
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(f"{folder}/{name}")
            info.size = len(data)
            bundle.addfile(info, io.BytesIO(data))


def main() -> None:
    """Create build/manafish-esc-v<version>.tar.gz and its checksum."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="defaults to VERSION with -dev added")
    args = parser.parse_args()
    version = args.version or (ROOT / "VERSION").read_text().strip() + "-dev"

    output = ROOT / "build" / f"manafish-esc-v{version}.tar.gz"
    images = load_images(all_boards(), ROOT / "build" / "images", version)
    manifest = build_manifest(images, version, tested_boards())
    write_bundle(manifest, images, output)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_name(output.name + ".sha256").write_text(f"{digest}  {output.name}\n")
    print(f"{output.relative_to(ROOT)}: {len(images)} images, {digest}")


if __name__ == "__main__":
    main()
