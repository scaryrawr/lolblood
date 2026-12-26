"""Regression tests for the bundled lolblood PTY benchmark helper."""

from __future__ import annotations

import errno
import importlib.util
import os
from pathlib import Path
import signal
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
            descriptor_polls_after_eof = 0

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
                nonlocal descriptor_polls_after_eof
                if eof and readfds:
                    descriptor_polls_after_eof += 1
                return real_select(readfds, *args, **kwargs)

            with (
                mock.patch.object(pty_bench.os, "read", new=tracked_read),
                mock.patch.object(pty_bench.select, "select", new=tracked_select),
            ):
                result = run_fake(binary, root)

            self.assertTrue(result["alternate_screen"])
            self.assertEqual(descriptor_polls_after_eof, 0)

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

    def test_process_group_signal_falls_back_to_direct_child(self) -> None:
        with (
            mock.patch.object(
                pty_bench.os, "killpg", side_effect=ProcessLookupError
            ),
            mock.patch.object(pty_bench.os, "kill") as kill,
        ):
            pty_bench._signal_process_group(123, signal.SIGTERM)
        kill.assert_called_once_with(123, signal.SIGTERM)

    def test_shutdown_reaps_after_initial_signal_error(self) -> None:
        with (
            mock.patch.object(
                pty_bench,
                "_signal_process_group",
                side_effect=[PermissionError(), None],
            ) as signal_group,
            mock.patch.object(
                pty_bench.os, "waitpid", return_value=(123, 0)
            ) as waitpid,
        ):
            with self.assertRaises(PermissionError):
                pty_bench._shutdown_child(123, 0)
        self.assertEqual(
            signal_group.call_args_list,
            [mock.call(123, signal.SIGTERM), mock.call(123, signal.SIGKILL)],
        )
        waitpid.assert_called_once_with(123, 0)

    def test_descendants_are_cleaned_on_success_and_validation_failure(self) -> None:
        esc = b"\x1b"
        cases = (
            ("success", esc + b"[?1049h" + esc + b"[?1049l", False),
            ("validation", esc + b"[?1049h", True),
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, output, validation_error in cases:
                with self.subTest(name=name):
                    pid_file = root / f"{name}.pid"
                    binary = make_binary(
                        root,
                        f"""
import os
import signal
import time
pid = os.fork()
if pid == 0:
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    with open({str(pid_file)!r}, "w") as file:
        file.write(str(os.getpid()))
    while True:
        time.sleep(1)
while not os.path.exists({str(pid_file)!r}):
    time.sleep(0.001)
os.write(1, {output!r})
""",
                    )
                    descendant = None
                    try:
                        if validation_error:
                            with self.assertRaisesRegex(
                                RuntimeError, "did not restore"
                            ):
                                run_fake(binary, root)
                        else:
                            result = run_fake(binary, root)
                            self.assertTrue(result["alternate_screen"])
                        for _ in range(100):
                            if pid_file.exists():
                                descendant = int(pid_file.read_text())
                                break
                            time.sleep(0.01)
                        self.assertIsNotNone(descendant)
                        for _ in range(100):
                            try:
                                os.kill(descendant, 0)
                            except ProcessLookupError:
                                break
                            time.sleep(0.01)
                        else:
                            self.fail(f"descendant {descendant} is still running")
                    finally:
                        if descendant is None and pid_file.exists():
                            descendant = int(pid_file.read_text())
                        if descendant is not None:
                            try:
                                os.kill(descendant, signal.SIGKILL)
                            except ProcessLookupError:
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
