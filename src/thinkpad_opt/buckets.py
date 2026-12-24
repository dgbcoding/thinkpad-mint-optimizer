"""Hardware bucket classification, safety guards, and tailored watch-outs."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

from .detect import HardwareProfile


@dataclass
class BucketReport:
    cpu_bucket: str
    gpu_bucket: str
    storage_bucket: str
    desktop_bucket: str
    chassis_bucket: str
    recommended_paths: List[str] = field(default_factory=list)
    watch_outs: List[str] = field(default_factory=list)
    guards: Dict[str, object] = field(default_factory=dict)


def classify_buckets(profile: HardwareProfile) -> BucketReport:
    """Classify the machine into safe hardware buckets with explicit disclaimers."""
    # CPU / Power bucket
    if profile.cpu_vendor == "GenuineIntel":
        if profile.platform_profile_available:
            cpu_bucket = "intel-modern"
        else:
            cpu_bucket = "intel-legacy"
    elif profile.cpu_vendor == "AuthenticAMD":
        cpu_bucket = "amd"
    else:
        cpu_bucket = "other"

    # GPU / Media bucket
    if profile.is_dual_gpu:
        gpu_bucket = "dual-gpu"
    elif len(profile.gpus) == 1 and profile.media.vainfo_available:
        gpu_bucket = "single-igpu-av1" if profile.media.has_av1_decode else "single-igpu-pre-av1"
    else:
        gpu_bucket = "unknown-gpu"

    # Storage bucket
    if profile.storage.has_luks or profile.storage.has_lvm or profile.storage.has_raid:
        storage_bucket = "luks-lvm-raid"
    else:
        storage_bucket = "plain-filesystem"

    # Desktop bucket
    desk_low = profile.desktop.current_desktop.lower()
    sess_low = profile.desktop.session_type.lower()
    if sess_low == "wayland":
        desktop_bucket = "wayland"
    elif "cinnamon" in desk_low and (sess_low == "x11" or not sess_low):
        desktop_bucket = "cinnamon-x11"
    else:
        desktop_bucket = "other-x11"

    # Chassis bucket
    if profile.is_thinkpad:
        chassis_bucket = "thinkpad"
    elif profile.is_laptop:
        chassis_bucket = "generic-laptop"
    else:
        chassis_bucket = "desktop"

    rec: List[str] = []
    warn: List[str] = []

    # Tailored CPU/Power guidance
    if cpu_bucket == "intel-legacy":
        rec.append("Intel without ACPI platform_profile: TLP gives substantially better lap battery life than power-profiles-daemon alone.")
        rec.append("Keep thermald enabled in adaptive mode for safe 15W/ultrabook thermal control.")
        warn.append("Do NOT force i915 PSR (enable_psr=1) or pcie_aspm=force blindly — older Intel ThinkPads can suffer panel flicker or suspend glitches.")
    elif cpu_bucket == "intel-modern":
        rec.append("Modern Intel with ACPI platform_profile: both TLP and power-profiles-daemon work well; choose TLP for granular battery/USB tuning or PPD for desktop tray switching.")
        if "s2idle" in profile.mem_sleep and "[deep]" not in profile.mem_sleep:
            warn.append("Modern s2idle-only suspend detected — check overnight sleep drain after any USB/PCIe power-saving tweaks.")
    elif cpu_bucket == "amd":
        rec.append("AMD Ryzen detected: thermald is skipped automatically (Intel-only); check amd_pstate=active support in newer kernels.")
        if "s2idle" in profile.mem_sleep:
            warn.append("AMD s2idle sleep is sensitive to kernel/BIOS versions — test suspend/resume after changing power settings.")

    # Tailored GPU/Media guidance
    if gpu_bucket == "dual-gpu":
        rec.append("Dual-GPU / hybrid graphics detected: switcheroo-control is PROTECTED and will NOT be disabled.")
        warn.append("Hybrid Intel+NVIDIA laptops need GPU-specific PRIME/runtime-PM verification before aggressive TLP PCIe tuning.")
    elif gpu_bucket == "single-igpu-pre-av1":
        rec.append("Pre-AV1 iGPU detected (no VAProfileAV1): disable AV1 in Firefox/Moonlight so video uses cool hardware VP9/HEVC/H.264 instead of CPU software decode.")
    elif gpu_bucket == "single-igpu-av1":
        rec.append("Hardware AV1 decode detected: AV1 stays ENABLED in Firefox and Moonlight.")
    else:
        warn.append("vainfo did not report VA-API capabilities — AV1 will NOT be disabled automatically.")

    # Tailored Storage guidance
    if storage_bucket == "luks-lvm-raid":
        rec.append("LUKS/LVM/RAID detected: lvm2-monitor, lvm2-lvmpolld.socket, and dm-event.socket are PROTECTED and will NOT be disabled.")
        warn.append("Verify discard/TRIM behavior carefully on LUKS volumes (fstrim carries a minor metadata disclosure trade-off).")
    else:
        rec.append("Plain filesystem root without LVM/LUKS/RAID: lvm2-monitor overhead can be safely disabled and noatime applied (guarded by findmnt --verify).")

    if profile.storage.has_remote_fs:
        warn.append("Remote mounts (NFS/CIFS/_netdev) detected in /etc/fstab: NetworkManager-wait-online.service is PROTECTED and will NOT be disabled.")

    # Tailored Desktop guidance
    if desktop_bucket == "cinnamon-x11":
        rec.append("Cinnamon on X11: enabling unredirect-fullscreen-windows reduces compositor overhead for fullscreen games and Moonlight.")
    elif desktop_bucket == "wayland":
        rec.append("Wayland session detected: Cinnamon/X11 compositor tweaks are skipped automatically.")

    # Tailored ThinkPad guidance
    if chassis_bucket == "thinkpad":
        if profile.fingerprint_ids:
            warn.append(
                f"Fingerprint reader(s) detected ({', '.join(profile.fingerprint_ids)}): auto-added to TLP USB_DENYLIST so autosuspend cannot break wake/auth."
            )
        if any(b.supports_thresholds for b in profile.batteries):
            rec.append("ThinkPad battery charge thresholds supported — left unchanged unless you pass --charge-thresholds START:STOP.")

    has_intel_gpu = any(g.vendor == "Intel" for g in profile.gpus)
    guards: Dict[str, object] = {
        "allow_disable_switcheroo": not profile.is_dual_gpu and len(profile.gpus) == 1,
        "allow_disable_lvm": storage_bucket == "plain-filesystem",
        "allow_disable_modemmanager": not profile.has_wwan,
        "allow_disable_av1": (
            profile.media.vainfo_available
            and not profile.media.has_av1_decode
            and not profile.is_dual_gpu
        ),
        "allow_thermald": profile.cpu_vendor == "GenuineIntel",
        "allow_intel_vaapi": has_intel_gpu and profile.is_debian_like and not profile.is_dual_gpu,
        "allow_cinnamon_x11": desktop_bucket == "cinnamon-x11",
        "usb_denylist_ids": list(profile.fingerprint_ids),
        "has_remote_fs": profile.storage.has_remote_fs,
    }

    return BucketReport(
        cpu_bucket=cpu_bucket,
        gpu_bucket=gpu_bucket,
        storage_bucket=storage_bucket,
        desktop_bucket=desktop_bucket,
        chassis_bucket=chassis_bucket,
        recommended_paths=rec,
        watch_outs=warn,
        guards=guards,
    )
