"""auto_allow_reads and notify_done read the JSON Claude Code sends them as UTF-8, whatever Python's default is.

On Windows Python decodes a pipe as cp1252, so a path with "ö" in it (a Windows user named Jörg) reached these
hooks garbled. auto_allow_reads then asked before reads in a vault under such a folder, and notify_done couldn't
open the transcript, so the notification never showed.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUTO_ALLOW_READS = os.path.join(ROOT, "hooks", "auto_allow_reads.py")
NOTIFY_DONE = os.path.join(ROOT, "hooks", "notify_done.py")
WINDOWS_ONLY = "a path with non-ASCII letters can't be opened at all under the C locale, and macOS and Linux " \
               "default to UTF-8, so this one is Windows-only"
# Runs a hook with subprocess.Popen swapped for a recorder: notify_done's toast is seen here, never shown.
RECORD_TOASTS = (
    "import json, runpy, subprocess, sys\n"
    "titles = []\n"
    "subprocess.Popen = lambda args, **kw: titles.append((kw.get('env') or {}).get('ECX_TOAST_TITLE'))\n"
    "try:\n"
    "    runpy.run_path(sys.argv[1], run_name='__main__')\n"
    "except SystemExit:\n"
    "    pass\n"
    "print('TOASTS ' + json.dumps(titles))\n"
)


def run(args, payload, home, **extra):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "ECX_QUIET_HOURS", "ECX_VAULT")}
    env.update(HOME=home, USERPROFILE=home, PYTHONUTF8="0", **extra)   # keep Python's default, cp1252 on Windows
    return subprocess.run([sys.executable, *args], input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                          env=env, capture_output=True, timeout=60)


class HooksReadUtf8(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", WINDOWS_ONLY)
    def test_auto_allow_reads_approves_a_read_in_a_vault_under_a_non_ascii_folder(self):
        home = tempfile.mkdtemp()
        vault, project = os.path.join(home, "Jörg", "vault"), os.path.join(home, "project")
        for d in (vault, project):
            os.makedirs(d)
        note = os.path.join(vault, "notes.md")
        with open(note, "w", encoding="utf-8") as f:
            f.write("# notes\n")
        r = run([AUTO_ALLOW_READS], {"tool_name": "Read", "tool_input": {"file_path": note}, "cwd": project},
                home, ECX_VAULT=vault)
        self.assertIn('"behavior": "allow"', r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"))

    @unittest.skipUnless(os.name == "nt", WINDOWS_ONLY)
    def test_notify_done_shows_the_toast_for_a_transcript_under_a_non_ascii_folder(self):
        home = tempfile.mkdtemp()
        project = os.path.join(home, "Jörg", "Kyōto")
        transcript = os.path.join(home, "Jörg", ".claude", "projects", "p", "s.jsonl")
        os.makedirs(project)
        os.makedirs(os.path.dirname(transcript))
        asked = datetime.fromtimestamp(time.time() - 120, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        with open(transcript, "w", encoding="utf-8") as f:   # a turn that took two minutes, long enough to notify
            f.write(json.dumps({"type": "user", "timestamp": asked, "message": {"content": "Tidy the notes"}}) + "\n")
            f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Done."}]}}) + "\n")
        r = run(["-c", RECORD_TOASTS, NOTIFY_DONE], {"transcript_path": transcript, "cwd": project}, home)
        line = next((ln for ln in r.stdout.decode("utf-8", "replace").splitlines() if ln.startswith("TOASTS ")), None)
        self.assertIsNotNone(line, r.stderr.decode("utf-8", "replace"))
        self.assertEqual(json.loads(line[len("TOASTS "):]), ["Claude done · Kyōto"])


if __name__ == "__main__":
    unittest.main()
