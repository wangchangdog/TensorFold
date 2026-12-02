#!/usr/bin/env python3
"""Compare greedy autoregressive, DFlash2 and DSpark runs sequentially on Linux."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "model", "dflash2", "dspark", "sampler", "output"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--reps", type=int, default=3)
    args = parser.parse_args()
    if args.reps < 1:
        parser.error("reps must be positive")
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=False)
    variants = {"normal": [], "dflash2": ["--dflash2", args.dflash2], "dspark": ["--dspark", args.dspark]}
    prompts = {"math": "What is 12 multiplied by 13? Answer with the number only.",
               "code": "Write a Python function named add that returns a + b. Only output the code."}
    rows = []
    references = {}
    for case, prompt in prompts.items():
        for rep in range(1, args.reps + 1):
            names = list(variants)
            if rep % 2 == 0:
                names.reverse()
            for variant in names:
                name = f"{case}-{variant}-r{rep}"
                target = output / name
                command = [str(Path(args.binary).resolve()), "generate", args.model, "--prompt", prompt,
                           "--max-tokens", "192", "--max-context", "512", "--temp", "0", "--device", "0", *variants[variant]]
                with (output / f"{name}-sampler.log").open("xb") as log:
                    result = subprocess.Popen([sys.executable, args.sampler, "--output", str(target), "--timeout", "180",
                                               "--", *command], stdout=log, stderr=subprocess.STDOUT)
                    try:
                        result.wait(timeout=210)
                    except (subprocess.TimeoutExpired, KeyboardInterrupt):
                        # Let the sampler reap its workload before escalating.
                        result.terminate()
                        try:
                            result.wait(timeout=25)
                        except subprocess.TimeoutExpired:
                            result.kill()
                            result.wait(timeout=5)
                        raise
                if result.returncode:
                    print(name, "failed", result.returncode, flush=True)
                    return result.returncode
                text = (target / "stdout.log").read_bytes()
                digest = hashlib.sha256(text).hexdigest()
                if variant == "normal" and case not in references:
                    references[case] = digest
                stderr = (target / "stderr.log").read_text()
                speed = re.search(r"Decode: (\d+) tok \(([0-9.]+) tok/s, ([0-9.]+) ms\)", stderr)
                if speed is None:
                    raise ValueError(f"Missing decode metrics: {target}")
                spec = re.search(r"avg_accept=([0-9.]+), accept_rate=([0-9.]+)%, steps=(\d+) \(accepted=(\d+)/(\d+)", stderr)
                row = {"case": case, "variant": variant, "rep": rep, "raw_directory": name,
                       "output_sha256": digest, "matches_normal": digest == references.get(case),
                       "generated_tokens": int(speed[1]) if speed else None,
                       "decode_tokens_per_second": float(speed[2]) if speed else None,
                       "decode_ms": float(speed[3]) if speed else None,
                       "speculative": {"tokens_per_round": float(spec[1]), "accept_percent": float(spec[2]),
                                       "rounds": int(spec[3]), "accepted": int(spec[4]), "proposed": int(spec[5])} if spec else None}
                rows.append(row)
                (output / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
                print(name, row["decode_tokens_per_second"], "match", row["matches_normal"], flush=True)
    return 0 if all(row["matches_normal"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
