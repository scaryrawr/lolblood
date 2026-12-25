"""Regression tests for the bundled lolblood PTY benchmark helper."""

from __future__ import annotations

import errno
import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "lolblood_pty_bench",
    ROOT / ".agents/skills/lolblood-perf/scripts/pty_bench.py",
)
assert SPEC is not None and SPEC.loader is not None
pty_bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pty_bench)
WORKLOAD = Path(__file__)


def make_binary(root: Path, body: str) -> Path:
    binary = root / "fake-lolblood"
    binary.write_text("#!/usr/bin/env python3\n" + body)
    binary.chmod(0o755)
    return binary


def run_fake(binary: Path, root: Path, timeout: float = 5.0) -> dict[str, object]:
    return pty_bench.run_once(
        binary,
        WORKLOAD,
        root,
        frames=1,
        rows=7,
        cols=19,
        delay=0,
        timeout=timeout,
    )


class PtyBenchTests(unittest.TestCase):
    def test_child_waits_for_pty_sizing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            geometry = root / "geometry.txt"
            binary = make_binary(
                root,
                f"""
import os
size = os.get_terminal_size()
with open({str(geometry)!r}, "w") as file:
    file.write(f"{{size.columns}}x{{size.lines}}")
os.write(1, b"\\x1b[?1049h\\x1b[?1049l")
""",
            )
            original_ioctl = pty_bench.fcntl.ioctl

            def slow_ioctl(fd: int, request: int, argument: bytes) -> int:
                time.sleep(0.2)
                return original_ioctl(fd, request, argument)

            with mock.patch.object(pty_bench.fcntl, "ioctl", new=slow_ioctl):
                result = run_fake(binary, root)

            self.assertEqual(geometry.read_text(), "19x7")
            self.assertTrue(result["alternate_screen"])

    def test_successful_run_cleans_up_process_group(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            binary = make_binary(
                root,
                """
import os
os.write(1, b"\\x1b[?1049h\\x1b[?1049l")
""",
            )
            with mock.patch.object(
                pty_bench,
                "_signal_process_group",
                wraps=pty_bench._signal_process_group,
            ) as signal_group:
                result = run_fake(binary, root)

            self.assertTrue(result["alternate_screen"])
            signal_group.assert_called_once_with(mock.ANY, signal.SIGKILL)

    def test_reentry_after_exit_is_not_restored(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            binary = make_binary(
                root,
                """
import os
os.write(1, b"\\x1b[?1049h\\x1b[?1049l\\x1b[?1049h")
""",
            )
            with self.assertRaisesRegex(RuntimeError, "did not restore"):
                run_fake(binary, root)

    def test_out_of_range_dimensions_are_rejected(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(Path(pty_bench.__file__).resolve()),
                "./lolblood",
                "--rows",
                "65536",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)
        with self.assertRaises(ValueError):
            pty_bench.run_once(
                ROOT / "lolblood", WORKLOAD, ROOT, 1, 0, 80, 0, 1
            )

    def test_non_executable_binary_is_rejected_before_launch(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            binary = root / "not-executable"
            binary.write_text("#!/usr/bin/env python3\n")
            binary.chmod(0o644)

            with self.assertRaisesRegex(ValueError, "not an executable"):
                pty_bench.run_once(binary, WORKLOAD, root, 1, 7, 19, 0, 1)

            result = subprocess.run(
                [
                    sys.executable,
                    str(Path(pty_bench.__file__).resolve()),
                    str(binary),
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("not an executable", result.stderr)
            self.assertNotIn("status 127", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_closed_pty_does_not_busy_poll(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            binary = make_binary(
                root,
                """
import os
import time
os.write(1, b"\\x1b[?1049h\\x1b[?1049l")
for fd in (0, 1, 2):
    try:
        os.close(fd)
    except OSError:
        pass
time.sleep(0.3)
""",
            )
            real_read = pty_bench.os.read
            real_select = pty_bench.select.select
            eof = False
            polls_after_eof = 0

            def tracked_read(fd: int, size: int) -> bytes:
                nonlocal eof
                try:
                    chunk = real_read(fd, size)
                except OSError as error:
                    if error.errno == errno.EIO:
                        eof = True
                    raise
                if not chunk:
                    eof = True
                return chunk

            def tracked_select(readfds, *args, **kwargs):
                nonlocal polls_after_eof
                if eof:
                    polls_after_eof += 1
                return real_select(readfds, *args, **kwargs)

            with (
                mock.patch.object(pty_bench.os, "read", new=tracked_read),
                mock.patch.object(pty_bench.select, "select", new=tracked_select),
            ):
                result = run_fake(binary, root)

            self.assertTrue(result["alternate_screen"])
            self.assertEqual(polls_after_eof, 0)

    def test_post_exit_drain_is_bounded_by_timeout(self) -> None:
        started = time.monotonic()
        with (
            mock.patch.object(
                pty_bench.select, "select", return_value=([0], [], [])
            ),
            self.assertRaisesRegex(TimeoutError, "output drain"),
        ):
            pty_bench._drain_pty(0, lambda: True, time.perf_counter() + 0.1, 0.1)
        self.assertLess(time.monotonic() - started, 1.0)

    def test_wait_timeout_uses_sigterm_grace_before_sigkill(self) -> None:
        ready_read, ready_write = os.pipe()
        pid = os.fork()
        if pid == 0:
            try:
                os.setpgid(0, 0)
                os.close(ready_read)
                signal.signal(signal.SIGTERM, signal.SIG_IGN)
                os.write(ready_write, b"x")
                os.close(ready_write)
                while True:
                    time.sleep(1)
            except BaseException:
                os._exit(127)

        os.close(ready_write)
        reaped = False
        try:
            self.assertEqual(os.read(ready_read, 1), b"x")
            real_killpg = pty_bench.os.killpg
            signals = []

            def tracked_killpg(process_group: int, sig: int) -> None:
                signals.append(sig)
                real_killpg(process_group, sig)

            with (
                mock.patch.object(pty_bench, "SHUTDOWN_GRACE_SECONDS", 0.05),
                mock.patch.object(pty_bench.os, "killpg", new=tracked_killpg),
            ):
                status, timed_out = pty_bench._wait_for_child(pid, 0.05)

            self.assertTrue(timed_out)
            self.assertEqual(os.waitstatus_to_exitcode(status), -signal.SIGKILL)
            self.assertEqual(signals, [signal.SIGTERM, signal.SIGKILL])
            with self.assertRaises(ChildProcessError):
                os.waitpid(pid, os.WNOHANG)
            reaped = True
        finally:
            if not reaped:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    os.waitpid(pid, 0)
                except ChildProcessError:
                    pass
            os.close(ready_read)

    def test_shutdown_escalates_to_sigkill(self) -> None:
        ready_read, ready_write = os.pipe()
        output_read, output_write = os.pipe()
        pid = os.fork()
        if pid == 0:
            try:
                os.setpgid(0, 0)
                os.close(ready_read)
                os.close(output_read)
                signal.signal(signal.SIGTERM, signal.SIG_IGN)
                os.write(ready_write, b"x")
                os.close(ready_write)
                while True:
                    time.sleep(1)
            except BaseException:
                os._exit(127)

        os.close(ready_write)
        os.close(output_write)
        reaped = False
        try:
            self.assertEqual(os.read(ready_read, 1), b"x")
            real_killpg = pty_bench.os.killpg
            signals = []

            def tracked_killpg(process_group: int, sig: int) -> None:
                signals.append(sig)
                real_killpg(process_group, sig)

            with (
                mock.patch.object(pty_bench, "SHUTDOWN_GRACE_SECONDS", 0.05),
                mock.patch.object(pty_bench.os, "killpg", new=tracked_killpg),
            ):
                pty_bench._shutdown_child(pid, output_read)

            self.assertEqual(signals, [signal.SIGTERM, signal.SIGKILL])
            with self.assertRaises(ChildProcessError):
                os.waitpid(pid, os.WNOHANG)
            reaped = True
        finally:
            if not reaped:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    os.waitpid(pid, 0)
                except ChildProcessError:
                    pass
            for fd in (ready_read, output_read):
                try:
                    os.close(fd)
                except OSError:
                    pass

    def test_shutdown_signals_descendant_process_group(self) -> None:
        ready_read, ready_write = os.pipe()
        term_read, term_write = os.pipe()
        output_read, output_write = os.pipe()
        pid = os.fork()
        if pid == 0:
            try:
                os.setpgid(0, 0)
                os.close(ready_read)
                os.close(term_read)
                os.close(output_read)
                os.close(output_write)
                descendant = os.fork()
                if descendant == 0:
                    def on_term(signum: int, frame: object) -> None:
                        os.write(term_write, b"T")

                    signal.signal(signal.SIGTERM, on_term)
                    os.write(ready_write, b"D")
                    os.close(ready_write)
                    while True:
                        time.sleep(1)
                os.close(term_write)
                # The main child exits on SIGTERM; the descendant must still
                # receive the final process-group SIGKILL.
                os.write(ready_write, b"M")
                os.close(ready_write)
                while True:
                    time.sleep(1)
            except BaseException:
                os._exit(127)

        os.close(ready_write)
        os.close(term_write)
        os.close(output_write)
        reaped = False
        try:
            ready = []
            for _ in range(2):
                self.assertTrue(
                    pty_bench.select.select([ready_read], [], [], 2)[0]
                )
                ready.append(os.read(ready_read, 1))
            self.assertEqual(set(ready), {b"M", b"D"})

            real_killpg = pty_bench.os.killpg
            signals = []

            def tracked_killpg(process_group: int, sig: int) -> None:
                signals.append(sig)
                real_killpg(process_group, sig)

            with (
                mock.patch.object(pty_bench, "SHUTDOWN_GRACE_SECONDS", 0.05),
                mock.patch.object(pty_bench.os, "killpg", new=tracked_killpg),
            ):
                pty_bench._shutdown_child(pid, output_read)
            reaped = True

            self.assertEqual(signals, [signal.SIGTERM, signal.SIGKILL])
            self.assertTrue(pty_bench.select.select([term_read], [], [], 1)[0])
            self.assertEqual(os.read(term_read, 1), b"T")
        finally:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                # The group may already be gone after the final SIGKILL.
                pass
            if not reaped:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    os.waitpid(pid, 0)
                except ChildProcessError:
                    pass
            for fd in (ready_read, term_read, output_read):
                try:
                    os.close(fd)
                except OSError:
                    pass

    def test_timeout_kills_a_sigterm_ignoring_child(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            binary = make_binary(
                root,
                """
import os
import signal
signal.signal(signal.SIGTERM, signal.SIG_IGN)
signal.signal(signal.SIGALRM, signal.SIG_DFL)
signal.alarm(3)
os.write(1, b"\\x1b[?1049h")
while True:
    os.write(1, b"x" * 1024)
""",
            )
            started = time.monotonic()
            with mock.patch.object(pty_bench, "SHUTDOWN_GRACE_SECONDS", 0.1):
                with self.assertRaises(TimeoutError):
                    run_fake(binary, root, timeout=0.1)
            self.assertLess(time.monotonic() - started, 2.0)


if __name__ == "__main__":
    unittest.main()
