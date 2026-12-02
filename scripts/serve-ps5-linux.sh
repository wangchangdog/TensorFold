#!/usr/bin/env sh
# Start vulkan_tf only on a local loopback interface.
set -eu

usage() {
    echo "Usage: $0 MODEL_PATH [PORT] [-- vulkan_tf serve options]" >&2
    exit 64
}

[ "$#" -ge 1 ] || usage
model=$1
shift
port=${PS5_API_PORT:-8080}
if [ "$#" -gt 0 ] && [ "$1" != "--" ]; then
    port=$1
    shift
fi
[ "${1:-}" != "--" ] || shift

case "$port" in
    ''|*[!0-9]*|0)
        echo "port must be an integer from 1 to 65535" >&2
        exit 64
        ;;
esac
[ "$port" -le 65535 ] || { echo "port must be an integer from 1 to 65535" >&2; exit 64; }

repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
bin=${VULKAN_TF_BIN:-"$repo/engines/vulkan_tf/zig-out/bin/vulkan_tf"}
[ -x "$bin" ] || { echo "vulkan_tf binary is not executable: $bin" >&2; exit 69; }
[ -e "$model" ] || { echo "model does not exist: $model" >&2; exit 66; }

# The CLI parses repeated flags left-to-right; reject overrides and keep forced flags last.
for arg in "$@"; do
    case "$arg" in --host|--port|--host=*|--port=*) echo "--host and --port are managed by this loopback wrapper" >&2; exit 64;; esac
done
exec "$bin" serve "$model" "$@" --host 127.0.0.1 --port "$port" \
    --name "${PS5_API_MODEL_NAME:-ps5-vulkan-tf}"
