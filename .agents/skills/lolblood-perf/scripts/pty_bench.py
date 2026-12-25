#!/usr/bin/env python3
"""Run lolblood in a PTY and report repeatable end-to-end wall times."""

from __future__ import annotations

import argparse
from collections.abc import Callable
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import queue
import re
import select
import signal
import statistics
import struct
import sys
import termios
import threading
import time


ALTERNATE_ENTER = b"\x1b[?1049h"
ALTERNATE_EXIT = b"\x1b[?1049l"
ALTERNATE_TRANSITION = re.compile(
    re.escape(ALTERNATE_ENTER) + b"|" + re.escape(ALTERNATE_EXIT)
)
SHUTDOWN_GRACE_SECONDS = 1.0
MAX_PTY_DIMENSION = 65535


def _signal_process_group(pid: int, sig: int) -> None:
    """Signal the process group led by the PTY child."""
    try:
        os.killpg(pid, sig)
    except ProcessLookupError:
        pass
    except PermissionError:
        # macOS can report EPERM while a reaped group's zombies are disappearing.
        try:
            os.getpgid(pid)
        except ProcessLookupError:
            pass
        else:
            raise


def _shutdown_child(pid: int, fd: int) -> None:
    """Terminate and reap a child without leaving a blocked PTY writer."""
    _signal_process_group(pid, signal.SIGTERM)

    deadline = time.monotonic() + SHUTDOWN_GRACE_SECONDS
    pty_open = True
    reaped = False
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if pty_open:
                ready, _, _ = select.select([fd], [], [], min(0.05, remaining))
                if ready:
                    try:
                        if not os.read(fd, 65536):
                            pty_open = False
                    except OSError as error:
                        if error.errno == errno.EIO:
                            pty_open = False
                        else:
                            raise
            else:
                select.select([], [], [], min(0.05, remaining))
            try:
                waited, _ = os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                reaped = True
                return
            if waited == pid:
                reaped = True
                return
    finally:
        # The main child may exit on SIGTERM while a descendant remains.
        # Always finish by killing the group, even after reaping that child.
        _signal_process_group(pid, signal.SIGKILL)
        if not reaped:
            try:
                os.waitpid(pid, 0)
            except ChildProcessError:
                pass


def _wait_for_child(pid: int, timeout: float) -> tuple[int, bool]:
    """Wait for child exit without polling; return status and timeout state."""
    result: queue.Queue[int | None] = queue.Queue()

    def wait() -> None:
        try:
            _, status = os.waitpid(pid, 0)
            result.put(status)
        except ChildProcessError:
            result.put(None)

    thread = threading.Thread(target=wait, daemon=True)
    thread.start()
    timed_out = False
    try:
        try:
            status = result.get(timeout=timeout)
        except queue.Empty:
            timed_out = True
            _signal_process_group(pid, signal.SIGTERM)
            try:
                status = result.get(timeout=SHUTDOWN_GRACE_SECONDS)
            except queue.Empty:
                status = None
            _signal_process_group(pid, signal.SIGKILL)
            if status is None:
                try:
                    status = result.get(timeout=1.0)
                except queue.Empty as error:
                    raise RuntimeError("could not reap lolblood after SIGKILL") from error
    except BaseException:
        _signal_process_group(pid, signal.SIGKILL)
        if thread.is_alive():
            try:
                result.get(timeout=1.0)
            except queue.Empty:
                pass
        thread.join(timeout=1.0)
        raise
    thread.join(timeout=1.0)
    if thread.is_alive():
        raise RuntimeError("child waiter did not finish")
    if status is None:
        raise RuntimeError("could not wait for lolblood")
    return status, timed_out


def _drain_pty(
    fd: int, read_ready: Callable[[], bool], deadline: float, timeout: float
) -> None:
    """Drain buffered output without exceeding the benchmark deadline."""
    while True:
        ready, _, _ = select.select([fd], [], [], 0)
        if not ready:
            return
        if time.perf_counter() >= deadline:
            raise TimeoutError(f"lolblood output drain exceeded {timeout:g}s")
        if not read_ready():
            return


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def pty_dimension(value: str) -> int:
    parsed = positive_int(value)
    if parsed > MAX_PTY_DIMENSION:
        raise argparse.ArgumentTypeError(f"must be at most {MAX_PTY_DIMENSION}")
    return parsed


def nonnegative_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be nonnegative")
    return parsed


def positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0 or parsed != parsed or parsed == float("inf"):
        raise argparse.ArgumentTypeError("must be a finite positive number")
    return parsed


def nonnegative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0 or parsed != parsed or parsed == float("inf"):
        raise argparse.ArgumentTypeError("must be a finite nonnegative number")
    return parsed


def run_once(
    binary: Path,
    workload: Path,
    root: Path,
    frames: int,
    rows: int,
    cols: int,
    delay: float,
    timeout: float,
) -> dict[str, object]:
    if not (1 <= rows <= MAX_PTY_DIMENSION and 1 <= cols <= MAX_PTY_DIMENSION):
        raise ValueError(f"rows and cols must be between 1 and {MAX_PTY_DIMENSION}")
    executable = binary if binary.is_absolute() else root / binary
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise ValueError(f"binary is not an executable file: {binary}")
    ready_read, ready_write = os.pipe()
    try:
        pid, fd = pty.fork()
    except BaseException:
        os.close(ready_read)
        os.close(ready_write)
        raise
    if pid == 0:
        try:
            os.close(ready_write)
            ready = os.read(ready_read, 1)
            os.close(ready_read)
            if ready != b"x":
                os._exit(127)
            os.chdir(root)
            env = os.environ.copy()
            env["TERM"] = "xterm-256color"
            env["COLORTERM"] = "truecolor"
            env.pop("LINES", None)
            env.pop("COLUMNS", None)
            argv = [
                str(binary),
                "--",
                sys.executable,
                str(workload),
                "--frames",
                str(frames),
                "--rows",
                str(rows),
                "--cols",
                str(cols),
                "--delay",
                str(delay),
            ]
            os.execve(str(binary), argv, env)
        except BaseException:
            os._exit(127)

    os.close(ready_read)
    output_bytes = 0
    saw_enter = False
    last_alternate_enter: bool | None = None
    tail = b""
    status: int | None = None
    pty_open = True

    def consume(chunk: bytes) -> None:
        nonlocal output_bytes, saw_enter, last_alternate_enter, tail
        output_bytes += len(chunk)
        data = tail + chunk
        for match in ALTERNATE_TRANSITION.finditer(data):
            entered = match.group(0) == ALTERNATE_ENTER
            saw_enter = saw_enter or entered
            last_alternate_enter = entered
        tail = data[-32:]

    def read_ready() -> bool:
        nonlocal pty_open
        try:
            chunk = os.read(fd, 65536)
        except OSError as error:
            if error.errno == errno.EIO:
                pty_open = False
                return False
            raise
        if not chunk:
            pty_open = False
            return False
        consume(chunk)
        return True

    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        start = time.perf_counter()
        deadline = start + timeout
        # Release the child only after the PTY has its final dimensions.
        os.write(ready_write, b"x")
        os.close(ready_write)
        ready_write = -1
        while status is None:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise TimeoutError(f"lolblood did not exit within {timeout:g}s")
            wait = min(0.05, remaining)
            if pty_open:
                ready, _, _ = select.select([fd], [], [], wait)
                if ready:
                    read_ready()
                waited, child_status = os.waitpid(pid, os.WNOHANG)
                if waited == pid:
                    status = child_status
            else:
                # A closed PTY remains readable with EIO. Wait for the child
                # directly so exit detection does not add polling delay.
                child_status, timed_out = _wait_for_child(pid, remaining)
                status = child_status
                if timed_out:
                    raise TimeoutError(f"lolblood did not exit within {timeout:g}s")
        # The child has exited; drain anything still buffered by the PTY.
        # A descendant can keep the PTY readable, so bound this loop by the
        # original deadline rather than letting it extend the benchmark.
        if pty_open:
            _drain_pty(fd, read_ready, deadline, timeout)
    except BaseException:
        if status is None:
            _shutdown_child(pid, fd)
        raise
    finally:
        if ready_write >= 0:
            os.close(ready_write)
        os.close(fd)
        if status is not None:
            # Do not leave idle descendants running into later measurements.
            _signal_process_group(pid, signal.SIGKILL)

    exit_code = os.waitstatus_to_exitcode(status)
    if exit_code != 0:
        raise RuntimeError(f"lolblood exited with status {exit_code}")
    if not saw_enter or last_alternate_enter is not False:
        raise RuntimeError(
            "lolblood did not restore the alternate screen; "
            f"output_bytes={output_bytes}, enter={saw_enter}, "
            f"restored={last_alternate_enter is False}"
        )
    return {
        "seconds": time.perf_counter() - start,
        "exit_code": exit_code,
        "output_bytes": output_bytes,
        "alternate_screen": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="path to the lolblood executable")
    parser.add_argument("--frames", type=positive_int, default=200)
    parser.add_argument("--rows", type=pty_dimension, default=24)
    parser.add_argument("--cols", type=pty_dimension, default=80)
    parser.add_argument("--delay", type=nonnegative_float, default=0.01)
    parser.add_argument("--runs", type=positive_int, default=5)
    parser.add_argument("--warmup", type=nonnegative_int, default=1)
    parser.add_argument("--timeout", type=positive_float, default=30.0)
    args = parser.parse_args()

    binary = args.binary.resolve()
    if not binary.is_file():
        parser.error(f"binary does not exist: {args.binary}")
    workload = Path(__file__).with_name("workload.py").resolve()
    root = Path.cwd()

    try:
        for _ in range(args.warmup):
            run_once(binary, workload, root, args.frames, args.rows, args.cols, args.delay, args.timeout)
        results = [
            run_once(binary, workload, root, args.frames, args.rows, args.cols, args.delay, args.timeout)
            for _ in range(args.runs)
        ]
    except (OSError, RuntimeError, TimeoutError, ValueError) as error:
        print(f"pty_bench: {error}", file=sys.stderr)
        return 1

    seconds = [float(result["seconds"]) for result in results]
    print(
        json.dumps(
            {
                "binary": str(binary),
                "workload": {
                    "frames": args.frames,
                    "rows": args.rows,
                    "cols": args.cols,
                    "delay": args.delay,
                },
                "warmup_runs": args.warmup,
                "runs": seconds,
                "median_seconds": statistics.median(seconds),
                "output_bytes": [result["output_bytes"] for result in results],
                "exit_codes": [result["exit_code"] for result in results],
                "alternate_screen": [result["alternate_screen"] for result in results],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
