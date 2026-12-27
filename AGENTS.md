# AGENTS.md

## Purpose

Firmware for the ROV's brushless-motor ESCs. The ESCs receive DShot commands
from `mcu-firmware`. One release holds an image for every board that AM32 or
Bluejay supports, and the ROV picks the image by the board name stored in each
ESC.

## Structure

- `am32/` — our fork of AM32: C, ARM chips. It carries Manafish motor control,
  startup, current, temperature and stall protection that upstream does not
  intend to merge.
- `bluejay/` — Bluejay: 8051 assembly, EFM8 chips. Still unmodified; our settings
  are applied to the finished images in `tools/images.py`. Every Bluejay board
  stays untested until one has run on a thruster: its reversible mode has known
  problems, and it lacks the Manafish protections, voltage and current.
- `boards/` — one file per board tested on a Manafish thruster. Other boards are
  released as untested.
- `tools/` — finds boards, builds and checks images, packs the release bundle.
  `tools/asm51/` lets the free ASEM-51 assembler replace Keil.
- `tests/` — host tests for the tools and for AM32 behavior.
- `docs/` — Manafish notes on AM32 calibration and input settings.
- `VERSION` — the one version for everything. The upstream versions inside
  `am32/` and `bluejay/` stay as they are.
- `build/` — generated output, never committed.

## Commands

Needs Python 3.11.4 or later. Install the ARM toolchain once:

```sh
make -C am32 arm_sdk_install
```

```sh
python3 tools/build.py am32               # every AM32 board
python3 tools/build.py am32 --only AM60   # only matching boards
python3 tools/build.py bluejay            # x86 Linux only
python3 tools/package.py                  # needs every image
```

Every build first removes that engine's earlier images, so package only after a
full build of both.

ASEM-51 runs only on x86 Linux. It also hangs under Docker's x86 emulation on
ARM machines, which lacks the old `readdir` system call it uses. AIRBOT_V203
needs a RISC-V compiler that only the Linux toolchain includes.

### Quality

Before merging (the tests need a native C compiler):

```sh
python3 -m unittest discover -s tests
python3 tools/build.py am32
```

CI builds and checks every image of both engines. For documentation-only
changes, at minimum run `git diff --check` and verify all local links.

## Rules

- Preserve the Manafish safety behavior in `am32/Src/main.c`: back-EMF duty
  limiting, startup duty caps, stall detection, and temperature lockout.
- An image must carry its own board name. Never loosen that check: the wrong
  image has the wrong pins and dead time and can destroy the ESC.
- Never include a bootloader in a released image.
- Coordinate DShot, telemetry or manifest changes with `../mcu-firmware` and
  `../firmware`.
- Treat linker script and Keil project changes in `am32/` as part of the
  firmware change; GCC and Keil builds must describe the same memory layout.
- `tools/images.py` compares Bluejay with its official release, apart from our
  settings, while it is unmodified. Replace that check deliberately with the first change to `bluejay/`.
- Do not push without being asked. CI builds on pushes and pull requests to
  `main`; version tags may publish release artifacts.

## Upstream updates

Update one engine at a time, from an upstream release, on its own branch:

```sh
git fetch --no-tags https://github.com/am32-firmware/AM32.git refs/tags/<tag>
git merge -X subtree=am32 FETCH_HEAD
```

For Bluejay use `https://github.com/bird-sanctuary/bluejay.git` and
`subtree=bluejay`. For a single fix, use `git cherry-pick -x -X subtree=<folder>`.

- Review motor-control changes even when nothing conflicts.
- Merge these pull requests with a merge commit, never squash: squashing drops
  the link to upstream and brings old conflicts back.
- Never fetch upstream tags; they would mix with ours.
- Do not reformat or reorganize inside `am32/` or `bluejay/`.
- Retest the boards in `boards/` on hardware before a stable release.

## Releases

**Never cut a release without being explicitly asked, and confirm the version
and release notes back to the user before doing anything.**

- Releases use SemVer independently of upstream and the other Manafish firmware.
- Set `VERSION` to `X.Y.Z`. Commit message: `chore(release): vX.Y.Z`.
- Tag: `git tag vX.Y.Z` then `git push origin vX.Y.Z`. Pre-releases use
  `vX.Y.Z-rc.N` with the same `VERSION` and are marked prerelease.
- The tag triggers `.github/workflows/build.yml`, which builds every image and
  creates a **draft** GitHub release with `manafish-esc-vX.Y.Z.tar.gz` and its
  checksum. The bundle holds `manifest.json` and `images/`.
- Quality gates above must pass before tagging.

## Commits

Use Conventional Commits with an imperative, lowercase subject:

```text
<type>(<scope>): <subject>
```

Types: `feat`, `fix`, `refactor`, `perf`, `docs`, `chore`, `ci`, `build`,
`revert`. Useful scopes include `control`, `safety`, `startup`, `telemetry`,
`am32`, `bluejay`, `boards`, `build`, and `ci`.

## Keep this file useful

Update this file when the supported Manafish hardware, fork strategy, build
commands, release path, or quality gates change.
