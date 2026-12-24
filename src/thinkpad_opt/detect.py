"""Read-only hardware, OS, power, storage, media, and desktop probing."""

from __future__ import annotations

import configparser
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


FINGERPRINT_VENDORS = {
    "06cb": "Synaptics",
    "27c6": "Goodix",
    "04f3": "Elan",
    "2808": "FocalTech",
    "138a": "Validity",
}

WWAN_KEYWORDS = ("sierra", "fibocom", "quectel", "ericsson", "huawei", "telit", "wwan", "lte", "5g modem")


@dataclass
class GpuInfo:
    slot: str
    vendor: str
    description: str


@dataclass
class UsbDevice:
    usb_id: str
    description: str
    is_fingerprint: bool = False
    is_bluetooth: bool = False
    is_wwan: bool = False


@dataclass
class BatteryInfo:
    name: str
    status: str = "unknown"
    capacity: Optional[int] = None
    energy_full_wh: Optional[float] = None
    energy_full_design_wh: Optional[float] = None
    power_now_w: Optional[float] = None
    cycle_count: Optional[int] = None
    start_threshold: Optional[int] = None
    end_threshold: Optional[int] = None
    supports_thresholds: bool = False


@dataclass
class StorageInfo:
    root_source: str = ""
    root_uuid: str = ""
    root_fstype: str = ""
    root_options: str = ""
    has_noatime: bool = False
    has_lvm: bool = False
    has_luks: bool = False
    has_raid: bool = False
    has_remote_fs: bool = False
    nvme_schedulers: Dict[str, str] = field(default_factory=dict)
    fstrim_timer_enabled: bool = False


@dataclass
class MediaInfo:
    vainfo_available: bool = False
    vaapi_driver: str = ""
    vaapi_entrypoints: int = 0
    has_av1_decode: bool = False
    has_hevc_decode: bool = False
    has_vp9_decode: bool = False
    has_h264_decode: bool = False
    intel_vaapi_free_installed: bool = False
    intel_vaapi_nonfree_installed: bool = False


@dataclass
class ServiceState:
    name: str
    enabled: str = "unknown"
    active: str = "unknown"


@dataclass
class DesktopInfo:
    current_desktop: str = ""
    session_type: str = ""
    cinnamon_unredirect: Optional[bool] = None
    firefox_profile_dir: str = ""
    firefox_userjs_exists: bool = False
    firefox_vaapi_configured: bool = False
    firefox_av1_disabled: bool = False
    moonlight_conf_path: str = ""
    moonlight_videocfg: Optional[int] = None
    moonlight_videodec: Optional[int] = None
    moonlight_running: bool = False
    gamemode_installed: bool = False
    gamemode_ini_exists: bool = False


@dataclass
class HardwareProfile:
    # OS & Chassis
    os_id: str = ""
    os_pretty_name: str = ""
    os_like: str = ""
    kernel_release: str = ""
    sys_vendor: str = ""
    product_name: str = ""
    product_version: str = ""
    is_thinkpad: bool = False
    has_thinkpad_acpi: bool = False
    is_laptop: bool = False
    target_user: str = ""
    target_home: str = ""

    # CPU & Power
    cpu_vendor: str = ""
    cpu_model: str = ""
    cpu_threads: int = 0
    scaling_driver: str = ""
    scaling_governor: str = ""
    epp: str = ""
    platform_profile_available: bool = False
    platform_profile: str = ""
    mem_sleep: str = ""
    pcie_aspm_policy: str = ""
    ac_online: Optional[bool] = None
    batteries: List[BatteryInfo] = field(default_factory=list)

    # GPUs & Media
    gpus: List[GpuInfo] = field(default_factory=list)
    media: MediaInfo = field(default_factory=MediaInfo)

    # Memory, Swap & Sysctl
    ram_total_mib: int = 0
    has_zram: bool = False
    zram_size_gib: float = 0.0
    zram_algo: str = ""
    swap_devices: List[str] = field(default_factory=list)
    sysctl: Dict[str, str] = field(default_factory=dict)

    # Storage
    storage: StorageInfo = field(default_factory=StorageInfo)

    # Boot & Hygiene
    boot_total_sec: Optional[float] = None
    boot_userspace_sec: Optional[float] = None
    nm_wait_online_sec: Optional[float] = None
    installed_kernels: List[str] = field(default_factory=list)
    journal_size_mib: Optional[float] = None

    # Network & Wi-Fi
    wifi_iface: str = ""
    wifi_power_save: Optional[bool] = None
    nm_forces_wifi_powersave: bool = False
    nm_delegates_wifi_to_tlp: bool = False

    # USB & Services
    usb_devices: List[UsbDevice] = field(default_factory=list)
    services: Dict[str, ServiceState] = field(default_factory=dict)
    tlp_installed: bool = False
    tlp_active: bool = False
    ppd_installed: bool = False
    ppd_active: bool = False
    zram_gen_installed: bool = False

    # Desktop & Apps
    desktop: DesktopInfo = field(default_factory=DesktopInfo)

    @property
    def is_dual_gpu(self) -> bool:
        return len(self.gpus) >= 2

    @property
    def is_debian_like(self) -> bool:
        tokens = f"{self.os_id} {self.os_like}".lower().split()
        return any(t in ("ubuntu", "debian", "linuxmint", "pop") for t in tokens)

    @property
    def fingerprint_ids(self) -> List[str]:
        return [d.usb_id for d in self.usb_devices if d.is_fingerprint]

    @property
    def has_wwan(self) -> bool:
        return any(d.is_wwan for d in self.usb_devices)


def _read_text(path: str | Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _run(cmd: List[str], timeout: int = 8) -> str:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _parse_os_release() -> Dict[str, str]:
    data: Dict[str, str] = {}
    for line in _read_text("/etc/os-release").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip().strip('"')
    return data


def _resolve_target_user() -> tuple[str, str]:
    sudo_user = os.environ.get("SUDO_USER", "")
    if sudo_user and sudo_user != "root":
        home = os.path.expanduser(f"~{sudo_user}")
        if os.path.isdir(home):
            return sudo_user, home
    user = os.environ.get("USER", "")
    home = os.environ.get("HOME", "") or os.path.expanduser("~")
    return user, home


def _probe_cpu(profile: HardwareProfile) -> None:
    cpuinfo = _read_text("/proc/cpuinfo")
    for line in cpuinfo.splitlines():
        if line.startswith("vendor_id") and not profile.cpu_vendor:
            profile.cpu_vendor = line.split(":", 1)[1].strip()
        elif line.startswith("model name") and not profile.cpu_model:
            profile.cpu_model = line.split(":", 1)[1].strip()
    profile.cpu_threads = os.cpu_count() or 0
    profile.scaling_driver = _read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver")
    profile.scaling_governor = _read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    profile.epp = _read_text("/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference")
    pp_path = Path("/sys/firmware/acpi/platform_profile")
    if pp_path.exists():
        profile.platform_profile_available = True
        profile.platform_profile = _read_text(pp_path)
    profile.mem_sleep = _read_text("/sys/power/mem_sleep")
    profile.pcie_aspm_policy = _read_text("/sys/module/pcie_aspm/parameters/policy")


def _probe_gpus(profile: HardwareProfile) -> None:
    if not shutil.which("lspci"):
        return
    out = _run(["lspci"])
    for line in out.splitlines():
        if re.search(r"\b(VGA compatible controller|3D controller|Display controller)\b", line, re.I):
            parts = line.split(":", 2)
            slot = line.split()[0]
            desc = parts[2].strip() if len(parts) >= 3 else line
            low = desc.lower()
            if "intel" in low:
                vendor = "Intel"
            elif "nvidia" in low:
                vendor = "NVIDIA"
            elif "amd" in low or "ati" in low or "radeon" in low:
                vendor = "AMD"
            else:
                vendor = "Other"
            profile.gpus.append(GpuInfo(slot=slot, vendor=vendor, description=desc))


def _probe_media(profile: HardwareProfile) -> None:
    media = MediaInfo()
    if shutil.which("dpkg-query"):
        for pkg, attr in (
            ("intel-media-va-driver", "intel_vaapi_free_installed"),
            ("intel-media-va-driver-non-free", "intel_vaapi_nonfree_installed"),
        ):
            st = _run(["dpkg-query", "-W", "-f=${Status}", pkg])
            if "install ok installed" in st:
                setattr(media, attr, True)

    if shutil.which("vainfo"):
        out = _run(["vainfo", "--display", "drm", "--device", "/dev/dri/renderD128"])
        if "VAProfile" in out:
            media.vainfo_available = True
            for line in out.splitlines():
                if "Driver version:" in line:
                    media.vaapi_driver = line.split("Driver version:", 1)[1].strip()
                if "VAProfile" in line and "VAEntrypoint" in line:
                    media.vaapi_entrypoints += 1
                    if "VAEntrypointVLD" in line:
                        if "VAProfileAV1" in line:
                            media.has_av1_decode = True
                        elif "VAProfileHEVCMain" in line:
                            media.has_hevc_decode = True
                        elif "VAProfileVP9Profile0" in line:
                            media.has_vp9_decode = True
                        elif "VAProfileH264" in line:
                            media.has_h264_decode = True
    profile.media = media


def _probe_memory_and_sysctl(profile: HardwareProfile) -> None:
    for line in _read_text("/proc/meminfo").splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                profile.ram_total_mib = int(parts[1]) // 1024
            break

    if shutil.which("swapon"):
        out = _run(["swapon", "--show", "--noheadings"])
        for line in out.splitlines():
            profile.swap_devices.append(line.strip())
            if "/dev/zram" in line:
                profile.has_zram = True

    if shutil.which("zramctl") and profile.has_zram:
        out = _run(["zramctl", "--noheadings", "--bytes", "--output", "NAME,ALGORITHM,DISKSIZE"])
        for line in out.splitlines():
            cols = line.split()
            if len(cols) >= 3 and cols[2].isdigit():
                profile.zram_algo = cols[1]
                profile.zram_size_gib = round(int(cols[2]) / (1024**3), 1)
                break

    keys = [
        "vm.swappiness",
        "vm.vfs_cache_pressure",
        "vm.page-cluster",
        "vm.dirty_ratio",
        "vm.dirty_background_ratio",
        "vm.dirty_bytes",
        "vm.dirty_background_bytes",
        "net.ipv4.tcp_congestion_control",
        "net.core.default_qdisc",
    ]
    for k in keys:
        val = _read_text("/proc/sys/" + k.replace(".", "/"))
        if val:
            profile.sysctl[k] = val


def _probe_storage(profile: HardwareProfile) -> None:
    st = StorageInfo()
    for line in _read_text("/etc/fstab").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        cols = s.split()
        if len(cols) < 4:
            continue
        src, mnt, fstype, opts = cols[0], cols[1], cols[2], cols[3]
        if fstype in ("nfs", "nfs4", "cifs", "smb3", "fuse.sshfs") or "_netdev" in opts:
            st.has_remote_fs = True
        if mnt == "/":
            st.root_source = src
            if src.startswith("UUID="):
                st.root_uuid = src.split("=", 1)[1]
            st.root_fstype = fstype
            st.root_options = opts
            st.has_noatime = "noatime" in opts.split(",")

    if shutil.which("lsblk"):
        out = _run(["lsblk", "-no", "TYPE,FSTYPE"])
        for line in out.splitlines():
            low = line.lower()
            if "crypt" in low or "crypto_luks" in low:
                st.has_luks = True
            if "lvm" in low:
                st.has_lvm = True
            if re.search(r"\braid\d*\b", low) or "linux_raid_member" in low:
                st.has_raid = True

    mdstat = _read_text("/proc/mdstat")
    if re.search(r"^md\d+\s*:", mdstat, re.M):
        st.has_raid = True

    for sched_path in sorted(Path("/sys/block").glob("nvme*/queue/scheduler")):
        dev = sched_path.parent.parent.name
        st.nvme_schedulers[dev] = _read_text(sched_path)

    if shutil.which("systemctl"):
        st.fstrim_timer_enabled = _run(["systemctl", "is-enabled", "fstrim.timer"]) == "enabled"

    profile.storage = st


def _probe_batteries(profile: HardwareProfile) -> None:
    ps_dir = Path("/sys/class/power_supply")
    if not ps_dir.exists():
        return
    for entry in sorted(ps_dir.iterdir()):
        if entry.name.startswith(("AC", "ACAD", "ADP")):
            val = _read_text(entry / "online")
            if val in ("0", "1"):
                profile.ac_online = val == "1"
        elif entry.name.startswith("BAT"):
            profile.is_laptop = True
            bat = BatteryInfo(name=entry.name)
            bat.status = _read_text(entry / "status") or "unknown"
            cap = _read_text(entry / "capacity")
            bat.capacity = int(cap) if cap.isdigit() else None
            ef = _read_text(entry / "energy_full")
            efd = _read_text(entry / "energy_full_design")
            pn = _read_text(entry / "power_now")
            cc = _read_text(entry / "cycle_count")
            st = _read_text(entry / "charge_control_start_threshold")
            et = _read_text(entry / "charge_control_end_threshold")
            bat.energy_full_wh = round(int(ef) / 1e6, 2) if ef.isdigit() else None
            bat.energy_full_design_wh = round(int(efd) / 1e6, 2) if efd.isdigit() else None
            bat.power_now_w = round(int(pn) / 1e6, 2) if pn.isdigit() else None
            bat.cycle_count = int(cc) if cc.isdigit() else None
            if st.isdigit() or et.isdigit():
                bat.supports_thresholds = True
                bat.start_threshold = int(st) if st.isdigit() else None
                bat.end_threshold = int(et) if et.isdigit() else None
            profile.batteries.append(bat)


def _probe_boot_and_hygiene(profile: HardwareProfile) -> None:
    if shutil.which("systemd-analyze"):
        out = _run(["systemd-analyze"])
        m = re.search(r"=\s*(?:(\d+)min\s+)?([\d.]+)s", out)
        if m:
            mins = float(m.group(1) or 0)
            profile.boot_total_sec = round(mins * 60 + float(m.group(2)), 2)
        mu = re.search(r"reached after\s+(?:(\d+)min\s+)?([\d.]+)s", out)
        if mu:
            mins = float(mu.group(1) or 0)
            profile.boot_userspace_sec = round(mins * 60 + float(mu.group(2)), 2)

        blame = _run(["systemd-analyze", "blame"])
        for line in blame.splitlines():
            if "NetworkManager-wait-online.service" in line:
                bm = re.match(r"^\s*(?:(\d+)min\s+)?([\d.]+)(ms|s)\b", line)
                if bm:
                    mins = float(bm.group(1) or 0)
                    val = float(bm.group(2))
                    sec = val / 1000.0 if bm.group(3) == "ms" else val
                    profile.nm_wait_online_sec = round(mins * 60 + sec, 2)
                break

    if shutil.which("dpkg-query"):
        out = _run(["dpkg-query", "-W", "-f=${Status}\t${Package}\n", "linux-image-[0-9]*-generic"])
        kernels = []
        for line in out.splitlines():
            if line.startswith("install ok installed\t"):
                pkg = line.split("\t", 1)[1]
                ver = pkg.removeprefix("linux-image-").removesuffix("-generic")
                kernels.append(ver)
        profile.installed_kernels = sorted(kernels)

    if shutil.which("journalctl"):
        out = _run(["journalctl", "--disk-usage"])
        jm = re.search(r"([\d.]+)\s*([KMGT])", out)
        if jm:
            num = float(jm.group(1))
            unit = jm.group(2)
            scale = {"K": 1 / 1024, "M": 1.0, "G": 1024.0, "T": 1024.0 * 1024.0}[unit]
            profile.journal_size_mib = round(num * scale, 1)


def _probe_wifi_and_nm(profile: HardwareProfile) -> None:
    if shutil.which("iw"):
        out = _run(["iw", "dev"])
        m = re.search(r"Interface\s+(\S+)", out)
        if m:
            profile.wifi_iface = m.group(1)
            ps = _run(["iw", "dev", profile.wifi_iface, "get", "power_save"])
            if "Power save: on" in ps:
                profile.wifi_power_save = True
            elif "Power save: off" in ps:
                profile.wifi_power_save = False
    elif shutil.which("iwconfig"):
        out = _run(["iwconfig"])
        for block in out.split("\n\n"):
            if "IEEE 802.11" in block:
                profile.wifi_iface = block.split()[0]
                if "Power Management:on" in block:
                    profile.wifi_power_save = True
                elif "Power Management:off" in block:
                    profile.wifi_power_save = False
                break

    nm_dir = Path("/etc/NetworkManager/conf.d")
    if nm_dir.exists():
        for conf in sorted(nm_dir.glob("*.conf")):
            text = _read_text(conf)
            if re.search(r"^\s*wifi\.powersave\s*=\s*3\b", text, re.M):
                profile.nm_forces_wifi_powersave = True
            if re.search(r"^\s*wifi\.powersave\s*=\s*1\b", text, re.M):
                profile.nm_delegates_wifi_to_tlp = True


def _probe_usb(profile: HardwareProfile) -> None:
    if not shutil.which("lsusb"):
        return
    out = _run(["lsusb"])
    for line in out.splitlines():
        m = re.search(r"ID\s+([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\s*(.*)", line)
        if not m:
            continue
        usb_id = m.group(1).lower()
        desc = m.group(2).strip()
        vendor_id = usb_id.split(":")[0]
        low = desc.lower()
        is_fp = vendor_id in FINGERPRINT_VENDORS or "fingerprint" in low
        is_bt = "bluetooth" in low
        is_wwan = any(k in low for k in WWAN_KEYWORDS)
        profile.usb_devices.append(
            UsbDevice(usb_id=usb_id, description=desc, is_fingerprint=is_fp, is_bluetooth=is_bt, is_wwan=is_wwan)
        )


def _probe_services(profile: HardwareProfile) -> None:
    if not shutil.which("systemctl"):
        return
    units = [
        "tlp.service",
        "power-profiles-daemon.service",
        "thermald.service",
        "ModemManager.service",
        "cups-browsed.service",
        "switcheroo-control.service",
        "NetworkManager-wait-online.service",
        "casper.service",
        "casper-md5check.service",
        "lvm2-monitor.service",
        "touchegg.service",
        "bluetooth.service",
        "cups.service",
        "tailscaled.service",
    ]
    for u in units:
        en = _run(["systemctl", "is-enabled", u]).splitlines()
        ac = _run(["systemctl", "is-active", u]).splitlines()
        en_val = en[0].strip() if en else "unknown"
        ac_val = ac[0].strip() if ac else "unknown"
        profile.services[u] = ServiceState(name=u, enabled=en_val, active=ac_val)

    profile.tlp_installed = shutil.which("tlp") is not None
    profile.tlp_active = profile.services["tlp.service"].active == "active"
    profile.ppd_installed = shutil.which("powerprofilesctl") is not None
    profile.ppd_active = profile.services["power-profiles-daemon.service"].active == "active"

    if shutil.which("dpkg-query"):
        st = _run(["dpkg-query", "-W", "-f=${Status}", "systemd-zram-generator"])
        profile.zram_gen_installed = "install ok installed" in st


def _probe_desktop(profile: HardwareProfile) -> None:
    desk = DesktopInfo()
    desk.current_desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    desk.session_type = os.environ.get("XDG_SESSION_TYPE", "")

    if "cinnamon" in desk.current_desktop.lower() and shutil.which("gsettings"):
        val = _run(["gsettings", "get", "org.cinnamon.muffin", "unredirect-fullscreen-windows"])
        if val in ("true", "false"):
            desk.cinnamon_unredirect = val == "true"

    home = Path(profile.target_home) if profile.target_home else Path.home()
    profiles_ini = home / ".mozilla" / "firefox" / "profiles.ini"
    if profiles_ini.exists():
        cp = configparser.ConfigParser()
        cp.read(profiles_ini, encoding="utf-8")
        chosen = ""
        for section in cp.sections():
            if section.startswith("Install") and cp.has_option(section, "Default"):
                chosen = cp.get(section, "Default")
                break
        if not chosen:
            for section in cp.sections():
                if section.startswith("Profile") and cp.get(section, "Default", fallback="0") == "1":
                    chosen = cp.get(section, "Path", fallback="")
                    break
        if chosen:
            pdir = home / ".mozilla" / "firefox" / chosen
            if pdir.is_dir():
                desk.firefox_profile_dir = str(pdir)
                userjs = pdir / "user.js"
                if userjs.exists():
                    desk.firefox_userjs_exists = True
                    txt = _read_text(userjs)
                    desk.firefox_vaapi_configured = "media.ffmpeg.vaapi.enabled" in txt and "true" in txt
                    desk.firefox_av1_disabled = bool(
                        re.search(r'user_pref\("media\.av1\.enabled",\s*false\)', txt)
                    )

    moonlight_candidates = [
        home / ".var" / "app" / "com.moonlight_stream.Moonlight" / "config" / "Moonlight Game Streaming Project" / "Moonlight.conf",
        home / ".config" / "Moonlight Game Streaming Project" / "Moonlight.conf",
    ]
    for mc in moonlight_candidates:
        if mc.exists():
            desk.moonlight_conf_path = str(mc)
            txt = _read_text(mc)
            mcfg = re.search(r"^videocfg=(\d+)", txt, re.M)
            mdec = re.search(r"^videodec=(\d+)", txt, re.M)
            desk.moonlight_videocfg = int(mcfg.group(1)) if mcfg else None
            desk.moonlight_videodec = int(mdec.group(1)) if mdec else None
            break

    if shutil.which("pgrep"):
        desk.moonlight_running = bool(_run(["pgrep", "-fa", "[m]oonlight"]))

    desk.gamemode_installed = shutil.which("gamemoded") is not None
    desk.gamemode_ini_exists = (home / ".config" / "gamemode.ini").exists()
    profile.desktop = desk


def probe_system() -> HardwareProfile:
    """Collect a read-only hardware and software profile of the current machine."""
    os_rel = _parse_os_release()
    user, home = _resolve_target_user()
    sys_vendor = _read_text("/sys/class/dmi/id/sys_vendor")
    product_name = _read_text("/sys/class/dmi/id/product_name")
    product_version = _read_text("/sys/class/dmi/id/product_version")
    combined = f"{sys_vendor} {product_name} {product_version}".lower()
    is_thinkpad = "thinkpad" in combined or Path("/proc/acpi/ibm").exists()

    profile = HardwareProfile(
        os_id=os_rel.get("ID", ""),
        os_pretty_name=os_rel.get("PRETTY_NAME", ""),
        os_like=os_rel.get("ID_LIKE", ""),
        kernel_release=os.uname().release,
        sys_vendor=sys_vendor,
        product_name=product_name,
        product_version=product_version,
        is_thinkpad=is_thinkpad,
        has_thinkpad_acpi=Path("/proc/acpi/ibm").exists(),
        target_user=user,
        target_home=home,
    )

    _probe_cpu(profile)
    _probe_gpus(profile)
    _probe_media(profile)
    _probe_memory_and_sysctl(profile)
    _probe_storage(profile)
    _probe_batteries(profile)
    _probe_boot_and_hygiene(profile)
    _probe_wifi_and_nm(profile)
    _probe_usb(profile)
    _probe_services(profile)
    _probe_desktop(profile)

    if not profile.is_laptop:
        chassis = _read_text("/sys/class/dmi/id/chassis_type")
        if chassis in ("8", "9", "10", "14", "30", "31", "32"):
            profile.is_laptop = True

    return profile
