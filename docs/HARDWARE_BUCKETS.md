# Hardware Buckets Guide — "Do This, Watch Out For That"

Different ThinkPad and laptop generations behave very differently under Linux. `thinkpad-opt audit` automatically classifies your machine into five buckets and turns on safety guards accordingly. Use this guide to understand what to apply and what to watch out for on your specific hardware.

---

## 1. Intel Gen 6–10 ThinkPads (`intel-legacy` — no ACPI `platform_profile`)
**Examples:** X1 Yoga Gen 2/3/4, X1 Carbon Gen 5/6/7, T470/T480/T490, X270/X280/X390

- **Do this:**
  - Switch to **TLP** (removing/masking `power-profiles-daemon`) + add the NetworkManager `wifi.powersave = 1` drop-in so TLP manages Wi-Fi power saving cleanly.
  - Keep `thermald` active in adaptive mode.
  - Install `intel-media-va-driver-non-free` and disable **AV1** in Firefox/Moonlight (UHD 520/620/630 do **not** have hardware AV1 decode).
  - Add `zram0` (`zstd`, 50% RAM) and tune `vm.*` + `tcp_bbr`.
- **Watch out for:**
  - Do **not** blindly force `i915.enable_psr=1` (can cause screen flicker/micro-stutter on some ThinkPad panels) or `pcie_aspm=force` (can cause NVMe/Wi-Fi/Thunderbolt suspend bugs).
  - Make sure your USB fingerprint reader (e.g., Synaptics `06cb:009a`, Validity `138a:*`) is in TLP's `USB_DENYLIST` — `thinkpad-opt` detects and adds it automatically.

---

## 2. Intel Gen 11+ Modern ThinkPads (`intel-modern` — has ACPI `platform_profile`)
**Examples:** X1 Carbon Gen 9+, X1 Yoga Gen 6+, T14 Gen 2+ (Intel)

- **Do this:**
  - Decide between **TLP** (best granular USB/PCIe/battery threshold control) and **`power-profiles-daemon`** (best native tray switching, since `platform_profile` actually works on these models).
  - **Keep AV1 ENABLED** if `vainfo` reports `VAProfileAV1` (Iris Xe / Arc decode AV1 in hardware). `thinkpad-opt` checks `vainfo` automatically.
- **Watch out for:**
  - Check `/sys/power/mem_sleep`: many modern ThinkPads only offer **`s2idle`** (Modern Standby) rather than `deep` (S3). Check overnight battery drain after changing USB or PCIe runtime PM settings.

---

## 3. AMD Ryzen ThinkPads (`amd`)
**Examples:** T14/T14s (AMD), X13 (AMD), P14s (AMD), L14 (AMD)

- **Do this:**
  - Verify `amd_pstate` scaling driver on newer kernels (Ubuntu/Mint HWE kernels often help newer Ryzen generations).
  - Keep **AV1 enabled** on RDNA2/RDNA3+ iGPUs where `vainfo` reports `VAProfileAV1`.
  - Use `zram0` (`zstd`), `journald` cap, old kernel pruning, `noatime`, and the NM Wi-Fi handoff fix if using TLP.
- **Watch out for:**
  - **`thermald` is Intel-only** — `thinkpad-opt` skips it automatically on AMD.
  - **`s2idle` quirks:** Always test suspend/resume and overnight battery drain after switching to TLP.

---

## 4. Dual-GPU / Hybrid Optimus Laptops (`dual-gpu`)
**Examples:** ThinkPad P1, P52/P53/P15, X1 Extreme, Intel+NVIDIA laptops

- **Do this:**
  - **Keep `switcheroo-control.service` enabled** (`thinkpad-opt` protects it automatically when 2+ GPUs are detected).
  - Stick to safe universal wins first: `zram0`, `sysctl`, `noatime`, `journald` cap, old kernel pruning.
- **Watch out for:**
  - Do **not** blindly override NVIDIA runtime PM or force `intel-media-va-driver-non-free` / disabling AV1 without confirming which GPU handles video decode on your setup.
  - Check PRIME render-offload / `nvidia-powerd` behavior before applying aggressive TLP PCIe tuning.

---

## 5. Encrypted LUKS / LVM / RAID Installs (`luks-lvm-raid`)
- **Do this:**
  - **Keep `lvm2-monitor.service`, `lvm2-lvmpolld.socket`, and `dm-event.socket` enabled** (`thinkpad-opt` protects them automatically when `lsblk` or `/proc/mdstat` reports `crypt`, `LVM`, or `RAID`).
  - If you have **NFS / CIFS / `_netdev`** mounts in `/etc/fstab`, **keep `NetworkManager-wait-online.service` enabled** (`thinkpad-opt` protects it automatically).
- **Watch out for:**
  - Periodic SSD TRIM (`fstrim.timer`) on LUKS reveals which blocks are free vs occupied — acceptable for most laptops, worth knowing if strict metadata privacy matters.

---

## 6. Desktop Environments (`cinnamon-x11` vs `wayland`)
- **Cinnamon on X11:** Enabling `org.cinnamon.muffin unredirect-fullscreen-windows = true` reduces compositor latency/wakeups in fullscreen games and Moonlight (if you notice a brief flash when exiting fullscreen, revert with `gsettings set org.cinnamon.muffin unredirect-fullscreen-windows false`).
- **Wayland (GNOME / KDE / newer sessions):** Cinnamon X11 tweaks are skipped automatically; verify browser hardware decode using Wayland-native Ozone/DMABUF flags if needed.
