"""Run two independent unittest discoveries on one macOS pull request runner."""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

DISCOVER = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]
PATTERNS = ("test_ecx*.py", "test_[!e]*.py")


def can_split():
    # A future test_email.py, nested package or custom loader needs ordinary discovery.
    root = Path("tests")
    left, right = (set(root.glob(pattern)) for pattern in PATTERNS)
    return (left and right and left.isdisjoint(right)
            and left | right == set(root.glob("test*.py"))
            and not any(root.glob("*/__init__.py"))
            and all(p.is_file() and b"load_tests" not in p.read_bytes() for p in root.glob("*.py")))


def run_worker(pattern, report):
    class Runner(unittest.TextTestRunner):
        def run(self, test):
            result = super().run(test)
            # A failed setUpModule can also give zero tests and exit code 5.
            if result.wasSuccessful():
                report.write_bytes(b"passed" if result.testsRun or result.skipped else b"empty")
            return result

    sys.path[0] = os.getcwd()  # Match python -m unittest.
    unittest.main(module=None, argv=DISCOVER[2:] + ["-p", pattern], testRunner=Runner)


def main():
    if not can_split():
        return subprocess.call(DISCOVER)

    # Stream the first report and spool the second so tracebacks never interleave.
    with tempfile.TemporaryDirectory() as root, tempfile.TemporaryFile() as log:
        workers = []
        try:
            reports = [Path(root, str(i)) for i in range(len(PATTERNS))]
            for pattern, report in zip(PATTERNS, reports):
                home = tempfile.mkdtemp(dir=root)
                env = dict(os.environ, HOME=home, USERPROFILE=home, TMPDIR=home,
                           ECX_GUARD_LOG=os.path.join(home, "guard.jsonl"))
                workers.append(subprocess.Popen([sys.executable, __file__, pattern, report], env=env,
                                                stdout=log if workers else None, stderr=subprocess.STDOUT))
            codes = [worker.wait() for worker in workers]
            log.seek(0)
            shutil.copyfileobj(log, sys.stdout.buffer)
            for code, report in zip(codes, reports):
                if not report.is_file():
                    return code or 1
                if code and not (code == 5 and report.read_bytes() == b"empty"):
                    return code
            # Keep unittest's native exit status if both partitions are empty.
            return 0 if 0 in codes else codes[0]
        finally:
            for worker in workers:
                if worker.poll() is None:
                    worker.kill()
                    worker.wait()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    if len(sys.argv) == 3:
        run_worker(sys.argv[1], Path(sys.argv[2]))
    else:
        sys.exit(main())
