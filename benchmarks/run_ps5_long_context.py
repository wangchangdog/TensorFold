#!/usr/bin/env python3
"""Run bounded, sequential catalogue retrieval tests on the real Vulkan device."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "model", "sampler", "output"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=False)
    results = []
    for label, count, context, timeout in [("8k", 500, 16384, 360), ("16k", 980, 32768, 600), ("32k", 1900, 32768, 1000)]:
        prompt = "Read the catalogue records and answer the final question.\n"
        for i in range(count):
            value = "the catalogue label is SAKURA-7392." if i == count // 2 else "the sky is blue and the grass is green."
            prompt += f"Record {i:04d} says: {value}\n"
        prompt += f"What is the catalogue label in record {count // 2:04d}? Reply with the label only.\n"
        (output / f"{label}-prompt.txt").write_text(prompt)
        command = [str(Path(args.binary).resolve()), "generate", args.model, "--prompt", prompt,
                   "--max-tokens", "256", "--max-context", str(context), "--temp", "0", "--device", "0"]
        with (output / f"{label}-sampler.log").open("x") as log:
            run = subprocess.Popen([sys.executable, args.sampler, "--output", str(output / label),
                                    "--timeout", str(timeout), "--", *command], stdout=log,
                                   stderr=subprocess.STDOUT)
            try:
                run.wait(timeout=timeout + 30)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                run.terminate()
                try:
                    run.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    run.kill()
                    run.wait(timeout=5)
                raise
        text = (output / label / "stdout.log").read_text()
        finals = re.findall(r"<\|content_text\|>(.*?)(?:<\|end_message\|>|$)", text, re.S)
        answer = finals[-1].strip() if finals else ""
        row = {"label": label, "records": count, "max_context": context, "exit_code": run.returncode,
               "final_answer": answer, "correct": answer == "SAKURA-7392", "raw_directory": label}
        results.append(row)
        (output / "results.json").write_text(json.dumps(results, indent=2) + "\n")
        print(json.dumps(row), flush=True)
        if run.returncode or not row["correct"]:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
