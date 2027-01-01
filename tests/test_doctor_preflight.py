"""doctor.py --preflight: the tools ECX uses, and one install command for what's missing."""
import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRIPTS = os.path.join(ROOT, "scripts")


def load_doctor():
    """A fresh copy each time: doctor keeps its results in module globals."""
    sys.path.insert(0, SCRIPTS)   # doctor imports its helpers from there
    spec = importlib.util.spec_from_file_location("doctor_preflight", os.path.join(SCRIPTS, "doctor.py"))
    doctor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(doctor)
    return doctor


class Distro(unittest.TestCase):
    def distro(self, text):
        path = os.path.join(tempfile.mkdtemp(), "os-release")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return load_doctor().distro(path)[1]

    def test_package_manager_from_id_and_id_like(self):
        self.assertEqual(self.distro('PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nID=debian\n'), "apt")
        self.assertEqual(self.distro("ID=ubuntu\nID_LIKE=debian\n"), "apt")
        self.assertEqual(self.distro('ID=linuxmint\nID_LIKE="ubuntu debian"\n'), "apt")
        self.assertEqual(self.distro("ID=fedora\n"), "dnf")
        self.assertEqual(self.distro('ID="rocky"\nID_LIKE="rhel centos fedora"\n'), "dnf")
        self.assertEqual(self.distro("ID=arch\n"), "pacman")
        self.assertEqual(self.distro("ID=endeavouros\nID_LIKE=arch\n"), "pacman")

    def test_unknown_or_missing(self):
        self.assertIsNone(self.distro("ID=alpine\n"))
        self.assertEqual(load_doctor().distro(os.path.join(tempfile.mkdtemp(), "nothing")), (None, None))


@unittest.skipUnless(sys.platform.startswith("linux"), "the install command is for Linux distributions")
class Preflight(unittest.TestCase):
    def preflight(self, tools, manager="apt", node=None):
        """Run preflight with only `tools` on PATH (each a fake that does nothing)."""
        bindir = tempfile.mkdtemp()
        for name in tools:
            with open(os.path.join(bindir, name), "w") as f:
                f.write(f"#!/bin/sh\necho v{node}.0.0\n" if name == "node" else "#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(bindir, name), 0o755)
        doctor = load_doctor()
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"PATH": bindir}), mock.patch.object(doctor, "distro", return_value=("Test", manager)), \
                contextlib.redirect_stdout(out):
            ok = doctor.preflight()
        return ok, out.getvalue(), {c["name"]: c for c in doctor._checks_log}

    def test_optional_tools_missing_are_warnings_with_one_install_command(self):
        ok, out, checks = self.preflight(["git", "bash"])
        self.assertTrue(ok, out)
        self.assertIsNone(checks["gh, the GitHub CLI, for phone sync"]["ok"])
        command = next(line.strip() for line in out.splitlines() if line.strip().startswith("sudo apt install -y"))
        for package in ("npm", "gh", "libnotify-bin", "cron"):
            self.assertIn(package, command.split())

    def test_each_distribution_gets_its_own_package_names(self):
        out = self.preflight(["git", "bash"], manager="pacman")[1]
        self.assertIn("sudo pacman -S --needed npm github-cli libnotify cronie", out)
        out = self.preflight(["git", "bash"], manager="dnf")[1]
        self.assertIn("nodejs-npm", out)

    def test_a_missing_base_tool_fails(self):
        ok, out, checks = self.preflight(["bash"])
        self.assertFalse(ok)
        self.assertFalse(checks["git"]["ok"])
        self.assertIn(" git", out)

    def test_node_older_than_22_is_named(self):
        ok, out, checks = self.preflight(["git", "bash", "npm", "node"], node=20)
        self.assertIn("this is Node.js 20", checks["Node.js too old: qmd needs 22 or newer"]["note"])
        self.assertNotIn("npm", next((ln for ln in out.splitlines() if "apt install" in ln), ""))

    def test_npm_without_a_working_node_is_a_warning(self):
        name = "Node.js not found or not working: qmd needs 22 or newer"
        ok, out, checks = self.preflight(["git", "bash", "npm", "gh", "notify-send", "crontab"])
        self.assertTrue(ok, out)   # the base install doesn't need it
        self.assertIsNone(checks[name]["ok"])
        self.assertNotIn("npm and Node.js 22 or newer, for qmd", checks)
        self.assertNotIn("Everything ECX uses is here", out)
        self.assertIn("nodejs", next((ln for ln in out.splitlines() if "apt install" in ln), "").split())
        ok, out, checks = self.preflight(["git", "bash", "npm", "node"], node="unknown")   # `node --version` is no use
        self.assertTrue(ok, out)
        self.assertIsNone(checks[name]["ok"])
        command = next((ln for ln in out.splitlines() if "apt install" in ln), "")
        self.assertNotIn("nodejs", command.split())   # node is there: installing it again won't help

    def test_everything_there(self):
        ok, out, checks = self.preflight(["git", "bash", "npm", "node", "gh", "notify-send", "crontab"], node=22)
        self.assertTrue(ok)
        for name in ("npm and Node.js 22 or newer, for qmd", "gh, the GitHub CLI, for phone sync", "notify-send, for notifications",
                     "crontab, for the watchdog (no systemd user session)"):
            self.assertTrue(checks[name]["ok"], out)

    def test_command_line(self):
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "doctor.py"), "--preflight"],
                           capture_output=True, text=True, timeout=60)
        self.assertIn("ECX preflight", r.stdout)
        self.assertIn("Base install", r.stdout)


if __name__ == "__main__":
    unittest.main()
