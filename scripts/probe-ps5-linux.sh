#!/bin/sh
# Read-only PS5 Linux inventory. It changes only the caller-selected output directory.
set -u

if [ "$#" -ne 1 ]; then
  echo "usage: $0 OUTPUT_DIR" >&2
  exit 2
fi

out=$1
umask 077
# mkdir without -p is the output-path reservation: a concurrent probe cannot
# silently share or overwrite this directory.
if ! mkdir "$out"; then
  echo "cannot create a new output directory: $out" >&2
  exit 2
fi

summary="$out/summary.env"
: > "$summary"
put() { printf '%s=%s\n' "$1" "$2" >> "$summary"; }
run() {
  name=$1
  shift
  "$@" > "$out/$name.txt" 2>&1
  rc=$?
  put "${name}_exit" "$rc"
}
first() { sed -n '1p' "$1" 2>/dev/null | tr '\n' ' '; }
discover() {
  name=$1
  shift
  "$@" > "$out/$name.txt" 2>&1
  rc=$?
  put "${name}_exit" "$rc"
  if [ "$rc" -eq 0 ]; then
    if [ -s "$out/$name.txt" ]; then put "${name}_status" found; else put "${name}_status" none_found; fi
  else
    put "${name}_status" unknown
  fi
}

put probe_schema 1
put collected_utc "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
put hostname "$(hostname 2>/dev/null || printf unavailable)"
run uname uname -a
run os_release cat /etc/os-release
run cmdline cat /proc/cmdline
run lscpu lscpu
run lspci lspci -nnk
run free free -h
run swapon swapon --show --bytes
run df df -h
run df_bytes df -B1
run proc_meminfo cat /proc/meminfo
run mounts cat /proc/mounts
run zig_version zig version
run git_version git --version
run python_version python3 --version
run glibc_version getconf GNU_LIBC_VERSION
run mesa_pkgconfig pkg-config --modversion mesa
run glxinfo_renderer glxinfo -B
run vulkaninfo_summary vulkaninfo --summary
# Do not pass --json: some vulkaninfo versions create a JSON file in cwd.
# The complete text is saved under OUT_DIR and may contain memory-budget values.
run vulkaninfo vulkaninfo

drm_root=${PS5_PROBE_DRM_ROOT:-/sys/class/drm}
amd_drm_state=unknown
drm_seen=no
for card in "$drm_root"/card[0-9]*; do
  [ -e "$card/device" ] || continue
  drm_seen=yes
  base=$(basename "$card")
  d="$out/$base"
  mkdir -p "$d"
  for f in vendor device subsystem_vendor subsystem_device uevent mem_info_vram_total mem_info_vram_used mem_info_vis_vram_total mem_info_vis_vram_used mem_info_gtt_total mem_info_gtt_used; do
    [ -r "$card/device/$f" ] && cat "$card/device/$f" > "$d/$f" 2>/dev/null || true
  done
  [ -r "$card/device/driver/module/version" ] && cat "$card/device/driver/module/version" > "$d/driver_version" 2>/dev/null || true
  if [ -r "$card/device/vendor" ]; then
    vendor=$(cat "$card/device/vendor" 2>/dev/null || true)
    if [ "$vendor" = 0x1002 ]; then amd_drm_state=yes; fi
  fi
done

if [ "$drm_seen" = yes ] && [ "$amd_drm_state" = unknown ]; then amd_drm_state=no; fi
put amd_drm_device "$amd_drm_state"

if [ "$(sed -n 's/^vulkaninfo_exit=//p' "$summary")" = 0 ]; then
  # Preserve device/heap identity: current vulkaninfo prints bare budget/usage
  # fields inside memoryHeaps, rather than heapBudget/heapUsage labels.
  awk '
    /^GPU[0-9]+:/ || /^[[:space:]]*deviceName[[:space:]]*=/ { print }
    /VK_EXT_memory_budget|heapBudget|heapUsage|heap budget|heap usage/ { print }
    /^VkPhysicalDeviceMemoryProperties:/ { memory = 1 }
    /^memoryTypes:/ { memory = 0 }
    memory { print }
  ' "$out/vulkaninfo.txt" > "$out/vulkan_heap_budget_usage.txt"
  if grep -q 'VK_EXT_memory_budget' "$out/vulkaninfo.txt" 2>/dev/null; then
    put vk_ext_memory_budget advertised
    if grep -Eqi 'heapBudget|heap budget|^[[:space:]]*budget[[:space:]]*=' "$out/vulkan_heap_budget_usage.txt" && grep -Eqi 'heapUsage|heap usage|^[[:space:]]*usage[[:space:]]*=' "$out/vulkan_heap_budget_usage.txt"; then
      put heap_budget_usage captured_in_vulkaninfo_text
    else
      put heap_budget_usage requires_vulkan_api_query
    fi
  else
    put vk_ext_memory_budget not_advertised
    put heap_budget_usage not_available
  fi
else
  put vk_ext_memory_budget unknown
  put heap_budget_usage unknown
fi

if [ -n "${HOME:-}" ]; then
  discover model_candidates sh -c 'for root do [ -d "$root" ] || continue; find "$root" -maxdepth 4 -type f \( -iname "*.gguf" -o -iname "*.safetensors" -o -iname "*.tffpw" \) -print 2>/dev/null; done' sh "$HOME/models" "$HOME/.cache" /opt/models /mnt /media
  discover llama_cpp_paths sh -c 'for root do [ -d "$root" ] || continue; find "$root" -maxdepth 5 -type f -perm -100 \( -name llama-cli -o -name main -o -name llama-server \) -print 2>/dev/null; done' sh "$HOME" /opt /usr/local
else
  put model_candidates_status unknown
  put llama_cpp_paths_status unknown
fi
put vulkaninfo_summary_first_line "$(first "$out/vulkaninfo_summary.txt")"
put note 'No packages, settings, GPU workloads, or model files were changed.'
echo "wrote $out"
