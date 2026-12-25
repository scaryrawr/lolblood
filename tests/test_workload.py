"""Regression tests for the deterministic profiling workload."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKLOAD = ROOT / ".agents/skills/lolblood-perf/scripts/workload.py"


class WorkloadTests(unittest.TestCase):
    def test_early_closing_consumer_exits_cleanly(self) -> None:
        process = subprocess.Popen(
            [
                sys.executable,
                str(WORKLOAD),
                "--frames",
                "1000",
                "--rows",
                "24",
                "--cols",
                "80",
                "--delay",
                "0",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            assert process.stdout is not None
            assert process.stderr is not None
            process.stdout.read(1)
            process.stdout.close()
            returncode = process.wait(timeout=10)
            stderr = process.stderr.read()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            if process.stdout is not None:
                process.stdout.close()
            if process.stderr is not None:
                process.stderr.close()

        self.assertEqual(returncode, 0, stderr.decode("utf-8", "replace"))
        self.assertNotIn(b"Exception ignored", stderr)


if __name__ == "__main__":
    unittest.main()
