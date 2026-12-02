"""Contract test for the same-input, rotated-order comparison harness."""
import json
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "benchmarks/run_ps5_same_input_compare.py"
SAMPLER = ROOT / "scripts/measure-ps5-run.py"
SPEC = importlib.util.spec_from_file_location("same_input_compare", RUNNER)
RUNNER_MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNNER_MODULE)


class SameInputCompareTests(unittest.TestCase):
    def test_metrics_preserve_each_engine_decode_denominator(self):
        tensorfold = RUNNER_MODULE.parse_metrics(
            "tensorfold-base", "Prompt: 180 tok (90.0 tok/s, 2000.0 ms) | "
            "Decode: 192 tok (20.0 tok/s, 9550.0 ms)")
        llama = RUNNER_MODULE.parse_metrics(
            "llama.cpp", "prompt eval time = 2000 ms / 180 tokens\n"
            "eval time = 9550 ms / 191 runs (50.0 ms per token, 20.0 tokens per second)")
        self.assertEqual(tensorfold["output_tokens"], 192)
        self.assertEqual(tensorfold["decode"]["rate_tokens"], 191)
        self.assertEqual(llama["output_tokens"], 192)
        self.assertEqual(llama["decode"]["rate_tokens"], 191)

    def test_three_rotated_rounds_preserve_logs_and_report_rates(self):
        (ROOT / ".context").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / ".context", prefix="same-input-") as temporary:
            temp = Path(temporary)
            tensorfold = temp / "tensorfold"
            tensorfold.write_text(
                "#!/usr/bin/env python3\nimport sys\n"
                "print('<|content_text|>same answer<|end_message|>')\n"
                "print('Prompt: 180 tok (1 tok/s, 1 ms) | Decode: 192 tok (20.0 tok/s, 1 ms)', "
                "file=sys.stderr)\n")
            llama = temp / "llama"
            llama.write_text(
                "#!/usr/bin/env python3\nimport sys\nprint('same answer')\n"
                "print('prompt eval time = 1 ms / 180 tokens', file=sys.stderr)\n"
                "print('eval time = 1 ms / 192 runs (1 ms per token, 20.0 tokens per second)', "
                "file=sys.stderr)\n")
            tensorfold.chmod(0o755)
            llama.chmod(0o755)
            model = temp / "model.gguf"
            model.touch()
            output = temp / "out"
            command = [sys.executable, str(RUNNER), "--base-binary", str(tensorfold),
                       "--candidate-binary", str(tensorfold), "--tensorfold-model", str(model),
                       "--llama-binary", str(llama), "--llama-model", str(model),
                       "--sampler", str(SAMPLER), "--output", str(output)]
            result = subprocess.run(command, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads((output / "results.json").read_text())
            self.assertTrue(report["comparison_passed"])
            self.assertEqual(len(report["samples"]), 9)
            order = [row["engine"] for row in report["samples"]]
            self.assertEqual(order, ["tensorfold-base", "tensorfold-candidate", "llama.cpp",
                                     "tensorfold-candidate", "llama.cpp", "tensorfold-base",
                                     "llama.cpp", "tensorfold-base", "tensorfold-candidate"])
            self.assertEqual(report["summary"]["llama.cpp"]["mean_decode_tokens_per_second"], 20.0)
            for row in report["samples"]:
                raw = Path(row["raw_directory"])
                self.assertTrue((raw / "stdout.log").exists())
                self.assertTrue((raw / "stderr.log").exists())


if __name__ == "__main__":
    unittest.main()
