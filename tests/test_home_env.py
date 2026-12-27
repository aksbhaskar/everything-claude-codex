"""Tests that point HOME at a temp folder must point USERPROFILE there too.

On Windows, Python finds the home folder through USERPROFILE and ignores HOME, so a test
that only sets HOME reads and writes the real home folder there. Reading the value back is fine.
"""
import glob
import os
import re
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
READ = re.compile(r'\["HOME"\](?!\s*=[^=])|\.get\("HOME"')     # env["HOME"] without a "=" after it, or .get("HOME"


def sets_only_home(line):
    return '"HOME"' in READ.sub("", line) and "USERPROFILE" not in line


class HomeEnv(unittest.TestCase):
    def test_every_temp_home_also_sets_userprofile(self):
        missing = []
        for path in sorted(glob.glob(os.path.join(TESTS, "test_*.py"))):
            if os.path.basename(path) == os.path.basename(__file__):
                continue
            with open(path, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    if sets_only_home(line):
                        missing.append(f"{os.path.basename(path)}:{n}")
        self.assertEqual(missing, [], "set USERPROFILE next to HOME on these lines")

    def test_setting_home_counts_and_reading_it_does_not(self):
        for line in ('env = {**os.environ, "HOME": tmp}', 'env["HOME"] = tmp', 'env["HOME"]=tmp',
                     'os.environ.setdefault("HOME", tmp)', 'env["HOME"] = other["HOME"]'):
            self.assertTrue(sets_only_home(line), line)
        for line in ('path = os.path.join(self.env["HOME"], ".claude")', 'home = env.get("HOME")',
                     'if env["HOME"] == tmp:', 'env.update({"HOME": tmp, "USERPROFILE": tmp})'):
            self.assertFalse(sets_only_home(line), line)


if __name__ == "__main__":
    unittest.main()
