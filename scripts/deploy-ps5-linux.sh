#!/usr/bin/env bash
# Stage a versioned standalone bundle under the remote Linux user's home.
set -euo pipefail
[[ $# == 2 ]] || { echo "Usage: $0 SSH_CONFIG HOST_ALIAS" >&2; exit 2; }
config=$1
host=$2
[[ $host =~ ^[[:alnum:]][[:alnum:]._-]*$ && -r $config ]] || exit 2
case "$config" in /*) ;; *) config="$PWD/$config";; esac
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"
files=(engines/vulkan_tf/zig-out/bin/vulkan_tf engines/vulkan_tf/zig-out/lib/libvulkantf.so scripts/{probe,benchmark,serve}-ps5-linux.sh scripts/measure-ps5-run.py)
for f in "${files[@]}"; do [[ -r $f ]] || { echo "Missing $f" >&2; exit 1; }; done
target=(ssh -F "$config" -o BatchMode=yes -o StrictHostKeyChecking=yes "$host")
# An empty, private directory avoids replacing an installation in use.
remote=$("${target[@]}" 'set -eu; test "$(uname -sm)" = "Linux x86_64"; umask 077; mkdir -p "$HOME/tensorfold-runs"; cd "$HOME"; mktemp -d tensorfold-runs/run-XXXXXXXX')
[[ $remote =~ ^tensorfold-runs/run-[[:alnum:]]+$ ]] || exit 1
echo "Staging in ~/$remote" >&2
COPYFILE_DISABLE=1 tar -cf - "${files[@]}" | "${target[@]}" "cd \"\$HOME/$remote\" && tar -xf -"
shasum -a 256 "${files[@]}" | "${target[@]}" "cd \"\$HOME/$remote\" && sha256sum -c - && engines/vulkan_tf/zig-out/bin/vulkan_tf --version"
echo "Verified ~/$remote"
