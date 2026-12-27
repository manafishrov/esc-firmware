"""What a correct image looks like, checked when it is built and when it is packed."""

from functools import cache
import hashlib
import struct

from .boards import ROOT, Board

# Where each chip's image starts and ends. The bootloader lies before the start on
# AM32 chips, and after the end on Bluejay chips.
FLASH = {
    "E230": (0x08001000, 0x08007C00),
    "F031": (0x08001000, 0x08007C00),
    "F051": (0x08001000, 0x08007C00),
    "F421": (0x08001000, 0x08007C00),
    "F415": (0x08001000, 0x0800F800),
    "G031": (0x08001000, 0x0800F800),
    "G071": (0x08001000, 0x0800F800),
    "G431": (0x08001000, 0x0800F800),
    "L431": (0x08001000, 0x0800F800),
    "A153": (0x00004000, 0x0000E000),
    "V203": (0x00001000, 0x0000F800),
    # Application and settings page, from bluejay/src/Modules/Codespace.asm.
    "EFM8BB21": (0x0000, 0x1C00),
    "EFM8BB51": (0x0000, 0x3200),
}

_AM32_NAME_SIZE = 32
_SRAM = (0x20000000, 0x20010000)
_AM32_VERSION_MAGIC = b"MANAESC1:"
_BLUEJAY_LAYOUT_TAG_FROM_END = 0x1C0
_BLUEJAY_SETTINGS_SIZE = 0x200
# Thrusters run both ways, but Bluejay's rotation is 1 (normal) instead of 3
# (bidirectional). It has that value in its settings, and in the code that loads
# defaults when the settings are missing: `inc R0; mov @R0, #value` for the power
# slope, PWM frequency, rotation and input polarity.
_BLUEJAY_ROTATION_SETTING = 0x0B  # offset in the settings page
_BLUEJAY_DEFAULTS = bytes.fromhex("087609 087630 087601 0876ff")
_BLUEJAY_DEFAULTS_ROTATION = 8  # offset of the value in that code
_NORMAL, _BIDIRECTIONAL = 1, 3


@cache
def official_bluejay() -> dict[str, str]:
    """Return the checksum of every official image, by board name."""
    path = ROOT / "tools" / "bluejay-v0.21.1-RC1.sha256"
    lines = path.read_text(encoding="ascii").splitlines()
    return {name: digest for digest, name in (line.split() for line in lines)}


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


def _set_rotation(image: bytes, old: int, new: int) -> bytes:
    changed = bytearray(image)
    code = bytearray(_BLUEJAY_DEFAULTS)
    code[_BLUEJAY_DEFAULTS_ROTATION] = old
    if image.count(code) != 1:
        msg = f"Bluejay does not load rotation {old} by default"
        raise ValueError(msg)
    setting = len(image) - _BLUEJAY_SETTINGS_SIZE + _BLUEJAY_ROTATION_SETTING
    for offset in (setting, image.index(code) + _BLUEJAY_DEFAULTS_ROTATION):
        if changed[offset] != old:
            msg = f"Bluejay has rotation {changed[offset]} at {offset:#x}, not {old}"
            raise ValueError(msg)
        changed[offset] = new
    return bytes(changed)


def with_our_settings(image: bytes) -> bytes:
    """Return an official Bluejay image with the settings thrusters need."""
    return _set_rotation(image, _NORMAL, _BIDIRECTIONAL)


def check_image(board: Board, image: bytes, version: str) -> None:
    """Refuse an image that is not exactly this board's, in this version."""
    start, end = FLASH[board.mcu]
    if len(image) != end - start:
        msg = f"{board.name}: image has {len(image)} bytes, expected {end - start}"
        raise ValueError(msg)
    if board.engine == "am32":
        name = image[-_AM32_NAME_SIZE:].split(b"\0")[0]
        wanted = board.name.encode("ascii")
        release = _AM32_VERSION_MAGIC + version.encode("ascii") + b"\0"
        if image.count(release) != 1:
            msg = f"{board.name}: image does not report version {version}"
            raise ValueError(msg)
        # The bootloader starts an ARM image from its first two words.
        stack, entry = struct.unpack_from("<II", image)
        if board.mcu != "V203" and not (
            _SRAM[0] < stack <= _SRAM[1] and start <= entry < end and entry & 1
        ):
            msg = f"{board.name}: image cannot start (stack {stack:#x}, entry {entry:#x})"
            raise ValueError(msg)
    else:
        name = image[-_BLUEJAY_LAYOUT_TAG_FROM_END :][:16].rstrip()
        wanted = f"#{board.name}#".encode("ascii")
    if name != wanted:
        msg = f"{board.name}: image is for {name!r}"
        raise ValueError(msg)
    # Bluejay is still unmodified, so apart from our settings every image must equal
    # the official one.
    if board.engine == "bluejay" and (
        hashlib.sha256(_set_rotation(image, _BIDIRECTIONAL, _NORMAL)).hexdigest()
        != official_bluejay().get(board.name)
    ):
        msg = f"{board.name}: image differs from the official Bluejay release"
        raise ValueError(msg)


def image_from_hex(board: Board, memory: dict[int, int]) -> bytes:
    """Return a Bluejay image from its HEX contents, without the bootloader."""
    _, end = FLASH[board.mcu]
    bootloader = {"EFM8BB21": 0x1C00, "EFM8BB51": 0xF000}[board.mcu]
    if any(end <= address < bootloader for address in memory):
        msg = f"{board.name}: image has data between its settings and bootloader"
        raise ValueError(msg)
    return bytes(memory.get(address, 0xFF) for address in range(end))


def check_hex_matches(board: Board, memory: dict[int, int], image: bytes) -> None:
    """Refuse an AM32 image whose HEX file has other contents or another address."""
    start, end = FLASH[board.mcu]
    if min(memory) != start or max(memory) != end - 1:
        msg = f"{board.name}: image is not linked at {start:#x}-{end:#x}"
        raise ValueError(msg)
    if any(image[address - start] != value for address, value in memory.items()):
        msg = f"{board.name}: HEX and BIN files differ"
        raise ValueError(msg)
