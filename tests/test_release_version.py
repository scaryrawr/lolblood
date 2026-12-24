"""Checks for release tag and source version agreement."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from release_version import release_version


class ReleaseVersionTests(unittest.TestCase):
    def test_matching_versions(self):
        self.assertEqual(release_version('version: "1.2.3"', 'pub const VERSION: str = "1.2.3"', "v1.2.3"), "1.2.3")
        self.assertEqual(release_version('version: "1.2.3-rc.1"', 'pub const VERSION: str = "1.2.3-rc.1"'), "1.2.3-rc.1")

    def test_mismatch_and_invalid_versions(self):
        for manifest, source, tag in [
            ('version: "1.2.3"', 'pub const VERSION: str = "1.2.4"', None),
            ('version: "1.2.3"', 'pub const VERSION: str = "1.2.3"', "v1.2.4"),
            ('version: "../1.2.3"', 'pub const VERSION: str = "../1.2.3"', None),
            ('version: "1.2.3"\nversion: "1.2.3"', 'pub const VERSION: str = "1.2.3"', None),
        ]:
            with self.subTest(manifest=manifest, source=source, tag=tag):
                with self.assertRaises(ValueError):
                    release_version(manifest, source, tag)


if __name__ == "__main__":
    unittest.main()
