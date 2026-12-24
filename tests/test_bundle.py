#!/usr/bin/env python3
"""Tests for finding boards, checking images and packing the release bundle."""

import hashlib
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import boards, build, package
from tools.release_version import release_version

AM60 = boards.Board("am32", "SKYSTARS_AM60_V2_F421", "F421")
BB21 = boards.Board("bluejay", "A_H_05", "EFM8BB21")


def am32_image(name="SKYSTARS_AM60_V2_F421", version="3.0.0"):
    body = b"code" + b"MANAESC1:" + version.encode() + b"\0"
    return body.ljust(96, b"\xff") + name.encode().ljust(32, b"\0")


def bluejay_memory(tag="#A_H_05#"):
    memory = {address: 0 for address in range(0x1000)}
    memory.update({0x1A40 + i: ord(c) for i, c in enumerate(tag.ljust(16))})
    memory.update({address: 0x55 for address in range(0x1C00, 0x1E00)})
    return memory


def hex_record(address, kind, data=b""):
    record = bytes([len(data)]) + address.to_bytes(2, "big") + bytes([kind]) + data
    return ":" + (record + bytes([-sum(record) & 0xFF])).hex().upper() + "\n"


class BoardTests(unittest.TestCase):
    def test_finds_every_board_once(self):
        found = boards.all_boards()
        self.assertEqual(len(found), len({(b.engine, b.name) for b in found}))
        self.assertIn(AM60, found)
        self.assertIn(BB21, found)
        self.assertIn(boards.Board("bluejay", "OA_H_120", "EFM8BB21"), found)
        self.assertIn(boards.Board("bluejay", "E_X_30", "EFM8BB51"), found)

    def test_leaves_out_can_and_simulator_builds(self):
        names = [board.name for board in boards.am32_boards()]
        self.assertFalse([n for n in names if n.endswith("_CAN") or "SITL" in n])

    def test_tested_boards_exist(self):
        known = {(board.engine, board.name) for board in boards.all_boards()}
        self.assertLessEqual(boards.tested_boards().keys(), known)


class ImageTests(unittest.TestCase):
    def test_accepts_the_right_am32_image(self):
        build.check_am32_image(am32_image(), AM60, "3.0.0")

    def test_refuses_another_am32_board(self):
        with self.assertRaisesRegex(ValueError, "SKYSTARS_KO60_F421"):
            build.check_am32_image(am32_image("SKYSTARS_KO60_F421"), AM60, "3.0.0")

    def test_refuses_another_version(self):
        for version in ("2.22.0", "3.0.0-dev"):
            with self.assertRaisesRegex(ValueError, "version 3.0.0"):
                build.check_am32_image(am32_image(version=version), AM60, "3.0.0")

    def test_bluejay_image_leaves_out_the_bootloader(self):
        image = build.bluejay_image(bluejay_memory(), BB21)
        self.assertEqual(len(image), 0x1C00)
        self.assertNotIn(0x55, image)

    def test_refuses_another_bluejay_board(self):
        with self.assertRaisesRegex(ValueError, "#A_H_10#"):
            build.bluejay_image(bluejay_memory("#A_H_10#"), BB21)

    def test_refuses_data_the_image_would_drop(self):
        board = boards.Board("bluejay", "A_X_05", "EFM8BB51")
        with self.assertRaisesRegex(ValueError, "between its settings"):
            build.bluejay_image({0x4000: 0}, board)


class HexTests(unittest.TestCase):
    END = hex_record(0, 1)

    def test_reads_extended_addresses(self):
        text = hex_record(0, 4, b"\x08\x00") + hex_record(0x1000, 0, b"\1\2") + self.END
        self.assertEqual(build.read_hex(text), {0x08001000: 1, 0x08001001: 2})

    def test_refuses_damaged_files(self):
        good = hex_record(0, 0, b"\1\2")
        overlap = good + hex_record(0, 0, b"\3") + self.END
        for text in (good, good[:-3] + "00\n" + self.END, good[1:] + self.END,
                     good[:-3] + "\n" + self.END, overlap):
            with self.subTest(text=text), self.assertRaises(ValueError):
                build.read_hex(text)


class ReleaseVersionTests(unittest.TestCase):
    def test_accepts_releases_and_candidates(self):
        self.assertEqual(release_version("v3.0.0", "3.0.0"), "3.0.0")
        self.assertEqual(release_version("v3.0.0-rc.2", "3.0.0"), "3.0.0-rc.2")

    def test_refuses_other_tags(self):
        for tag in ("3.0.0", "v3.0", "v03.0.0", "v3.0.0-rc.0", "v3.0.0-rc1",
                    "v3.0.0-dev", "v3.0.1", "v3.0.0\n"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                release_version(tag, "3.0.0")


class BundleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.images = self.root / "images"
        original, build.IMAGES = build.IMAGES, self.images
        self.addCleanup(setattr, build, "IMAGES", original)
        build._write(AM60, am32_image(), 0x08001000)
        build._write(BB21, b"bluejay", 0)
        self.tested = {("am32", AM60.name): "Skystars AM60 V2"}

    def manifest(self, found=(AM60, BB21)):
        return package.build_manifest(list(found), self.images, "3.0.0", self.tested)

    def test_describes_every_image(self):
        am60, bluejay = self.manifest()["images"]
        self.assertEqual(am60["address"], "0x08001000")
        self.assertEqual(am60["sha256"], hashlib.sha256(am32_image()).hexdigest())
        self.assertEqual((am60["tested"], am60["name"]), (True, "Skystars AM60 V2"))
        self.assertEqual((bluejay["tested"], bluejay["name"]), (False, None))

    def test_refuses_an_incomplete_or_unexpected_set(self):
        extra = boards.Board("am32", "OTHER_F421", "F421")
        for found in ((AM60, BB21, extra), (AM60,)):
            with self.subTest(found=found), self.assertRaisesRegex(ValueError, "wrong"):
                self.manifest(found)

    def test_refuses_an_image_changed_after_the_build(self):
        (self.images / "bluejay" / "A_H_05.bin").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.manifest()

    def test_bundle_is_complete_and_reproducible(self):
        outputs = [self.root / part / "esc-v3.0.0.tar.gz" for part in "ab"]
        for output in outputs:
            package.write_bundle(self.manifest(), self.images, output)
        self.assertEqual(*(output.read_bytes() for output in outputs))
        with tarfile.open(outputs[0]) as bundle:
            manifest = json.load(bundle.extractfile("esc-v3.0.0/manifest.json"))
            for entry in manifest["images"]:
                data = bundle.extractfile("esc-v3.0.0/" + entry["file"]).read()
                self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"])


if __name__ == "__main__":
    unittest.main()
