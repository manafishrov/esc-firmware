# Manafish ESC Firmware

Firmware for the motor controllers (ESCs) on a Manafish ROV. It is built from two
engines, and one release covers every board either of them supports:

| Folder | Engine | Chips |
| --- | --- | --- |
| [`am32/`](am32) | Our fork of [AM32](https://github.com/am32-firmware/AM32), with motor protections for the ROV | ARM |
| [`bluejay/`](bluejay) | [Bluejay](https://github.com/bird-sanctuary/bluejay), unmodified but set to run both ways, and not yet tested on a thruster | EFM8 (BLHeli_S ESCs) |

Boards listed in [`boards/`](boards) have been tested on a Manafish thruster. All
others are built but untested.

## Build

Needs Python 3.11.4 or later. Images end up in `build/`.

```sh
make -C am32 arm_sdk_install              # once: the ARM toolchain
python3 tools/build.py am32               # every AM32 board
python3 tools/build.py am32 --only AM60   # only matching boards
python3 tools/build.py bluejay            # every Bluejay board, on x86 Linux
python3 tools/package.py                  # the release bundle, needs every image
```

## License

[GPL-3.0](LICENSE). The AM32, Bluejay and BLHeli_S authors and their contributors
retain their copyrights.
