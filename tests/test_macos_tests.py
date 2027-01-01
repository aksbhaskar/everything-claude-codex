"""Run the PR test launcher against tiny synthetic test trees."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / ".github" / "macos_tests.py"
PASS = """import unittest
class Case(unittest.TestCase):
    def test_one(self):
        pass
"""


class MacOSTests(unittest.TestCase):
    def launch(self, left, right, serial=False):
        with tempfile.TemporaryDirectory() as root:
            tests = Path(root, "tests")
            tests.mkdir()
            (tests / "test_ecx_case.py").write_text(left, encoding="utf-8")
            (tests / "test_other.py").write_text(right, encoding="utf-8")
            args = ["-m", "unittest", "discover", "-s", "tests"] if serial else [str(LAUNCHER)]
            return subprocess.run([sys.executable, *args], cwd=root, capture_output=True,
                                  text=True, timeout=60)

    def test_one_empty_partition(self):
        for left, right in (("", PASS), (PASS, "")):
            with self.subTest(left_empty=not left):
                result = self.launch(left, right)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual((result.stdout + result.stderr).count("test_one ("), 1)

    def test_both_empty_match_serial(self):
        self.assertEqual(self.launch("", "").returncode, self.launch("", "", serial=True).returncode)

    def test_a_failed_fixture_is_not_an_empty_partition(self):
        broken = PASS + "\ndef setUpModule(): raise ValueError('fixture failed')\n"
        result = self.launch(PASS, broken)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("fixture failed", result.stdout + result.stderr)

    def test_no_result_is_not_an_empty_partition(self):
        for code in (0, 5):
            with self.subTest(exit_code=code):
                result = self.launch(f"import os\nos._exit({code})\n", PASS)
                self.assertNotEqual(result.returncode, 0)
