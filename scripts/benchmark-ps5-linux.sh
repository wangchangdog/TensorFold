#!/usr/bin/env sh
# Record reproducible model-bench samples. It never uploads results or changes GPU settings.
set -eu

usage() {
    echo "Usage: $0 MODEL_PATH [--extra 'vulkan_tf model-bench options']" >&2
    exit 64
}

[ "$#" -ge 1 ] || usage
model=$1
shift
extra=${BENCHMARK_EXTRA_ARGS:-}
if [ "$#" -gt 0 ]; then
    [ "$#" -eq 2 ] && [ "$1" = "--extra" ] || usage
    extra=$2
fi

repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
bin=${VULKAN_TF_BIN:-"$repo/engines/vulkan_tf/zig-out/bin/vulkan_tf"}
out=${BENCHMARK_OUTPUT_DIR:-"$repo/benchmarks"}
lens=${BENCHMARK_PROMPT_LENS:-"128 512 1024 2048 4096"}
reps=${BENCHMARK_REPS:-3}
tokens=${BENCHMARK_TOKENS:-128}
warmup=${BENCHMARK_WARMUP:-8}
timeout_seconds=${BENCHMARK_TIMEOUT_SECONDS:-600}
llama_bin=${LLAMA_CPP_BENCH_BIN:-}
llama_model=${LLAMA_CPP_MODEL:-}

[ -x "$bin" ] || { echo "vulkan_tf binary is not executable: $bin" >&2; exit 69; }
[ -e "$model" ] || { echo "model does not exist: $model" >&2; exit 66; }
for value in "$reps" "$tokens" "$warmup" "$timeout_seconds"; do
    case "$value" in ''|0|*[!0-9]*) echo "reps, tokens, and warmup must be positive integers" >&2; exit 64;; esac
done

mkdir -p "$out/raw"
hash_file() {
    if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | awk '{print $1}'
    else printf 'unavailable'; fi
}
model_hash=$(hash_file "$model" 2>/dev/null || printf 'unavailable')
binary_hash=$(hash_file "$bin" 2>/dev/null || printf 'unavailable')
run_id=$(date -u +%Y%m%dT%H%M%SZ)_$$
manifest="$out/raw/${run_id}.tsv"
system="$out/raw/${run_id}-system.txt"
{
    uname -a 2>&1 || true
    command -v vulkaninfo >/dev/null 2>&1 && vulkaninfo --summary 2>&1 || true
    free -h 2>&1 || true
    for f in /sys/class/drm/card*/device/mem_info_vram_used /sys/class/drm/card*/device/mem_info_vram_total /sys/class/drm/card*/device/mem_info_gtt_used /sys/class/drm/card*/device/mem_info_gtt_total /sys/class/drm/card*/device/gpu_busy_percent; do
        [ -r "$f" ] && printf '%s=' "$f" && cat "$f"
    done
} >"$system"
printf 'run_id\tprompt_len\trep\texit_code\tlog\n' >"$manifest"
compare_manifest="$out/raw/${run_id}-comparisons.tsv"
printf 'engine\tprompt_len\texit_code\tlog\n' >"$compare_manifest"
failures=0
aborted=0

for len in $lens; do
    case "$len" in *[!0-9]*|'') echo "invalid prompt length: $len" >&2; exit 64;; esac
    rep=1
    while [ "$rep" -le "$reps" ]; do
        log="$out/raw/${run_id}-pp${len}-r${rep}.log"
        # Deliberate word splitting: BENCHMARK_EXTRA_ARGS is an operator-supplied argv suffix.
        # shellcheck disable=SC2086
        if command -v timeout >/dev/null 2>&1; then
            if timeout "$timeout_seconds" "$bin" model-bench "$model" --prompt-len "$len" --tokens "$tokens" --warmup "$warmup" $extra >"$log" 2>&1; then rc=0; else rc=$?; fi
        elif "$bin" model-bench "$model" --prompt-len "$len" --tokens "$tokens" --warmup "$warmup" $extra >"$log" 2>&1; then rc=0; else rc=$?; fi
        if [ "$rc" -ne 0 ]; then failures=$((failures + 1)); aborted=1; fi
        printf '%s\t%s\t%s\t%s\t%s\n' "$run_id" "$len" "$rep" "$rc" "$log" >>"$manifest"
        [ "$aborted" -eq 0 ] || break 2
        rep=$((rep + 1))
    done
done

if [ "$aborted" -eq 0 ] && [ -n "$llama_bin$llama_model" ]; then
    [ -x "$llama_bin" ] && [ -e "$llama_model" ] || { echo "LLAMA_CPP_BENCH_BIN and LLAMA_CPP_MODEL must name executable/local paths" >&2; exit 64; }
    for len in $lens; do
        log="$out/raw/${run_id}-llama-cpp-pp${len}.log"
        if command -v timeout >/dev/null 2>&1; then
            if timeout "$timeout_seconds" "$llama_bin" -m "$llama_model" -p "$len" -n "$tokens" -r "$reps" -o json >"$log" 2>&1; then rc=0; else rc=$?; fi
        elif "$llama_bin" -m "$llama_model" -p "$len" -n "$tokens" -r "$reps" -o json >"$log" 2>&1; then rc=0; else rc=$?; fi
        printf 'llama.cpp\t%s\t%s\t%s\n' "$len" "$rc" "$log" >>"$compare_manifest"
        if [ "$rc" -ne 0 ]; then failures=$((failures + 1)); aborted=1; break; fi
    done
fi

lock="$out/.results.lock"
tries=0
while ! mkdir "$lock" 2>/dev/null; do
    tries=$((tries + 1))
    [ "$tries" -lt 60 ] || { echo "timed out waiting for results lock: $lock" >&2; exit 75; }
    sleep 1
done
trap 'rmdir "$lock"' EXIT HUP INT TERM
python3 - "$manifest" "$compare_manifest" "$out/results.json" "$out/results.csv" "$system" "$bin" "$model" "$model_hash" "$binary_hash" "$extra" "$tokens" "$warmup" "$aborted" <<'PY'
import csv, json, os, re, sys
from datetime import datetime, timezone

manifest, compare_manifest, json_path, csv_path, system_path, binary, model, model_hash, binary_hash, extra, tokens, warmup, aborted = sys.argv[1:]
patterns = {
    "load_ms": re.compile(r"loaded in ([0-9.]+) ms"),
    "prefill": re.compile(r"Prefill\s*:\s*(\d+) tok in ([0-9.]+) ms \(([0-9.]+) tok/s\)"),
    "decode": re.compile(r"(?:Decode|SpecDec)\s*:\s*(\d+) tok in ([0-9.]+) ms \(([0-9.]+) tok/s"),
    "device": re.compile(r"Device\s*:\s*(.+)"),
    "weights": re.compile(r"Weights\s*:\s*([0-9.]+) MiB(?: \(([^)]*)\))? loaded in ([0-9.]+) ms"),
}
samples = []
comparisons = []
if __import__('os').path.exists(json_path):
    try:
        previous = json.load(open(json_path, encoding="utf-8"))
        samples.extend(previous.get("samples", []))
        comparisons.extend(previous.get("comparisons", []))
    except (OSError, ValueError, TypeError) as exc:
        raise SystemExit(f"refusing to overwrite unreadable results JSON: {exc}")
with open(manifest, newline="", encoding="utf-8") as f:
    for row in csv.DictReader(f, delimiter="\t"):
        text = open(row["log"], encoding="utf-8", errors="replace").read()
        item = {"run_id": row["run_id"], "prompt_len": int(row["prompt_len"]), "rep": int(row["rep"]),
                "exit_code": int(row["exit_code"]), "raw_log": row["log"], "model": model,
                "model_sha256": model_hash, "binary": binary, "binary_sha256": binary_hash,
                "extra_argv": extra.split(), "warmup": int(warmup), "tokens_requested": int(tokens)}
        for name, rx in patterns.items():
            match = rx.search(text)
            if not match: continue
            if name in ("prefill", "decode"):
                item[name] = {"tokens": int(match.group(1)), "ms": float(match.group(2)), "tokens_per_second": float(match.group(3))}
            elif name == "weights":
                detail = match.group(2) or ""
                item[name] = {"mib": float(match.group(1)), "detail": detail, "load_ms": float(match.group(3))}
                zero_copy = re.search(r"([0-9.]+) MiB zero-copy", detail)
                if zero_copy: item[name]["zero_copy_mib"] = float(zero_copy.group(1))
            elif name == "device": item[name] = match.group(1).strip()
            else: item[name] = float(match.group(1))
        renderer = item.get("device", "").lower()
        if "lavapipe" in renderer or "llvmpipe" in renderer:
            item["status"] = "invalid_renderer"
        else:
            item["status"] = "ok" if item["exit_code"] == 0 and "prefill" in item and "decode" in item else "incomplete"
        samples.append(item)
receipt = {"schema_version": 1, "created_at": datetime.now(timezone.utc).isoformat(),
           "engine": "TensorFold vulkan_tf", "system_snapshot": system_path,
           "samples": samples, "run_aborted": bool(int(aborted)),
           "comparisons": comparisons + list(csv.DictReader(open(compare_manifest, newline="", encoding="utf-8"), delimiter="\t")),
           "note": "Measured samples only. Incomplete parsing is retained and does not by itself fail the collector. A command failure stops later trials to protect a GPU that may be hung or out of memory."}
json_tmp = f"{json_path}.tmp.{os.getpid()}"
csv_tmp = f"{csv_path}.tmp.{os.getpid()}"
with open(json_tmp, "w", encoding="utf-8") as f: json.dump(receipt, f, ensure_ascii=False, indent=2); f.write("\n")
with open(csv_tmp, "w", newline="", encoding="utf-8") as f:
    fields = ["run_id", "model", "model_sha256", "binary", "binary_sha256", "extra_argv", "warmup", "prompt_len", "rep", "status", "exit_code", "load_ms", "weights_mib", "prefill_tokens_per_second", "decode_tokens_per_second", "raw_log"]
    writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader()
    for s in samples:
        writer.writerow({"run_id": s["run_id"], "model": s.get("model", ""), "model_sha256": s.get("model_sha256", ""), "binary": s.get("binary", ""), "binary_sha256": s.get("binary_sha256", ""), "extra_argv": " ".join(s.get("extra_argv", [])), "warmup": s.get("warmup", ""), "prompt_len": s["prompt_len"], "rep": s["rep"], "status": s["status"], "exit_code": s["exit_code"], "load_ms": s.get("weights", {}).get("load_ms", ""), "weights_mib": s.get("weights", {}).get("mib", ""), "prefill_tokens_per_second": s.get("prefill", {}).get("tokens_per_second", ""), "decode_tokens_per_second": s.get("decode", {}).get("tokens_per_second", ""), "raw_log": s["raw_log"]})
os.replace(json_tmp, json_path)
os.replace(csv_tmp, csv_path)
PY

echo "Wrote $out/results.json, $out/results.csv, and raw logs under $out/raw" >&2
[ "$failures" -eq 0 ] || exit 1
