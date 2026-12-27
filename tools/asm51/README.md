# ASEM-51 frontend

`asm_frontend.py` and `assembler.py` let the free ASEM-51 assembler build
Bluejay, whose own build needs Keil. They come from
[Compasless/srot-esc-firmware](https://github.com/Compasless/srot-esc-firmware)
at commit `e6910fe`, copyright 2026 Compasless contributors, GPL-3.0-or-later.

Manafish change, 2026-12-24: includes are also looked up in extra folders, for Bluejay's
separate settings folder.
