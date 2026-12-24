"""Checks for agreement between locked Blood packages and CI compilers."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_blood_pin import check


class CompilerPinTests(unittest.TestCase):
    def setUp(self):
        self.manifest = (ROOT / "package.blood").read_text()
        self.lock = (ROOT / "package.lock").read_text()
        self.compiler = (ROOT / ".github/blood-compiler.env").read_text()

    def test_pins_match(self):
        check(self.manifest, self.lock, self.compiler)

    def test_version_mismatch_is_rejected(self):
        version_line = self.compiler.splitlines()[0]
        compiler = self.compiler.replace(version_line, "BLOOD_VERSION=999.999.999")
        with self.assertRaises(ValueError):
            check(self.manifest, self.lock, compiler)

    def test_missing_and_invalid_checksum_are_rejected(self):
        lines = self.compiler.splitlines()
        with self.assertRaises(ValueError):
            check(self.manifest, self.lock, "\n".join(lines[:-1]))
        with self.assertRaises(ValueError):
            check(self.manifest, self.lock, self.compiler.replace(lines[-1], "BLOOD_SHA256_MACOS_ARM64=bad"))


if __name__ == "__main__":
    unittest.main()
