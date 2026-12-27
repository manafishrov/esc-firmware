#!/usr/bin/env python3
"""Tests for finding boards, checking images and packing the release bundle."""

import hashlib
import json
from pathlib import Path
import struct
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import boards, images, package
from tools.release_version import release_version

AM60 = boards.Board("am32", "SKYSTARS_AM60_V2_F421", "F421")
BB21 = boards.Board("bluejay", "A_H_05", "EFM8BB21")


def am32_image(
    name="SKYSTARS_AM60_V2_F421", version="3.0.0", stack=0x20001000, entry=0x08001101
):
    body = struct.pack("<II", stack, entry) + b"MANAESC1:" + version.encode() + b"\0"
    return body.ljust(27648 - 32, b"\xff") + name.encode().ljust(32, b"\0")


def bluejay_memory(tag="#A_H_05#"):
    memory = {address: 0 for address in range(0x1000)}
    memory[0x1A0B] = 1
    defaults = bytes.fromhex("087609 087630 087601 0876ff")
    memory.update({0x500 + i: value for i, value in enumerate(defaults)})
    memory.update({0x1A40 + i: ord(c) for i, c in enumerate(tag.ljust(16))})
    memory.update({address: 0x55 for address in range(0x1C00, 0x1E00)})
    return memory


def official(*bluejay_images):
    """Treat the given images as Bluejay's official A_H_05 release."""
    digests = {"A_H_05": hashlib.sha256(image).hexdigest() for image in bluejay_images}
    return mock.patch.object(images, "official_bluejay", lambda: digests)


def hex_record(address, kind, data=b""):
    record = bytes([len(data)]) + address.to_bytes(2, "big") + bytes([kind]) + data
    return ":" + (record + bytes([-sum(record) & 0xFF])).hex().upper() + "\n"


def hex_file(image, start=0x08001000):
    records = [hex_record(0, 4, (start >> 16).to_bytes(2, "big"))]
    for offset in range(0, len(image), 128):
        address = (start + offset) & 0xFFFF
        records.append(hex_record(address, 0, image[offset : offset + 128]))
    return "".join(records) + hex_record(0, 1)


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

    def test_every_chip_has_a_flash_range(self):
        chips = {board.mcu for board in boards.all_boards()}
        self.assertEqual(chips, images.FLASH.keys())

    def test_tested_boards_exist(self):
        known = {(board.engine, board.name) for board in boards.all_boards()}
        self.assertLessEqual(boards.tested_boards().keys(), known)


class AM32ImageTests(unittest.TestCase):
    def test_accepts_the_right_image(self):
        images.check_image(AM60, am32_image(), "3.0.0")

    def test_refuses_another_board(self):
        for name in ("SKYSTARS_KO60_F421", "SKYSTARS_AM60_V2_F421X", ""):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "is for"):
                images.check_image(AM60, am32_image(name), "3.0.0")

    def test_refuses_another_version(self):
        for version in ("2.22.0", "3.0.0-dev"):
            with self.assertRaisesRegex(ValueError, "version 3.0.0"):
                images.check_image(AM60, am32_image(version=version), "3.0.0")

    def test_refuses_an_image_that_cannot_start(self):
        for fault in ({"stack": 0}, {"stack": 0x20010004}, {"entry": 0},
                      {"entry": 0x08001100}, {"entry": 0x08000101}, {"entry": 0x08007C01}):
            with self.subTest(fault), self.assertRaisesRegex(ValueError, "cannot start"):
                images.check_image(AM60, am32_image(**fault), "3.0.0")

    def test_refuses_a_truncated_image(self):
        with self.assertRaisesRegex(ValueError, "expected 27648"):
            images.check_image(AM60, am32_image()[-512:], "3.0.0")

    def test_refuses_an_image_linked_over_the_bootloader(self):
        image = am32_image()
        for start, fault in ((0x08001000, None), (0x08000000, "not linked")):
            memory = {start + offset: value for offset, value in enumerate(image)}
            with self.subTest(start=hex(start)):
                if fault is None:
                    images.check_hex_matches(AM60, memory, image)
                    continue
                with self.assertRaisesRegex(ValueError, fault):
                    images.check_hex_matches(AM60, memory, image)

    def test_refuses_a_hex_file_with_other_contents(self):
        image = am32_image()
        memory = {0x08001000 + offset: value for offset, value in enumerate(image)}
        memory[0x08002000] ^= 1
        with self.assertRaisesRegex(ValueError, "differ"):
            images.check_hex_matches(AM60, memory, image)


class BluejayImageTests(unittest.TestCase):
    def test_leaves_out_the_bootloader(self):
        image = images.image_from_hex(BB21, bluejay_memory())
        self.assertEqual(len(image), 0x1C00)
        self.assertNotIn(0x55, image)

    def test_only_changes_the_rotation_setting(self):
        image = images.image_from_hex(BB21, bluejay_memory())
        ours = images.with_our_settings(image)
        changed = {i: (a, b) for i, (a, b) in enumerate(zip(image, ours)) if a != b}
        self.assertEqual(changed, {0x0508: (1, 3), 0x1A0B: (1, 3)})
        with official(image):
            images.check_image(BB21, ours, "3.0.0")
            # Shipped as it is, it would only turn a thruster one way.
            with self.assertRaisesRegex(ValueError, "load rotation 3 by default"):
                images.check_image(BB21, image, "3.0.0")

    def test_refuses_another_board(self):
        image = images.image_from_hex(BB21, bluejay_memory("#A_H_10#"))
        with official(image), self.assertRaisesRegex(ValueError, "#A_H_10#"):
            images.check_image(BB21, image, "3.0.0")

    def test_refuses_anything_but_the_official_image(self):
        image = images.with_our_settings(images.image_from_hex(BB21, bluejay_memory()))
        for reference in (official(), official(b"other")):
            with reference, self.assertRaisesRegex(ValueError, "official"):
                images.check_image(BB21, image, "3.0.0")

    def test_refuses_data_the_image_would_drop(self):
        board = boards.Board("bluejay", "A_X_05", "EFM8BB51")
        with self.assertRaisesRegex(ValueError, "between its settings"):
            images.image_from_hex(board, {0x4000: 0})

    def test_official_list_covers_every_board_exactly(self):
        names = {board.name for board in boards.bluejay_boards()}
        digests = images.official_bluejay()
        self.assertEqual(digests.keys(), names)
        self.assertFalse([d for d in digests.values() if len(d) != 64])


class HexTests(unittest.TestCase):
    END = hex_record(0, 1)

    def test_reads_extended_addresses(self):
        text = hex_record(0, 4, b"\x08\x00") + hex_record(0x1000, 0, b"\1\2") + self.END
        self.assertEqual(images.read_hex(text), {0x08001000: 1, 0x08001001: 2})

    def test_refuses_damaged_files(self):
        good = hex_record(0, 0, b"\1\2")
        overlap = good + hex_record(0, 0, b"\3") + self.END
        for text in (good, good[:-3] + "00\n" + self.END, good[1:] + self.END,
                     good[:-3] + "\n" + self.END, overlap):
            with self.subTest(text=text), self.assertRaises(ValueError):
                images.read_hex(text)


class ReleaseVersionTests(unittest.TestCase):
    def test_accepts_releases_and_candidates(self):
        self.assertEqual(release_version("v3.0.0", "3.0.0"), "3.0.0")
        self.assertEqual(release_version("v3.0.0-rc.2", "3.0.0"), "3.0.0-rc.2")

    def test_refuses_other_tags(self):
        for tag in ("3.0.0", "v3.0", "v03.0.0", "v3.0.0-rc.0", "v3.0.0-rc1",
                    "v3.0.0-dev", "v3.0.1", "v3.0.0\n", "v3.0.0-rc.1\u0662"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                release_version(tag, "3.0.0")


class BundleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        released = images.image_from_hex(BB21, bluejay_memory())
        self.bluejay = images.with_our_settings(released)
        reference = official(released)
        reference.start()
        self.addCleanup(reference.stop)
        self.store(AM60, am32_image())
        self.store(BB21, self.bluejay)

    def store(self, board, image, start=0x08001000):
        path = self.root / "images" / board.engine / f"{board.name}.bin"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image)
        if board.engine == "am32":
            path.with_suffix(".hex").write_text(hex_file(image, start))

    def load(self, found=(AM60, BB21)):
        return package.load_images(list(found), self.root / "images", "3.0.0")

    def manifest(self, tested=None):
        tested = tested or {("am32", AM60.name): "Skystars AM60 V2"}
        return package.build_manifest(self.load(), "3.0.0", tested)

    def test_describes_every_image(self):
        am60, bluejay = self.manifest()["images"]
        self.assertEqual((am60["address"], am60["size"]), ("0x08001000", 27648))
        self.assertEqual(am60["sha256"], hashlib.sha256(am32_image()).hexdigest())
        self.assertEqual((am60["tested"], am60["name"]), (True, "Skystars AM60 V2"))
        self.assertEqual((bluejay["address"], bluejay["size"]), ("0x00000000", 0x1C00))
        self.assertEqual((bluejay["tested"], bluejay["name"]), (False, None))

    def test_refuses_an_incomplete_or_unexpected_set(self):
        extra = boards.Board("am32", "OTHER_F421", "F421")
        for found in ((AM60, BB21, extra), (AM60,)):
            with self.subTest(found=found), self.assertRaisesRegex(ValueError, "wrong"):
                self.load(found)

    def test_refuses_another_board_or_version_under_this_name(self):
        for image in (am32_image("SKYSTARS_KO60_F421"), am32_image(version="2.22.0")):
            self.store(AM60, image)
            with self.assertRaises(ValueError):
                self.load()

    def test_refuses_an_image_linked_at_another_address(self):
        for start in (0x08000000, 0x08001400):
            self.store(AM60, am32_image(), start)
            with self.assertRaisesRegex(ValueError, "not linked"):
                self.load()

    def test_refuses_a_tested_board_that_is_not_built(self):
        with self.assertRaisesRegex(ValueError, "not built"):
            self.manifest({("am32", "GONE_F421"): "Gone"})

    def test_bundle_is_complete_and_reproducible(self):
        manifest, loaded = self.manifest(), self.load()
        # Later changes on disk must not reach the bundle.
        self.store(AM60, b"changed")
        outputs = [self.root / part / "esc-v3.0.0.tar.gz" for part in "ab"]
        for output in outputs:
            package.write_bundle(manifest, loaded, output)
        self.assertEqual(*(output.read_bytes() for output in outputs))
        with tarfile.open(outputs[0]) as bundle:
            stored = json.load(bundle.extractfile("esc-v3.0.0/manifest.json"))
            self.assertEqual(stored, manifest)
            for entry in stored["images"]:
                data = bundle.extractfile("esc-v3.0.0/" + entry["file"]).read()
                self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"])


if __name__ == "__main__":
    unittest.main()
