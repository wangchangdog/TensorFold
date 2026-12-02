#!/usr/bin/env python3
"""Run one Linux workload with bounded, sampled memory telemetry.

Outputs are exclusive-created. This records process RSS/HWM and system/DRM
snapshots, not Vulkan per-process heap usage or an exact GPU allocation peak.
"""
import argparse
import glob
import json
import os
from pathlib import Path
import signal
import subprocess
import time


def proc_values(path):
    result = {}
    try:
        for line in Path(path).read_text().splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[1].isdigit():
                result[fields[0].rstrip(":")] = int(fields[1]) * (1024 if len(fields) > 2 and fields[2] == "kB" else 1)
    except OSError:
        pass
    return result


def snapshot(pid):
    process = proc_values(f"/proc/{pid}/status")
    memory = proc_values("/proc/meminfo")
    drm = {}
    for path in glob.glob("/sys/class/drm/card[0-9]*/device/mem_info_*"):
        try:
            drm[path] = int(Path(path).read_text().strip())
        except (OSError, ValueError):
            pass
    return {
        "process": {k: process.get(k) for k in ("VmRSS", "VmHWM", "VmSize", "VmSwap")},
        "system": {k: memory.get(k) for k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree")},
        "drm": drm,
    }


def stop(process):
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            process.wait()
            return
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="New result directory")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--interval", type=float, default=0.2)
    parser.add_argument("--min-available-mib", type=int, default=512)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command or args.timeout <= 0 or args.interval <= 0:
        parser.error("command, positive timeout and interval required")
    target = Path(args.output)
    target.mkdir(parents=True, exist_ok=False)
    baseline = snapshot(os.getpid())
    start = time.monotonic()
    peak = 0
    lowest_available = baseline["system"]["MemAvailable"]
    count = 0
    reason = None
    received_signal = None

    def request_stop(signum, _frame):
        nonlocal received_signal
        received_signal = signum

    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, request_stop)
    with (target / "stdout.log").open("xb") as out, (target / "stderr.log").open("xb") as err, (target / "memory.jsonl").open("x") as telemetry:
        process = subprocess.Popen(command, stdout=out, stderr=err, start_new_session=True)
        try:
            while process.poll() is None:
                sample = snapshot(process.pid)
                sample["elapsed_seconds"] = time.monotonic() - start
                sample["stdout_bytes"] = out.tell()
                sample["stderr_bytes"] = err.tell()
                telemetry.write(json.dumps(sample) + "\n")
                telemetry.flush()
                count += 1
                peak = max(peak, sample["process"]["VmHWM"] or 0, sample["process"]["VmRSS"] or 0)
                available = sample["system"]["MemAvailable"]
                if available is not None:
                    lowest_available = available if lowest_available is None else min(lowest_available, available)
                if received_signal is not None:
                    reason = f"signal_{received_signal}"
                elif sample["elapsed_seconds"] >= args.timeout:
                    reason = "timeout"
                elif available is not None and available < args.min_available_mib * 1024 * 1024:
                    reason = "low_system_memory"
                if reason:
                    stop(process)
                    break
                time.sleep(args.interval)
        finally:
            stop(process)
    report = {"command": command, "returncode": process.returncode, "stop_reason": reason,
              "elapsed_seconds": time.monotonic() - start, "sample_interval_seconds": args.interval,
              "sample_count": count, "observed_process_peak_bytes": peak,
              "minimum_system_available_bytes": lowest_available, "baseline": baseline,
              "final": snapshot(os.getpid()), "limitation": "Sampled VmHWM/RSS and system DRM values; not per-process Vulkan heap usage."}
    (target / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 128 + received_signal if received_signal is not None else (124 if reason else process.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
