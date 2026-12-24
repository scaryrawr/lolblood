#!/usr/bin/env python3
"""Check that staged Blood dependencies and CI use the same release."""

import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"


def field(block, name):
    match = re.search(rf'\b{name}\s*:\s*"([^"]+)"', block)
    return match.group(1) if match else None


def check(manifest, lock, workflow):
    dependencies = set()
    for block in re.findall(r"\bDep\s*\{([^{}]*)\}", manifest, re.DOTALL):
        if re.search(r"\bsource\s*:\s*\.Blood\b", block):
            name = field(block, "name")
            if not name:
                raise ValueError("a .Blood dependency has no name")
            dependencies.add(name)
    if not dependencies:
        raise ValueError("no direct .Blood dependencies found in package.blood")

    pins = {}
    for block in re.findall(r"\bLockedDep\s*\{([^{}]*)\}", lock, re.DOTALL):
        name = field(block, "name")
        if name not in dependencies:
            continue
        if name in pins:
            raise ValueError(f"duplicate lock entry for {name}")
        if field(block, "url") != "https://github.com/anomalyco/blood.git":
            raise ValueError(f"{name} is not locked to the Blood repository")
        ref = field(block, "ref") or ""
        match = re.fullmatch(rf"refs/tags/v({VERSION})", ref)
        if not match:
            raise ValueError(f"{name} must be locked to a Blood release tag, got {ref!r}")
        pins[name] = match.group(1)
    missing = dependencies - pins.keys()
    if missing:
        raise ValueError(f"missing Blood lock entries: {', '.join(sorted(missing))}")
    versions = set(pins.values())
    if len(versions) != 1:
        raise ValueError(f"Blood dependencies use different releases: {pins}")

    urls = re.findall(
        r'https://github\.com/anomalyco/blood/releases/download/[^\s"\']+', workflow
    )
    if len(urls) != 1:
        raise ValueError("expected exactly one Blood release download URL in CI")
    match = re.fullmatch(
        rf"https://github\.com/anomalyco/blood/releases/download/v({VERSION})/"
        rf"blood-({VERSION})-linux-x86_64\.tar\.gz",
        urls[0],
    )
    if not match or match.group(1) != match.group(2):
        raise ValueError(f"invalid or inconsistent CI compiler URL: {urls[0]}")
    dependency_version = next(iter(versions))
    if match.group(1) != dependency_version:
        raise ValueError(
            f"CI uses Blood {match.group(1)}, but package.lock uses {dependency_version}; "
            "update the compiler URL and SHA-256 checksum in .github/workflows/check.yml"
        )


def staged(path):
    result = subprocess.run(
        ["git", "show", f":{path}"], cwd=ROOT, capture_output=True, text=True
    )
    if result.returncode:
        raise ValueError(f"cannot read staged {path}: {result.stderr.strip()}")
    return result.stdout


def main():
    try:
        check(staged("package.blood"), staged("package.lock"), staged(".github/workflows/check.yml"))
    except ValueError as error:
        print(f"Blood pin check: {error}", file=sys.stderr)
        return 1
    print("Blood dependency and CI compiler pins match")
    return 0


if __name__ == "__main__":
    sys.exit(main())
