#!/usr/bin/env sh
set -eu
repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
model="$tmp/model.gguf"
bin="$tmp/vulkan_tf"
: >"$model"
cat >"$bin" <<'EOF'
#!/usr/bin/env sh
case "$1" in
  model-bench)
    if [ "${BENCH_FIX_FAIL:-}" = 1 ]; then echo 'fixture failure' >&2; exit 7; fi
    if [ "${BENCH_FIX_INCOMPLETE:-}" = 1 ]; then echo 'Device   : fixture GPU'; exit 0; fi
    if [ "${BENCH_FIX_LAVAPIPE:-}" = 1 ]; then echo 'Device   : lavapipe (LLVM 1.0)'; echo 'Prefill  : 128 tok in 16.00 ms (8000.0 tok/s)'; echo 'Decode   : 128 tok in 64.00 ms (2000.0 tok/s)'; exit 0; fi
    if [ "${BENCH_FIX_INKLING:-}" = 1 ]; then echo 'Device   : fixture GPU (arch=inkling2_loop, dspark=true)'; echo 'Weights  : 15.0 MiB (10.0 MiB target + 5.0 MiB dspark) loaded in 12 ms'; echo 'Prefill  : 128 tok in 16.00 ms (8000.0 tok/s)'; echo 'Decode   : 128 tok in 64.00 ms (2000.0 tok/s, 0.50 ms/tok, avg_accept=2.00, accept_rate=75.0%, draft_depth=7, steps=64, last_tok=1)'; exit 0; fi
    echo 'Device   : fixture GPU'; echo 'Weights  : 10.0 MiB (2.0 MiB zero-copy) loaded in 12 ms'; echo 'Prefill  : 128 tok in 16.00 ms (8000.0 tok/s)'; echo 'Decode   : 128 tok in 64.00 ms (2000.0 tok/s, 0.50 ms/tok, last_tok=1)'
    ;;
  serve) [ "$3" = "--host" ] && [ "$4" = "127.0.0.1" ] || exit 9;;
  *) exit 8;;
esac
EOF
chmod +x "$bin"
BENCHMARK_OUTPUT_DIR="$tmp/out" BENCHMARK_PROMPT_LENS=128 BENCHMARK_REPS=1 VULKAN_TF_BIN="$bin" "$repo/scripts/benchmark-ps5-linux.sh" "$model"
python3 - "$tmp/out/results.json" <<'PY'
import json, sys
r=json.load(open(sys.argv[1]))
assert r['samples'][0]['status'] == 'ok'
assert r['samples'][0]['decode']['tokens_per_second'] == 2000.0
assert r['samples'][0]['model_sha256']
assert r['samples'][0]['binary_sha256']
PY
model2="$tmp/model2.gguf"; printf second >"$model2"
BENCHMARK_OUTPUT_DIR="$tmp/out" BENCHMARK_PROMPT_LENS=128 BENCHMARK_REPS=1 BENCHMARK_WARMUP=9 VULKAN_TF_BIN="$bin" "$repo/scripts/benchmark-ps5-linux.sh" "$model2" --extra '--dspark fixture'
python3 - "$tmp/out/results.json" <<'PY'
import json, sys
r=json.load(open(sys.argv[1]))['samples']
assert len(r) == 2 and r[0]['model'] != r[1]['model']
assert r[1]['warmup'] == 9 and r[1]['extra_argv'] == ['--dspark', 'fixture']
PY
(BENCHMARK_OUTPUT_DIR="$tmp/concurrent" BENCHMARK_PROMPT_LENS=128 BENCHMARK_REPS=1 VULKAN_TF_BIN="$bin" "$repo/scripts/benchmark-ps5-linux.sh" "$model") & p1=$!
(BENCHMARK_OUTPUT_DIR="$tmp/concurrent" BENCHMARK_PROMPT_LENS=128 BENCHMARK_REPS=1 VULKAN_TF_BIN="$bin" "$repo/scripts/benchmark-ps5-linux.sh" "$model2") & p2=$!
wait "$p1"; wait "$p2"
python3 - "$tmp/concurrent/results.json" <<'PY'
import json, sys
assert len(json.load(open(sys.argv[1]))['samples']) == 2
PY
if VULKAN_TF_BIN="$bin" "$repo/scripts/benchmark-ps5-linux.sh" "$tmp/missing" >/dev/null 2>&1; then exit 1; fi
if BENCH_FIX_FAIL=1 BENCHMARK_OUTPUT_DIR="$tmp/fail" BENCHMARK_PROMPT_LENS=128 BENCHMARK_REPS=1 VULKAN_TF_BIN="$bin" "$repo/scripts/benchmark-ps5-linux.sh" "$model"; then exit 1; fi
python3 - "$tmp/fail/results.json" <<'PY'
import json, sys
assert json.load(open(sys.argv[1]))['samples'][0]['status'] == 'incomplete'
PY
BENCH_FIX_INCOMPLETE=1 BENCHMARK_OUTPUT_DIR="$tmp/incomplete" BENCHMARK_PROMPT_LENS=128 BENCHMARK_REPS=1 VULKAN_TF_BIN="$bin" "$repo/scripts/benchmark-ps5-linux.sh" "$model"
python3 - "$tmp/incomplete/results.json" <<'PY'
import json, sys
assert json.load(open(sys.argv[1]))['samples'][0]['status'] == 'incomplete'
PY
BENCH_FIX_LAVAPIPE=1 BENCHMARK_OUTPUT_DIR="$tmp/lavapipe" BENCHMARK_PROMPT_LENS=128 BENCHMARK_REPS=1 VULKAN_TF_BIN="$bin" "$repo/scripts/benchmark-ps5-linux.sh" "$model"
python3 - "$tmp/lavapipe/results.json" <<'PY'
import json, sys
assert json.load(open(sys.argv[1]))['samples'][0]['status'] == 'invalid_renderer'
PY
BENCH_FIX_INKLING=1 BENCHMARK_OUTPUT_DIR="$tmp/inkling" BENCHMARK_PROMPT_LENS=128 BENCHMARK_REPS=1 VULKAN_TF_BIN="$bin" "$repo/scripts/benchmark-ps5-linux.sh" "$model"
python3 - "$tmp/inkling/results.json" <<'PY'
import json, sys
s=json.load(open(sys.argv[1]))['samples'][0]
assert s['weights']['mib'] == 15.0 and 'zero_copy_mib' not in s['weights']
assert 'target + 5.0 MiB dspark' in s['weights']['detail']
PY
mkdir "$tmp/broken-out"; printf '{broken' >"$tmp/broken-out/results.json"
if BENCHMARK_OUTPUT_DIR="$tmp/broken-out" BENCHMARK_PROMPT_LENS=128 BENCHMARK_REPS=1 VULKAN_TF_BIN="$bin" "$repo/scripts/benchmark-ps5-linux.sh" "$model"; then exit 1; fi
test "$(cat "$tmp/broken-out/results.json")" = '{broken'
VULKAN_TF_BIN="$bin" "$repo/scripts/serve-ps5-linux.sh" "$model" 60000
if VULKAN_TF_BIN="$bin" "$repo/scripts/serve-ps5-linux.sh" "$model" 0.0.0.0 >/dev/null 2>&1; then exit 1; fi
if VULKAN_TF_BIN="$bin" "$repo/scripts/serve-ps5-linux.sh" "$model" 8081 -- --host 0.0.0.0 >/dev/null 2>&1; then exit 1; fi
