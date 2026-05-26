#!/usr/bin/env python3
"""Bump [project].version in pyproject.toml (semver). Prints new version to stdout."""

from __future__ import annotations

import re
import sys
from pathlib import Path

_VERSION_RE = re.compile(r'^version\s*=\s*"(\d+)\.(\d+)\.(\d+)"\s*$', re.MULTILINE)


def read_version(text: str) -> tuple[int, int, int]:
    match = _VERSION_RE.search(text)
    if not match:
        raise SystemExit("Could not find version = \"X.Y.Z\" in pyproject.toml")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def bump(major: int, minor: int, patch: int, part: str) -> tuple[int, int, int]:
    part = part.lower().strip()
    if part == "major":
        return major + 1, 0, 0
    if part == "minor":
        return major, minor + 1, 0
    if part == "patch":
        return major, minor, patch + 1
    raise SystemExit(f"Unknown bump part: {part!r} (use major, minor, or patch)")


def write_version(text: str, version: str) -> str:
    return _VERSION_RE.sub(f'version = "{version}"', text, count=1)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: bump_version.py <major|minor|patch>")

    part = sys.argv[1]
    path = Path("pyproject.toml")
    if not path.is_file():
        raise SystemExit("pyproject.toml not found")

    original = path.read_text(encoding="utf-8")
    major, minor, patch = read_version(original)
    new_major, new_minor, new_patch = bump(major, minor, patch, part)
    new_version = f"{new_major}.{new_minor}.{new_patch}"

    path.write_text(write_version(original, new_version), encoding="utf-8")
    print(new_version)


if __name__ == "__main__":
    main()
