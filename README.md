# thinkpad-mint-optimizer (`thinkpad-opt`)

[![CI](https://github.com/dgbcoding/thinkpad-mint-optimizer/actions/workflows/test.yml/badge.svg)](https://github.com/dgbcoding/thinkpad-mint-optimizer/actions/workflows/test.yml)

A transparent, **zero-dependency** Python 3 CLI that **audits, benchmarks, safely optimizes (opt-in), and rolls back** Linux Mint / Ubuntu laptops — built with ThinkPad-specific hardware detection and safety guards.

> **Philosophy & Disclaimer:** There are no blind "magic tweak" scripts here. Every laptop family has different quirks (dual GPUs, LUKS/LVM, `s2idle` vs `deep` sleep, hardware AV1 decode, fingerprint readers). `thinkpad-opt` **always audits read-only first**, **dry-runs by default**, **auto-guards risky configurations**, and **generates a rollback script** for every apply run. Always review the dry-run plan and keep a Timeshift snapshot before modifying system files.

---

## Why This Exists
Out of the box, Linux Mint on many ThinkPads leaves noticeable performance, thermal, and battery life on the table:
- `power-profiles-daemon` often provides only basic EPP toggling on older ThinkPads lacking ACPI `platform_profile` — sometimes leaving EPP stuck at `performance` (high idle heat and constant fan noise).
- Ubuntu/Mint's `/etc/NetworkManager/conf.d/default-wifi-powersave-on.conf` (`wifi.powersave = 3`) overrides TLP's AC Wi-Fi power-save setting at boot, increasing LAN latency jitter for game streaming (e.g., Moonlight).
- No `zram` compressed swap by default, accumulated old kernels, uncapped `systemd-journald` logs, live-USB leftover services (`casper-md5check`), and free Intel VA-API drivers that omit full media entrypoints.
- Web browsers and Moonlight attempting software AV1 decoding on pre-AV1 iGPUs (Intel Gen 6–10), burning CPU and battery.

### Real-World Reference Result (ThinkPad X1 Yoga Gen 3, i7-8650U, Linux Mint 22.3)

| Metric | Stock Mint 22.3 | After `thinkpad-opt` | Change |
|---|---:|---:|---|
| **Idle CPU package temp** | 78.0 °C | **61.0 °C** | **−17.0 °C cooler** |
| **Idle fan speed** | 4,473 RPM | **0 RPM** | **Silent at idle** |
| **Boot time (`systemd-analyze`)** | 31.531s | **23.693s** | **−25% total (−52% userspace)** |
| **OpenSSL SHA-256 (16 KiB)** | 435 / 1,395 MB/s | **445 / 1,456 MB/s** | **+2.2% ST / +4.4% MT** |
| **LAN GW ping jitter (`mdev`, AC)** | 0.411 ms | **0.206 ms** | **−50% jitter** |
| **Disk reclaimed** | 16 kernels, 519M logs | **2 kernels, 67M logs** | **~4.4 GB freed** |
| **VA-API (`iHD` non-free)** | 15 entrypoints | **32 entrypoints** | Full HW media paths |

*(Your results will vary by model, workload, and hardware bucket — always run `benchmark` before and after.)*

---

## Requirements
- Python **3.10+** (standard library only — **no `pip install` needed**)
- Linux Mint / Ubuntu / Debian-based distro (`systemd`)
- Optional recommended system tools for richer audits: `vainfo`, `pciutils` (`lspci`), `usbutils` (`lsusb`), `iw`, `openssl`, `timeshift`

## Quick Start

```bash
chmod +x ./thinkpad-opt

# 1. Read-only audit: see your hardware buckets, watch-outs, and scorecard
./thinkpad-opt audit

# 1b. Print a privacy-safe Markdown report for GitHub Issues / forums
./thinkpad-opt report

# 2. Optional: capture a baseline benchmark (JSON)
./thinkpad-opt benchmark --output before.json

# 3. Preview exact changes (SAFE dry-run by default — modifies nothing)
./thinkpad-opt apply --profile lap-battery

# 4. Interactive or selective apply (creates backups + Timeshift snapshot + rollback.sh)
sudo ./thinkpad-opt apply --profile lap-battery --interactive --execute

# Optional ThinkPad battery charge threshold (e.g., 75% start / 85% stop)
sudo ./thinkpad-opt apply --only power_tlp_and_nm_wifi --charge-thresholds 75:85 --execute

# 5. Re-benchmark and compare
./thinkpad-opt benchmark --output after.json
./thinkpad-opt benchmark --compare before.json after.json

# 6. Preview or run rollback
./thinkpad-opt rollback
sudo ./thinkpad-opt rollback --execute
```

## Available Profiles
- **`lap-battery`** *(default)*: Cool/quiet lap use — `EPP=balance_power`, `max_perf_pct=75%`, `powersupersave` ASPM on battery, audio/Wi-Fi power save on battery.
- **`balanced`**: Slightly higher battery ceiling (`max_perf_pct=85%`, default ASPM).
- **`streaming-gaming`**: Prioritizes responsiveness (`EPP=performance` on AC, `balance_performance` on battery, `max_perf_pct=100%`).

## Privacy-First Design
- **Zero telemetry** and zero unexpected network calls (`audit` and `report` are strictly local and read-only).
- **`audit --json` and `report` redact personal identifiers by default** (usernames, home paths, Firefox profile IDs, disk UUIDs, Moonlight paths).
- **Local backup directories use mode `0700`** (owner-only). See [PRIVACY.md](PRIVACY.md) for full details and what to avoid attaching to public issues.

## Documentation
- [docs/HARDWARE_BUCKETS.md](docs/HARDWARE_BUCKETS.md) — **"Which bucket is my laptop in?"** (do this / watch out for that for Intel legacy, Intel modern, AMD Ryzen, dual-GPU Optimus, LUKS/LVM/RAID, and Wayland vs X11)
- [docs/SAFETY_AND_ROLLBACK.md](docs/SAFETY_AND_ROLLBACK.md) — Safety guards, dry-run workflow, `findmnt --verify`, Timeshift, and rollback instructions
- [PRIVACY.md](PRIVACY.md) — Zero telemetry, default redaction, and safe issue reporting

## License
[MIT](LICENSE)
