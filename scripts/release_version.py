#!/usr/bin/env python3
"""Validate the package, binary and optional release tag versions."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"


def release_version(manifest, source, tag=None):
    package = re.findall(r'^\s*version:\s*"([^"]+)"\s*$', manifest, re.MULTILINE)
    binary = re.findall(r'^\s*pub const VERSION:\s*str\s*=\s*"([^"]+)"\s*$', source, re.MULTILINE)
    if len(package) != 1 or len(binary) != 1 or not re.fullmatch(VERSION, package[0]):
        raise ValueError("expected one valid version in package.blood and main.blood")
    version = package[0]
    if binary[0] != version:
        raise ValueError(f"main.blood version {binary[0]} does not match package version {version}")
    if tag is not None and tag != f"v{version}":
        raise ValueError(f"tag {tag!r} does not match package version v{version}")
    return version


def main():
    if len(sys.argv) > 2:
        print("usage: release_version.py [TAG]", file=sys.stderr)
        return 2
    try:
        version = release_version(
            (ROOT / "package.blood").read_text(),
            (ROOT / "main.blood").read_text(),
            sys.argv[1] if len(sys.argv) == 2 else None,
        )
    except ValueError as error:
        print(f"Release version: {error}", file=sys.stderr)
        return 1
    print(version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
