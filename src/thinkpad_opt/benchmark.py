"""Repeatable read-only benchmark and before/after comparison helper."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Dict, Optional

from .detect import _read_text, _run, probe_system


def collect_benchmark() -> Dict[str, object]:
    """Run a quick non-destructive system benchmark and return structured metrics."""
    p = probe_system()
    pkg_temp_c: Optional[float] = None
    for z in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
        if _read_text(z / "type") == "x86_pkg_temp":
            raw = _read_text(z / "temp")
            if raw.isdigit():
                pkg_temp_c = round(int(raw) / 1000.0, 1)
            break

    fan_rpm: Optional[int] = None
    fan_txt = _read_text("/proc/acpi/ibm/fan")
    mf = re.search(r"^speed:\s+(\d+)", fan_txt, re.M)
    if mf:
        fan_rpm = int(mf.group(1))

    freqs = []
    for f in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq/scaling_cur_freq")):
        raw = _read_text(f)
        if raw.isdigit():
            freqs.append(int(raw) / 1000.0)
    avg_mhz = round(sum(freqs) / len(freqs)) if freqs else None

    sha_st_kbps: Optional[float] = None
    sha_mt_kbps: Optional[float] = None
    if shutil.which("openssl"):
        st_out = _run(["openssl", "speed", "-seconds", "3", "-evp", "sha256"], timeout=20)
        sha_st_kbps = _parse_openssl_16k(st_out)
        threads = str(os.cpu_count() or 4)
        mt_out = _run(["openssl", "speed", "-seconds", "3", "-multi", threads, "-evp", "sha256"], timeout=25)
        sha_mt_kbps = _parse_openssl_16k(mt_out)

    disk_write_mbs: Optional[float] = None
    try:
        with tempfile.NamedTemporaryFile(prefix="thinkpad_opt_bench_", delete=True) as tf:
            buf = b"\x00" * (1024 * 1024)
            t0 = time.monotonic()
            for _ in range(128):
                tf.write(buf)
            tf.flush()
            os.fdatasync(tf.fileno())
            elapsed = time.monotonic() - t0
            if elapsed > 0:
                disk_write_mbs = round(128.0 / elapsed, 1)
    except OSError:
        pass

    ping_avg_ms: Optional[float] = None
    ping_mdev_ms: Optional[float] = None
    if shutil.which("ip") and shutil.which("ping"):
        route = _run(["ip", "route"])
        mg = re.search(r"^default\s+via\s+(\S+)", route, re.M)
        if mg:
            gw = mg.group(1)
            pout = _run(["ping", "-c", "20", "-i", "0.1", gw], timeout=15)
            mp = re.search(r"=\s*[\d.]+/([\d.]+)/[\d.]+/([\d.]+)\s*ms", pout)
            if mp:
                ping_avg_ms = float(mp.group(1))
                ping_mdev_ms = float(mp.group(2))

    bat_w = p.batteries[0].power_now_w if p.batteries else None
    return {
        "timestamp": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "kernel": p.kernel_release,
        "ac_online": p.ac_online,
        "battery_power_w": bat_w,
        "boot_total_sec": p.boot_total_sec,
        "boot_userspace_sec": p.boot_userspace_sec,
        "idle_pkg_temp_c": pkg_temp_c,
        "idle_fan_rpm": fan_rpm,
        "idle_avg_mhz": avg_mhz,
        "epp": p.epp,
        "tcp_cc": p.sysctl.get("net.ipv4.tcp_congestion_control", ""),
        "zram_gib": p.zram_size_gib if p.has_zram else 0.0,
        "openssl_sha256_st_mbs": round(sha_st_kbps / 1000.0, 1) if sha_st_kbps else None,
        "openssl_sha256_mt_mbs": round(sha_mt_kbps / 1000.0, 1) if sha_mt_kbps else None,
        "disk_sync_write_mbs": disk_write_mbs,
        "wifi_ping_avg_ms": ping_avg_ms,
        "wifi_ping_mdev_ms": ping_mdev_ms,
    }


def _parse_openssl_16k(output: str) -> Optional[float]:
    for line in output.splitlines():
        if line.startswith("sha256"):
            cols = line.split()
            if len(cols) >= 7:
                val = cols[-1].rstrip("k")
                try:
                    return float(val)
                except ValueError:
                    return None
    return None


def format_benchmark(data: Dict[str, object]) -> str:
    lines = [
        f"Benchmark Report ({data.get('timestamp', '')})",
        f"  Kernel:             {data.get('kernel', '?')}",
        f"  AC online / BAT W:  {data.get('ac_online')} / {data.get('battery_power_w')} W",
        f"  Boot total/user:    {data.get('boot_total_sec')}s / {data.get('boot_userspace_sec')}s",
        f"  Idle temp/fan/MHz:  {data.get('idle_pkg_temp_c')} C / {data.get('idle_fan_rpm')} RPM / {data.get('idle_avg_mhz')} MHz",
        f"  EPP / TCP CC/ZRAM:  {data.get('epp') or '?'} / {data.get('tcp_cc') or '?'} / {data.get('zram_gib')} GiB",
        f"  SHA-256 ST / MT:    {data.get('openssl_sha256_st_mbs')} / {data.get('openssl_sha256_mt_mbs')} MB/s",
        f"  Disk fdatasync:     {data.get('disk_sync_write_mbs')} MB/s",
        f"  GW Wi-Fi ping:      {data.get('wifi_ping_avg_ms')} ms avg / {data.get('wifi_ping_mdev_ms')} ms mdev",
    ]
    return "\n".join(lines)


def compare_benchmarks(before_path: str, after_path: str) -> str:
    before = json.loads(Path(before_path).read_text(encoding="utf-8"))
    after = json.loads(Path(after_path).read_text(encoding="utf-8"))
    metrics = [
        ("boot_total_sec", "Boot total (s)"),
        ("boot_userspace_sec", "Boot userspace (s)"),
        ("idle_pkg_temp_c", "Idle CPU temp (C)"),
        ("idle_fan_rpm", "Idle fan (RPM)"),
        ("idle_avg_mhz", "Idle avg clock (MHz)"),
        ("battery_power_w", "Battery power (W)"),
        ("openssl_sha256_st_mbs", "SHA-256 ST (MB/s)"),
        ("openssl_sha256_mt_mbs", "SHA-256 MT (MB/s)"),
        ("disk_sync_write_mbs", "Disk fdatasync (MB/s)"),
        ("wifi_ping_avg_ms", "Wi-Fi ping avg (ms)"),
        ("wifi_ping_mdev_ms", "Wi-Fi jitter mdev (ms)"),
    ]
    lines = [f"{'Metric':<24} {'Before':>12} {'After':>12} {'Delta':>12}"]
    lines.append("-" * 64)
    for key, label in metrics:
        bval, aval = before.get(key), after.get(key)
        delta = ""
        if isinstance(bval, (int, float)) and isinstance(aval, (int, float)):
            diff = aval - bval
            delta = f"{diff:+.2f}"
        lines.append(f"{label:<24} {str(bval):>12} {str(aval):>12} {delta:>12}")
    return "\n".join(lines)
