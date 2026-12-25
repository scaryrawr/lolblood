#!/usr/bin/env python3
"""Emit a deterministic ANSI workload for lolblood profiling."""

from __future__ import annotations

import argparse
import math
import os
import sys
import time


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def nonnegative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0 or not math.isfinite(parsed):
        raise argparse.ArgumentTypeError("must be a finite nonnegative number")
    return parsed


def render(frames: int, rows: int, cols: int, delay: float) -> None:
    for frame in range(frames):
        # Clearing and redrawing makes the VT emulator and renderer do real work.
        sys.stdout.write("\x1b[H\x1b[2J")
        glyph = chr(ord("A") + (frame % 26))
        line = glyph * cols + "\n"
        for _ in range(rows):
            sys.stdout.write(line)
        sys.stdout.flush()
        if delay and frame + 1 < frames:
            time.sleep(delay)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=positive_int, default=120)
    parser.add_argument("--rows", type=positive_int, default=24)
    parser.add_argument("--cols", type=positive_int, default=80)
    parser.add_argument("--delay", type=nonnegative_float, default=0.01)
    args = parser.parse_args()
    try:
        render(args.frames, args.rows, args.cols, args.delay)
    except BrokenPipeError:
        # Python flushes stdout again during interpreter shutdown. Replace the
        # failed descriptor so that flush cannot turn a clean early exit into 120.
        devnull = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(devnull, sys.stdout.fileno())
        finally:
            os.close(devnull)
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
