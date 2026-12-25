"""CLI and real-terminal smoke tests for the color models (blood build first)."""
from pathlib import Path
import shlex
import shutil
import re
import subprocess
import unittest

from test_interactive import Pipeline, FRAME_END

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "lolblood"


class ThemeTests(unittest.TestCase):
    def test_vi_keeps_animated_background_with_a_named_theme(self):
        vi = shutil.which("vi")
        if vi is None:
            self.skipTest("vi is not installed")
        for theme in (None, "purple", "blue"):
            with self.subTest(theme=theme or "blood"):
                args = [str(BINARY)]
                if theme:
                    args += ["--theme", theme]
                args += ["--", vi, "-u", "NONE", "-i", "NONE", "-n", "-N"]
                pipe = Pipeline(shlex.join(args), ROOT, size=(12, 60))
                try:
                    pipe.until(lambda: FRAME_END in pipe.output, "vi did not render")
                    start = len(pipe.output)
                    pipe.type(b"iSingle hue, same liquid ripples.\rReadable text while the background moves.")
                    colors = lambda: set(re.findall(rb"48;2;(\d+);(\d+);(\d+)", pipe.output[start:]))
                    pipe.until(lambda: len(colors()) > 8, "vi background did not animate")
                    print(f"vi theme={theme or 'blood'}: {len(colors())} animated background colors after typing")
                    pipe.type(b"\x1b:q!\r")
                    pipe.finish()
                finally:
                    pipe.close()

    def test_help_lists_models_and_invalid_colors_fail(self):
        help_result = subprocess.run([BINARY, "--help"], capture_output=True)
        self.assertEqual(help_result.returncode, 0)
        self.assertIn(b"--theme", help_result.stdout)
        self.assertIn(b"color name", help_result.stdout)
        self.assertNotIn(b"lsd", help_result.stdout)
        self.assertNotIn(b"ocean", help_result.stdout)
        for args in (["--theme"], ["--theme", "#xyz"], ["--theme", "unknown"],
                     ["--theme", "lsd"], ["--theme", "ocean"]):
            with self.subTest(args=args):
                result = subprocess.run([BINARY, *args], input=b"", capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"--theme needs", result.stderr)
                self.assertEqual(result.stdout, b"")

    def test_non_terminal_output_is_unchanged_for_every_model(self):
        source = b"\x1b[31mred\x1b[0m\n\x00\xff untouched\n"
        for theme in ("blood", "red", "orange", "yellow", "green", "cyan", "blue",
                      "purple", "magenta", "pink", "white", "black", "#40c9ff"):
            with self.subTest(theme=theme):
                result = subprocess.run([BINARY, "--theme", theme], input=source, capture_output=True)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, source)
                self.assertEqual(result.stderr, b"")

    def test_models_render_drain_and_restore_the_terminal(self):
        for theme in ("blood", "red", "orange", "yellow", "green", "cyan", "blue",
                      "purple", "magenta", "pink", "white", "black", "#40c9ff"):
            with self.subTest(theme=theme):
                command = (f"printf 'Theme smoke test\\n' | {shlex.quote(str(BINARY))} "
                           f"--theme {shlex.quote(theme)} --drips 0")
                pipe = Pipeline(command, ROOT, size=(8, 32))
                try:
                    pipe.finish()
                    self.assertIn(FRAME_END, pipe.output)
                    if theme == "blood":
                        self.assertIn(b"38;2;", pipe.output)
                    self.assertIn(b"48;2;", pipe.output)
                finally:
                    pipe.close()


if __name__ == "__main__":
    unittest.main()
