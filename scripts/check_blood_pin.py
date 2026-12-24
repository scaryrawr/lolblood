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


def check(manifest, lock, compiler):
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

    pins = {}
    for line in compiler.splitlines():
        match = re.fullmatch(r"(BLOOD_[A-Z0-9_]+)=([a-z0-9.]+)", line)
        if not match or match.group(1) in pins:
            raise ValueError(f"invalid or duplicate compiler pin: {line!r}")
        pins[match.group(1)] = match.group(2)
    required = {"BLOOD_VERSION", "BLOOD_SHA256_LINUX_X86_64", "BLOOD_SHA256_LINUX_ARM64", "BLOOD_SHA256_MACOS_ARM64"}
    if pins.keys() != required or not re.fullmatch(VERSION, pins["BLOOD_VERSION"]):
        raise ValueError("invalid compiler version or missing/extra compiler pins")
    for name in required - {"BLOOD_VERSION"}:
        if not re.fullmatch(r"[0-9a-f]{64}", pins[name]):
            raise ValueError(f"invalid SHA-256 for {name}")
    dependency_version = next(iter(versions))
    if pins["BLOOD_VERSION"] != dependency_version:
        raise ValueError(
            f"CI uses Blood {pins['BLOOD_VERSION']}, but package.lock uses {dependency_version}; "
            "update .github/blood-compiler.env and all three SHA-256 checksums"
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
        check(staged("package.blood"), staged("package.lock"), staged(".github/blood-compiler.env"))
    except ValueError as error:
        print(f"Blood pin check: {error}", file=sys.stderr)
        return 1
    print("Blood dependency and CI compiler pins match")
    return 0


if __name__ == "__main__":
    sys.exit(main())
