"""Contract tests for the timeout and output protection of the Linux sampler."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/measure-ps5-run.py"
spec = importlib.util.spec_from_file_location("measure", SCRIPT)
measure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(measure)


class MeasureTests(unittest.TestCase):
    def setUp(self):
        (ROOT / ".context").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / ".context", prefix="measure-test-")
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)

    def run_command(self, code, timeout=5):
        return subprocess.run([sys.executable, str(SCRIPT), "--output", str(self.path / "result"),
                               "--timeout", str(timeout), "--interval", "0.01", "--",
                               sys.executable, "-c", code], capture_output=True, text=True, timeout=10)

    def test_failure_preserves_exit_and_output(self):
        result = self.run_command("import sys;print('fixture');sys.exit(7)")
        self.assertEqual(result.returncode, 7)
        summary = json.loads((self.path / "result/summary.json").read_text())
        self.assertEqual(summary["returncode"], 7)
        self.assertIsNone(summary["stop_reason"])
        self.assertEqual((self.path / "result/stdout.log").read_text(), "fixture\n")

    def test_timeout_stops_and_records_reason(self):
        result = self.run_command("import time;time.sleep(2)", timeout=0.1)
        self.assertEqual(result.returncode, 124)
        summary = json.loads((self.path / "result/summary.json").read_text())
        self.assertEqual(summary["stop_reason"], "timeout")
        self.assertLess(summary["elapsed_seconds"], 5)

    def test_existing_result_is_not_overwritten(self):
        self.assertEqual(self.run_command("print('original')").returncode, 0)
        self.assertNotEqual(self.run_command("print('replacement')").returncode, 0)
        self.assertEqual((self.path / "result/stdout.log").read_text(), "original\n")

    def test_termination_reaps_child_and_saves_report(self):
        child_file = self.path / "child.pid"
        code = f"import os,time;from pathlib import Path;Path({str(child_file)!r}).write_text(str(os.getpid()));time.sleep(2)"
        with subprocess.Popen([sys.executable, str(SCRIPT), "--output", str(self.path / "result"),
                               "--timeout", "5", "--interval", "0.01", "--", sys.executable, "-c", code],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            try:
                deadline = time.monotonic() + 2
                while not child_file.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(child_file.exists())
                child_pid = int(child_file.read_text())
                process.terminate()
                self.assertEqual(process.wait(timeout=3), 143)
                with self.assertRaises(ProcessLookupError):
                    os.kill(child_pid, 0)
                summary = json.loads((self.path / "result/summary.json").read_text())
                self.assertEqual(summary["stop_reason"], "signal_15")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=3)

    def test_proc_units_and_missing_file(self):
        path = self.path / "status"
        path.write_text("Name:\tfixture\nVmRSS:\t123 kB\nThreads:\t2\n")
        self.assertEqual(measure.proc_values(path), {"VmRSS": 123 * 1024, "Threads": 2})
        self.assertEqual(measure.proc_values(self.path / "absent"), {})


if __name__ == "__main__":
    unittest.main()
