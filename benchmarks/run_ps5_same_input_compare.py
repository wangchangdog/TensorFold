#!/usr/bin/env python3
"""Compare TensorFold base/candidate and llama.cpp on one byte-identical raw prompt.

The runner intentionally does not connect to a device itself.  It invokes the
supplied local executables through measure-ps5-run.py, which creates a separate
directory containing stdout, stderr, memory telemetry, and the exact argv.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys


# This is deliberately an ordinary coding request rather than a synthetic token
# stream.  Actual engine-reported input counts are recorded and range-checked.
DEFAULT_PROMPT = """<|message_system|><|content_text|>Thinking effort level: 0<|end_message|><|message_user|><|content_text|>Implement a small Python utility for a command-line backup tool. The utility receives a list of file records, where each record has a path, a size in bytes, and an optional modified timestamp. Return a dictionary with the total file count, total bytes, the largest file path, and a list of duplicate paths removed while preserving the first occurrence. Treat missing timestamps as unknown rather than zero. Do not read files, access the network, or use third-party packages. Explain the algorithm briefly, then provide complete Python code with type hints and two focused examples. The function must handle an empty list without raising an exception. Prefer clear names, linear-time processing, and deterministic output. Do not add logging, classes, command-line parsing, markdown tables, or placeholder implementations. Keep the answer self-contained so it can be copied into an existing project and tested immediately.<|end_message|>"""

TF_METRICS = re.compile(
    r"Prompt:\s*(\d+) tok \(([0-9.]+) tok/s, ([0-9.]+) ms\)\s*\|\s*"
    r"Decode:\s*(\d+) tok \(([0-9.]+) tok/s, ([0-9.]+) ms\)", re.S)
LLAMA_PROMPT = re.compile(r"prompt eval time\s*=\s*([0-9.]+) ms\s*/\s*(\d+) tokens", re.I)
LLAMA_DECODE = re.compile(
    r"eval time\s*=\s*([0-9.]+) ms\s*/\s*(\d+) runs\s*"
    r"\(\s*([0-9.]+) ms per token,\s*([0-9.]+) tokens per second\)", re.I)


def argv_json(value):
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"must be a JSON argv list: {exc}") from exc
    if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
        raise argparse.ArgumentTypeError("must be a JSON list of strings")
    return parsed


def parse_metrics(engine, stderr):
    if engine.startswith("tensorfold"):
        match = TF_METRICS.search(stderr)
        if not match:
            raise ValueError("TensorFold Prompt/Decode metrics were not found")
        generated = int(match[4])
        return {"prompt_tokens": int(match[1]),
                "prefill": {"tokens": int(match[1]), "tokens_per_second": float(match[2]), "ms": float(match[3])},
                "output_tokens": generated,
                "decode": {"rate_tokens": max(0, generated - 1), "tokens_per_second": float(match[5]),
                           "ms": float(match[6])}}
    prompt = LLAMA_PROMPT.search(stderr)
    decode = LLAMA_DECODE.search(stderr)
    if not prompt or not decode:
        raise ValueError("llama.cpp prompt eval/eval metrics were not found")
    eval_runs = int(decode[2])
    return {"prompt_tokens": int(prompt[2]),
            "prefill": {"tokens": int(prompt[2]), "tokens_per_second": 1000 * int(prompt[2]) / float(prompt[1]), "ms": float(prompt[1])},
            # llama.cpp's eval timing excludes its first sampled token.
            "output_tokens": eval_runs + 1,
            "decode": {"rate_tokens": eval_runs, "tokens_per_second": float(decode[4]),
                       "ms": float(decode[1])}}


def command_for(engine, args, prompt_path):
    if engine == "tensorfold-base":
        return [str(Path(args.base_binary).resolve()), "generate", args.tensorfold_model,
                "--prompt", prompt_path.read_text(), "--max-tokens", str(args.tokens),
                "--max-context", str(args.context), "--temp", "0", "--device", args.device,
                "--no-chat",
                *args.base_extra]
    if engine == "tensorfold-candidate":
        return [str(Path(args.candidate_binary).resolve()), "generate", args.tensorfold_model,
                "--prompt", prompt_path.read_text(), "--max-tokens", str(args.tokens),
                "--max-context", str(args.context), "--temp", "0", "--device", args.device,
                "--no-chat",
                *args.candidate_extra]
    return [str(Path(args.llama_binary).resolve()), "-m", args.llama_model, "-f", str(prompt_path),
            "-no-cnv", "--simple-io", "-n", str(args.tokens), "-c", str(args.context),
            "--temp", "0", "--seed", str(args.seed), "-b", str(args.batch), "-ub", str(args.ubatch),
            "-ngl", str(args.gpu_layers), "-dev", f"Vulkan{args.device}", "-fa", "on", "--perf",
            *args.llama_extra]


def run_one(engine, round_number, args, output, prompt_path):
    target = output / f"round-{round_number:02d}" / engine
    target.parent.mkdir(parents=True, exist_ok=True)
    command = command_for(engine, args, prompt_path)
    invocation = [sys.executable, args.sampler, "--output", str(target), "--timeout", str(args.timeout), "--", *command]
    with (target.parent / (engine + "-sampler.log")).open("x") as log:
        completed = subprocess.Popen(invocation, stdout=log, stderr=subprocess.STDOUT)
        try:
            completed.wait(timeout=args.timeout + 30)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            completed.terminate()
            completed.wait(timeout=25)
            raise
    stdout_path, stderr_path, summary_path = target / "stdout.log", target / "stderr.log", target / "summary.json"
    stdout = stdout_path.read_bytes() if stdout_path.exists() else b""
    stderr = stderr_path.read_text(errors="replace") if stderr_path.exists() else ""
    errors = []
    try:
        summary = json.loads(summary_path.read_text())
    except (OSError, ValueError) as exc:
        summary = None
        errors.append(f"invalid sampler summary: {exc}")
    if completed.returncode != 0:
        errors.append(f"sampler returncode {completed.returncode}")
    if summary and (summary.get("returncode") != 0 or summary.get("stop_reason") is not None):
        errors.append(f"workload returncode={summary.get('returncode')} stop_reason={summary.get('stop_reason')}")
    try:
        metrics = parse_metrics(engine, stderr)
    except ValueError as exc:
        metrics = {"prompt_tokens": None, "output_tokens": None, "prefill": None, "decode": None}
        errors.append(str(exc))
    return {"round": round_number, "engine": engine, "raw_directory": str(target),
            "sampler_returncode": completed.returncode, "sampler_summary": summary, "command": command,
            **metrics, "generated_stdout_sha256": hashlib.sha256(stdout).hexdigest(),
            "generated_stdout_bytes": len(stdout), "valid": not errors, "errors": errors}


def summarize(samples):
    result = {}
    for engine in ("tensorfold-base", "tensorfold-candidate", "llama.cpp"):
        rows = [row for row in samples if row["engine"] == engine]
        rates = [row["decode"]["tokens_per_second"] for row in rows if row["valid"]]
        result[engine] = {"rounds": len(rows), "valid_rounds": sum(row["valid"] for row in rows),
                          "mean_prefill_tokens_per_second": statistics.mean(row["prefill"]["tokens_per_second"] for row in rows if row["valid"]) if rates else None,
                          "mean_decode_tokens_per_second": statistics.mean(rates) if rates else None,
                          "median_decode_tokens_per_second": statistics.median(rates) if rates else None,
                          "min_decode_tokens_per_second": min(rates) if rates else None,
                          "max_decode_tokens_per_second": max(rates) if rates else None}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    required = ("base-binary", "candidate-binary", "tensorfold-model", "llama-binary",
                "llama-model", "sampler", "output")
    for name in required:
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--prompt-file", type=Path)
    parser.add_argument("--tokens", type=int, default=192)
    parser.add_argument("--context", type=int, default=512)
    parser.add_argument("--min-prompt-tokens", type=int, default=128)
    parser.add_argument("--max-prompt-tokens", type=int, default=256)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--device", default="0")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--batch", type=int, default=32)
    parser.add_argument("--ubatch", type=int, default=32)
    parser.add_argument("--gpu-layers", type=int, default=99)
    parser.add_argument("--base-extra", type=argv_json, default=[])
    parser.add_argument("--candidate-extra", type=argv_json, default=[])
    parser.add_argument("--llama-extra", type=argv_json, default=[])
    args = parser.parse_args()
    values = (args.tokens, args.context, args.timeout, args.batch, args.ubatch,
              args.min_prompt_tokens)
    if min(values) < 1 or args.tokens >= args.context or args.min_prompt_tokens > args.max_prompt_tokens:
        parser.error("numeric limits must be positive; tokens < context; min-prompt-tokens <= max-prompt-tokens")
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=False)
    prompt_path = output / "rendered-prompt.txt"
    prompt_path.write_text(args.prompt_file.read_text() if args.prompt_file else DEFAULT_PROMPT)
    engines = ("tensorfold-base", "tensorfold-candidate", "llama.cpp")
    samples = []
    for round_number in range(1, 4):
        order = engines[round_number - 1:] + engines[:round_number - 1]
        for engine in order:
            sample = run_one(engine, round_number, args, output, prompt_path)
            samples.append(sample)
            if not sample["valid"]:
                (output / "failed.json").write_text(json.dumps(samples, indent=2))
                raise SystemExit(f"{engine} failed: {sample['errors']}")
    reference = next(row for row in samples if row["engine"] == "tensorfold-base")
    invalid_runs, input_count_differences, tensorfold_output_mismatches = [], [], []
    for row in samples:
        if not row["valid"]:
            invalid_runs.append({"round": row["round"], "engine": row["engine"], "errors": row["errors"]})
            continue
        row["prompt_tokens_match_base"] = row["prompt_tokens"] == reference["prompt_tokens"]
        row["prompt_tokens_in_requested_range"] = (
            args.min_prompt_tokens <= row["prompt_tokens"] <= args.max_prompt_tokens)
        if not row["prompt_tokens_match_base"] or not row["prompt_tokens_in_requested_range"]:
            input_count_differences.append({"round": row["round"], "engine": row["engine"],
                                            "prompt_tokens": row["prompt_tokens"],
                                            "matches_base": row["prompt_tokens_match_base"],
                                            "in_requested_range": row["prompt_tokens_in_requested_range"]})
        if row["engine"].startswith("tensorfold"):
            row["output_tokens_match_base"] = row["output_tokens"] == reference["output_tokens"]
            row["generated_stdout_match_base"] = row["generated_stdout_sha256"] == reference["generated_stdout_sha256"]
            if not row["output_tokens_match_base"] or not row["generated_stdout_match_base"]:
                tensorfold_output_mismatches.append({"round": row["round"], "engine": row["engine"],
                                                     "output_tokens": row["output_tokens"],
                                                     "output_tokens_match_base": row["output_tokens_match_base"],
                                                     "generated_stdout_match_base": row["generated_stdout_match_base"]})
    report = {"schema_version": 1, "prompt_file": str(prompt_path),
              "prompt_sha256": hashlib.sha256(prompt_path.read_bytes()).hexdigest(),
              "requested": {"max_tokens": args.tokens, "max_context": args.context,
                            "prompt_tokens_range": [args.min_prompt_tokens, args.max_prompt_tokens], "temperature": 0,
                            "seed": args.seed, "draft": "disabled (no draft argv is passed)"},
              "samples": samples, "summary": summarize(samples), "invalid_runs": invalid_runs,
              "input_count_differences": input_count_differences,
              "tensorfold_output_mismatches": tensorfold_output_mismatches,
              "comparison_passed": not (invalid_runs or input_count_differences or tensorfold_output_mismatches),
              "note": "All engines receive byte-identical raw prompt bytes (--no-chat/-no-cnv). Decode rates "
                      "retain each engine's reported denominator. Full TensorFold stdout (including thinking) is "
                      "compared only between TensorFold base and candidate; llama.cpp text is not cross-compared."}
    (output / "results.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["summary"], indent=2))
    return 0 if report["comparison_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
