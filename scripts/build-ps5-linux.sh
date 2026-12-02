#!/usr/bin/env bash
# Build the unmodified standalone engine for x86-64 Linux.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
zig=$(command -v "${ZIG:-zig}") || { echo "Set ZIG to the compiler named in .zig-version" >&2; exit 1; }
case "$zig" in /*) ;; *) zig="$PWD/$zig";; esac
required=$(cat "$root/.zig-version")
[[ $("$zig" version) == "$required" ]] || { echo "Zig $required required" >&2; exit 1; }
cd "$root/engines/vulkan_tf"
export ZIG_GLOBAL_CACHE_DIR="${ZIG_GLOBAL_CACHE_DIR:-$root/.context/zig-global}"
"$zig" build -Dtarget=x86_64-linux-gnu --release=fast --summary all
python3 tests/test_suite.py --unit-only
