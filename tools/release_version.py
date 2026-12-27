#!/usr/bin/env python3
"""Print the version of a release tag, if it is strict SemVer and matches VERSION."""

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]

_NUMBER = r"(?:0|[1-9][0-9]*)"
_TAG = re.compile(rf"v(?P<core>{_NUMBER}\.{_NUMBER}\.{_NUMBER})(?:-rc\.[1-9][0-9]*)?")


def release_version(tag: str, expected: str) -> str:
    """Return the version for vX.Y.Z or vX.Y.Z-rc.N."""
    match = _TAG.fullmatch(tag)
    if match is None:
        msg = f"Release tag is not vX.Y.Z or vX.Y.Z-rc.N: {tag}"
        raise ValueError(msg)
    if match["core"] != expected:
        msg = f"Tag {tag} does not match VERSION ({expected})"
        raise ValueError(msg)
    return tag.removeprefix("v")


if __name__ == "__main__":
    print(release_version(sys.argv[1], (ROOT / "VERSION").read_text().strip()))
