"""PTY regressions: blood build && python3 -m unittest discover -s tests -v.

No terminal emulator or Python packages required. Neovim/Vim tests are skipped
when the editor is not installed; the non-blocking regression always runs.
"""

import errno
import fcntl
import os
from pathlib import Path
import pty
import re
import select
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "lolblood"
FRAME_END = b"\x1b[?2026l"
RESIZE_CONTROL = re.compile(rb"\x1b\[\?2048(?:\$p|h|l)")


class Pipeline:
    def __init__(self, command, directory, size=(24, 80), terminal_replies=False):
        ready_read, ready_write = os.pipe()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.close(ready_write)
            os.read(ready_read, 1)
            os.close(ready_read)
            os.chdir(directory)
            os.environ.update(TERM="xterm-256color", COLORTERM="truecolor")
            os.environ.pop("LINES", None)
            os.environ.pop("COLUMNS", None)
            os.execvp("sh", ["sh", "-c", command])
        os.close(ready_read)
        self.size = size
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", *size, 0, 0))
        self.original = termios.tcgetattr(self.fd)
        self.output = bytearray()
        self.status = None
        self.terminal_replies = terminal_replies
        self.resize_enabled = False
        self.protocol_at = 0
        os.write(ready_write, b"x")
        os.close(ready_write)

    def pump(self):
        if select.select([self.fd], [], [], 0.02)[0]:
            try:
                self.output.extend(os.read(self.fd, 65536))
                if self.terminal_replies:
                    self.respond_to_resize_controls()
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
        if self.status is None:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.status = status

    def until(self, condition, message, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.pump()
            if condition():
                return
            if self.status is not None:
                break
        raise AssertionError(f"{message}; status={self.status}, bytes={len(self.output)}")

    def raw(self):
        flags = termios.tcgetattr(self.fd)[3]
        return not flags & (termios.ICANON | termios.ECHO)

    def report_size(self):
        rows, cols = self.size
        self.type(f"\x1b[48;{rows};{cols};0;0t".encode())

    def respond_to_resize_controls(self):
        # Model only mode 2048, not arbitrary terminal replies. Keep an
        # incomplete suffix so split writes exercise the relay too.
        for match in RESIZE_CONTROL.finditer(self.output, self.protocol_at):
            control = match.group()
            if control.endswith(b"$p"):
                state = 1 if self.resize_enabled else 2
                self.type(f"\x1b[?2048;{state}$y".encode())
            elif control.endswith(b"h"):
                self.resize_enabled = True
                self.report_size()
            else:
                self.resize_enabled = False
            self.protocol_at = match.end()
        self.protocol_at = max(self.protocol_at, len(self.output) - 16)

    def resize(self, rows, cols):
        self.size = rows, cols
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        if self.resize_enabled:
            self.report_size()

    def type(self, data):
        os.write(self.fd, data)

    def finish(self):
        self.until(lambda: self.status is not None, "pipeline did not exit")
        if os.waitstatus_to_exitcode(self.status) != 0:
            raise AssertionError(f"pipeline exited with status {self.status}")
        if termios.tcgetattr(self.fd) != self.original:
            raise AssertionError("terminal modes were not restored")
        if b"\x1b[?1049l" not in self.output:
            raise AssertionError("alternate screen was not restored")

    def close(self):
        if self.status is None:
            try:
                os.killpg(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(self.pid, 0)
        os.close(self.fd)


class InteractiveTests(unittest.TestCase):
    def setUp(self):
        if not BINARY.exists():
            self.fail("run blood build first")
        self.directory = tempfile.TemporaryDirectory(prefix="lolblood-test-")
        self.addCleanup(self.directory.cleanup)
        self.cwd = Path(self.directory.name)

    def pipeline(self, producer, **options):
        pipe = Pipeline(f"{producer} | {shlex.quote(str(BINARY))} --drips 0", self.cwd, **options)
        self.addCleanup(pipe.close)
        return pipe

    def editor(self, program, arguments):
        editor = shutil.which(program)
        if editor is None:
            self.skipTest(f"{program} is not installed")
        # A file updated on TextChangedI proves keys arrived *before* Enter.
        command = [editor, *arguments, "-c",
                   "autocmd TextChangedI * call writefile(getline(1, '$'), 'live.txt')",
                   "saved.txt"]
        pipe = self.pipeline(shlex.join(command))
        pipe.until(lambda: pipe.raw() and pipe.output.count(FRAME_END) >= 2,
                   "editor did not become interactive")
        pipe.type(b"iBlood is moving")
        live = self.cwd / "live.txt"
        pipe.until(lambda: live.exists() and live.read_bytes() == b"Blood is moving\n",
                   "typing was not delivered immediately")
        pipe.type(b"\x1b")
        # Wait for the standalone Escape before typing the Ex command.
        frames = pipe.output.count(FRAME_END)
        pipe.until(lambda: pipe.output.count(FRAME_END) >= frames + 4,
                   "display stopped updating")
        pipe.type(b":wq\r")
        pipe.finish()
        self.assertEqual((self.cwd / "saved.txt").read_bytes(), b"Blood is moving\n")

    def test_neovim(self):
        self.editor("nvim", ["--clean"])

    def test_neovim_dimensions_and_live_resizes(self):
        editor = shutil.which("nvim")
        if editor is None:
            self.skipTest("nvim is not installed")
        version = subprocess.check_output([editor, "--version"], text=True).splitlines()[0]
        match = re.search(r"v(\d+)\.(\d+)", version)
        if match and tuple(map(int, match.groups())) < (0, 11):
            self.skipTest("in-band resize requires Neovim 0.11 or newer")
        # Sample the editor's actual options, not just VimResized callbacks:
        # the initial size reply may arrive before startup autocmds run.
        command = [editor, "--clean", "-c",
                   "call timer_start(25, {_ -> writefile([string(&lines), string(&columns)], 'size.txt')}, {'repeat': -1})"]
        pipe = self.pipeline(shlex.join(command), size=(44, 132), terminal_replies=True)
        dimensions = self.cwd / "size.txt"

        def reports(rows, cols):
            return dimensions.exists() and dimensions.read_bytes() == f"{rows}\n{cols}\n".encode()

        pipe.until(lambda: reports(44, 132), "Neovim fell back to 80x24 at startup")
        for rows, cols in [(31, 98), (55, 150), (24, 80)]:
            pipe.resize(rows, cols)
            pipe.until(lambda: reports(rows, cols), f"Neovim did not resize to {cols}x{rows}")
        pipe.type(b":q!\r")
        pipe.finish()
        self.assertFalse(pipe.resize_enabled, "resize reports leaked into the shell")

    def test_vim_keeps_ownership_of_its_raw_mode(self):
        self.editor("vim", ["-u", "NONE", "-i", "NONE", "-n"])

    def test_leaving_fullscreen_restores_keyboard_before_eof(self):
        source = """
import os
os.write(1, b'\x1b[?1049hREADY')
os.read(0, 1)
os.write(1, b'\x1b[?1049l')
os.read(0, 100)
"""
        pipe = self.pipeline(shlex.join([sys.executable, "-c", source]))
        pipe.until(lambda: pipe.raw(), "keyboard did not become raw")
        pipe.type(b"x")
        pipe.until(lambda: not pipe.raw(), "keyboard stayed raw after leaving fullscreen")
        self.assertEqual(termios.tcgetattr(pipe.fd), pipe.original)
        self.assertIsNone(pipe.status, "producer should still be waiting for Enter")
        pipe.type(b"done\r")
        pipe.finish()

    def test_plain_text_does_not_take_over_keyboard(self):
        source = "import os; os.write(1, b'plain text'); os.read(0, 100)"
        pipe = self.pipeline(shlex.join([sys.executable, "-c", source]))
        pipe.until(lambda: pipe.output.count(FRAME_END) >= 2, "no plain-text frames")
        self.assertEqual(termios.tcgetattr(pipe.fd), pipe.original)
        pipe.type(b"done\r")
        pipe.finish()

    def test_signal_restores_keyboard_and_screen(self):
        source = """
import os
os.write(1, b'\x1b[?1049h\x1b[?2048hREADY')
while b'done' not in os.read(0, 100):
    pass
"""
        consumer = f"echo $$ > consumer.pid; exec {shlex.quote(str(BINARY))}"
        command = f"{shlex.join([sys.executable, '-c', source])} | sh -c {shlex.quote(consumer)}"
        pipe = Pipeline(command, self.cwd, terminal_replies=True)
        self.addCleanup(pipe.close)
        pipe.until(lambda: pipe.raw() and pipe.output.count(FRAME_END) >= 2,
                   "keyboard did not become raw")
        os.kill(int((self.cwd / "consumer.pid").read_text()), signal.SIGTERM)
        pipe.until(lambda: not pipe.raw() and b"\x1b[?1049l" in pipe.output,
                   "signal did not restore keyboard and screen")
        self.assertEqual(termios.tcgetattr(pipe.fd), pipe.original)
        self.assertFalse(pipe.resize_enabled, "resize reports stayed enabled after signal")
        pipe.type(b"done\r")
        pipe.until(lambda: pipe.status is not None, "pipeline did not exit after signal")
        self.assertEqual(os.waitstatus_to_exitcode(pipe.status), 128 + signal.SIGTERM)

    def test_producer_can_make_shared_terminal_nonblocking_after_startup(self):
        # Like Neovim/libuv, change flags on stdin (the same open file
        # description as lolblood's stdout) only after lolblood is drawing.
        source = """
import os, termios, tty
mode = termios.tcgetattr(0)
tty.setraw(0)
try:
    os.write(1, b'\x1b[?1049hREADY')
    os.read(0, 1)
    os.set_blocking(0, False)
    os.write(1, b'\x1b[2J\x1b[HCHANGED')
    open('nonblocking', 'w').close()
    import select
    while True:
        if select.select([0], [], [], 5)[0] and os.read(0, 1) == b'q':
            break
finally:
    termios.tcsetattr(0, termios.TCSANOW, mode)
"""
        pipe = self.pipeline(shlex.join([sys.executable, "-c", source]))
        pipe.until(lambda: pipe.output.count(FRAME_END) >= 2, "no initial frames")
        frames = pipe.output.count(FRAME_END)
        pipe.type(b"x")
        pipe.until(lambda: (self.cwd / "nonblocking").exists() and pipe.output.count(FRAME_END) >= frames + 8,
                   "shared O_NONBLOCK truncated a frame")
        pipe.type(b"q")
        pipe.finish()


if __name__ == "__main__":
    unittest.main()
