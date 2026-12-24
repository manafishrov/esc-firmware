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

SCHEMA_VERSION = 1


def manifest_entry(
    board: Board, images: Path, tested: dict[tuple[str, str], str]
) -> dict[str, object]:
    """Describe one image, after checking it against its build record."""
    path = images / board.engine / f"{board.name}.bin"
    details = json.loads(path.with_suffix(".json").read_text())
    image = path.read_bytes()
    if (
        len(image) != details["size"]
        or hashlib.sha256(image).hexdigest() != details["sha256"]
    ):
        msg = f"{board.name}: image changed after it was built"
        raise ValueError(msg)
    key = (board.engine, board.name)
    return {
        "board": board.name,
        "name": tested.get(key),
        "engine": board.engine,
        "mcu": board.mcu,
        "tested": key in tested,
        "file": f"images/{board.engine}/{board.name}.bin",
        **details,
    }


def build_manifest(
    boards: list[Board],
    images: Path,
    version: str,
    tested: dict[tuple[str, str], str],
) -> dict[str, object]:
    """Return the manifest, refusing missing, unexpected or misnamed boards."""
    expected = {(board.engine, board.name) for board in boards}
    built = {(path.parent.name, path.stem) for path in images.glob("*/*.bin")}
    if expected != built:
        missing = sorted(expected - built)
        extra = sorted(built - expected)
        msg = f"Image set is wrong: missing {missing}, unexpected {extra}"
        raise ValueError(msg)
    if unknown := sorted(tested.keys() - expected):
        msg = f"boards/ lists boards that are not built: {unknown}"
        raise ValueError(msg)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "version": version,
        "images": [manifest_entry(board, images, tested) for board in sorted(boards)],
    }


def write_bundle(manifest: dict[str, object], images: Path, output: Path) -> None:
    """Write a bundle whose bytes depend only on its contents."""
    files = {
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
        "manifest.json": (json.dumps(manifest, indent=2) + "\n").encode(),
    }
    for entry in manifest["images"]:
        files[entry["file"]] = (images.parent / entry["file"]).read_bytes()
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

    images = ROOT / "build" / "images"
    output = ROOT / "build" / f"manafish-esc-v{version}.tar.gz"
    manifest = build_manifest(all_boards(), images, version, tested_boards())
    write_bundle(manifest, images, output)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_name(output.name + ".sha256").write_text(f"{digest}  {output.name}\n")
    print(f"{output.relative_to(ROOT)}: {len(manifest['images'])} images, {digest}")


if __name__ == "__main__":
    main()
