"""Unit tests covering 4 synthetic hardware profiles, safety guards, and pure text helpers."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from thinkpad_opt.buckets import classify_buckets  # noqa: E402
from thinkpad_opt.detect import (  # noqa: E402
    BatteryInfo,
    DesktopInfo,
    GpuInfo,
    HardwareProfile,
    MediaInfo,
    ServiceState,
    StorageInfo,
    UsbDevice,
)
from thinkpad_opt.privacy import format_markdown_report, sanitize_audit_payload  # noqa: E402
from thinkpad_opt.rules import (  # noqa: E402
    apply_fstab_noatime_text,
    apply_moonlight_text,
    evaluate_all,
)
from thinkpad_opt.runner import ensure_private_dir  # noqa: E402


def _by_id(findings):
    return {f.rule_id: f for f in findings}


class TestHardwareBucketsAndGuards(unittest.TestCase):
    def test_intel_legacy_thinkpad_x1_yoga_gen3(self):
        p = HardwareProfile(
            os_id="linuxmint",
            os_like="ubuntu debian",
            kernel_release="6.8.0-163-generic",
            sys_vendor="LENOVO",
            product_version="ThinkPad X1 Yoga 3rd",
            is_thinkpad=True,
            is_laptop=True,
            cpu_vendor="GenuineIntel",
            cpu_model="i7-8650U",
            epp="performance",
            platform_profile_available=False,
            gpus=[GpuInfo("00:02.0", "Intel", "Intel UHD Graphics 620")],
            media=MediaInfo(vainfo_available=True, has_av1_decode=False, has_hevc_decode=True, has_vp9_decode=True,
                            intel_vaapi_free_installed=True, intel_vaapi_nonfree_installed=False),
            ram_total_mib=15735,
            has_zram=False,
            storage=StorageInfo(root_uuid="1111-2222", root_fstype="ext4", root_options="errors=remount-ro"),
            installed_kernels=[f"6.8.0-{v}" for v in range(51, 67)],
            journal_size_mib=518.6,
            nm_forces_wifi_powersave=True,
            nm_delegates_wifi_to_tlp=False,
            usb_devices=[UsbDevice("06cb:009a", "Synaptics Fingerprint Reader", is_fingerprint=True)],
            services={
                "ModemManager.service": ServiceState("ModemManager.service", "enabled", "active"),
                "switcheroo-control.service": ServiceState("switcheroo-control.service", "enabled", "active"),
                "lvm2-monitor.service": ServiceState("lvm2-monitor.service", "enabled", "active"),
                "NetworkManager-wait-online.service": ServiceState("NetworkManager-wait-online.service", "enabled", "active"),
                "thermald.service": ServiceState("thermald.service", "enabled", "active"),
            },
            batteries=[BatteryInfo("BAT0", supports_thresholds=True)],
            ppd_active=True,
            desktop=DesktopInfo(
                current_desktop="X-Cinnamon",
                session_type="x11",
                cinnamon_unredirect=False,
                firefox_profile_dir="/tmp/fake-ff",
                moonlight_conf_path="/tmp/Moonlight.conf",
                moonlight_videocfg=4,
                moonlight_videodec=0,
                gamemode_installed=True,
                gamemode_ini_exists=False,
            ),
        )
        b = classify_buckets(p)
        self.assertEqual(b.cpu_bucket, "intel-legacy")
        self.assertEqual(b.gpu_bucket, "single-igpu-pre-av1")
        self.assertEqual(b.storage_bucket, "plain-filesystem")
        self.assertEqual(b.desktop_bucket, "cinnamon-x11")
        self.assertTrue(b.guards["allow_disable_av1"])
        self.assertIn("06cb:009a", b.guards["usb_denylist_ids"])

        res = _by_id(evaluate_all(p, b, opt_profile="lap-battery"))
        self.assertEqual(res["zram_swap"].status, "RECOMMEND")
        self.assertEqual(res["kernel_prune"].status, "RECOMMEND")
        self.assertEqual(res["power_tlp_and_nm_wifi"].status, "RECOMMEND")
        self.assertEqual(res["vaapi_intel_nonfree"].status, "RECOMMEND")
        self.assertEqual(res["moonlight_hw_decode"].status, "RECOMMEND")
        self.assertEqual(res["cinnamon_x11_gaming"].status, "RECOMMEND")
        tlp_step = next(a for a in res["power_tlp_and_nm_wifi"].actions if a.target.endswith("99-thinkpad-opt.conf"))
        self.assertIn('USB_DENYLIST="06cb:009a"', tlp_step.content)

    def test_amd_modern_wayland_keeps_av1_and_skips_thermald(self):
        p = HardwareProfile(
            os_id="linuxmint",
            os_like="ubuntu debian",
            is_thinkpad=True,
            is_laptop=True,
            cpu_vendor="AuthenticAMD",
            platform_profile_available=True,
            mem_sleep="[s2idle]",
            gpus=[GpuInfo("03:00.0", "AMD", "AMD Radeon 680M")],
            media=MediaInfo(vainfo_available=True, has_av1_decode=True, has_vp9_decode=True),
            ppd_active=True,
            desktop=DesktopInfo(
                current_desktop="GNOME",
                session_type="wayland",
                firefox_profile_dir="/tmp/fake-ff",
                firefox_vaapi_configured=False,
            ),
        )
        b = classify_buckets(p)
        self.assertEqual(b.cpu_bucket, "amd")
        self.assertEqual(b.gpu_bucket, "single-igpu-av1")
        self.assertEqual(b.desktop_bucket, "wayland")
        self.assertFalse(b.guards["allow_thermald"])
        self.assertFalse(b.guards["allow_intel_vaapi"])
        self.assertFalse(b.guards["allow_disable_av1"])
        self.assertFalse(b.guards["allow_cinnamon_x11"])

        res = _by_id(evaluate_all(p, b))
        self.assertEqual(res["thermald_intel"].status, "SKIP_GUARDED")
        self.assertEqual(res["vaapi_intel_nonfree"].status, "SKIP_GUARDED")
        self.assertEqual(res["cinnamon_x11_gaming"].status, "SKIP_GUARDED")
        ff_content = res["firefox_hw_video"].actions[0].content
        self.assertNotIn("media.av1.enabled", ff_content)

    def test_dual_gpu_protects_switcheroo_control(self):
        p = HardwareProfile(
            os_id="ubuntu",
            is_thinkpad=True,
            is_laptop=True,
            cpu_vendor="GenuineIntel",
            platform_profile_available=True,
            mem_sleep="[s2idle]",
            gpus=[
                GpuInfo("00:02.0", "Intel", "Intel Iris Xe"),
                GpuInfo("01:00.0", "NVIDIA", "NVIDIA RTX A2000"),
            ],
            services={
                "switcheroo-control.service": ServiceState("switcheroo-control.service", "enabled", "active"),
            },
        )
        b = classify_buckets(p)
        self.assertEqual(b.gpu_bucket, "dual-gpu")
        self.assertFalse(b.guards["allow_disable_switcheroo"])
        self.assertFalse(b.guards["allow_intel_vaapi"])
        res = _by_id(evaluate_all(p, b))
        cmds = " ".join(" ".join(a.command) for a in res["unused_services"].actions)
        self.assertNotIn("switcheroo-control.service", cmds)
        self.assertTrue(any("hybrid" in w.lower() for w in b.watch_outs))

    def test_luks_lvm_and_remote_fs_are_protected(self):
        p = HardwareProfile(
            os_id="linuxmint",
            os_like="ubuntu debian",
            is_thinkpad=True,
            is_laptop=True,
            cpu_vendor="GenuineIntel",
            storage=StorageInfo(has_luks=True, has_lvm=True, has_remote_fs=True, root_fstype="ext4"),
            services={
                "lvm2-monitor.service": ServiceState("lvm2-monitor.service", "enabled", "active"),
                "NetworkManager-wait-online.service": ServiceState("NetworkManager-wait-online.service", "enabled", "active"),
                "cups-browsed.service": ServiceState("cups-browsed.service", "enabled", "active"),
            },
        )
        b = classify_buckets(p)
        self.assertEqual(b.storage_bucket, "luks-lvm-raid")
        self.assertFalse(b.guards["allow_disable_lvm"])
        self.assertTrue(b.guards["has_remote_fs"])
        res = _by_id(evaluate_all(p, b))
        cmds = " ".join(" ".join(a.command) for a in res["unused_services"].actions)
        self.assertNotIn("lvm2-monitor.service", cmds)
        self.assertNotIn("NetworkManager-wait-online.service", cmds)
        self.assertIn("cups-browsed.service", cmds)


class TestPureTextHelpers(unittest.TestCase):
    def test_moonlight_helper(self):
        src = "bitrate=20000\nvideocfg=4\nvideodec=0\nvsync=true\n"
        self.assertIn("videocfg=0", apply_moonlight_text(src, disable_av1=True))
        self.assertIn("videodec=1", apply_moonlight_text(src, disable_av1=True))
        self.assertIn("videocfg=4", apply_moonlight_text(src, disable_av1=False))
        self.assertIn("videodec=1", apply_moonlight_text(src, disable_av1=False))

    def test_fstab_noatime_helper(self):
        src = (
            "# sample\n"
            "UUID=aaaa-bbbb / ext4 errors=remount-ro 0 1\n"
            "UUID=cccc-dddd /boot/efi vfat umask=0077 0 1\n"
        )
        updated, changed = apply_fstab_noatime_text(src, "aaaa-bbbb")
        self.assertTrue(changed)
        self.assertIn("noatime,errors=remount-ro", updated)
        updated2, changed2 = apply_fstab_noatime_text(updated, "aaaa-bbbb")
        self.assertFalse(changed2)
        self.assertEqual(updated, updated2)


class TestPrivacyAndPermissions(unittest.TestCase):
    def test_sanitize_and_markdown_report_redact_pii(self):
        p = HardwareProfile(
            os_id="linuxmint",
            os_pretty_name="Linux Mint 22.3",
            kernel_release="6.8.0-163-generic",
            sys_vendor="LENOVO",
            product_version="ThinkPad X1 Yoga 3rd",
            is_thinkpad=True,
            is_laptop=True,
            cpu_vendor="GenuineIntel",
            cpu_model="i7-8650U",
            target_user="alice",
            target_home="/home/alice",
            storage=StorageInfo(
                root_source="UUID=deadbeef-1234-5678-9abc-def012345678",
                root_uuid="deadbeef-1234-5678-9abc-def012345678",
                root_fstype="ext4",
                root_options="errors=remount-ro",
            ),
            swap_devices=[
                "/dev/zram0 partition 7.7G 0B 100",
                "/home/alice/private.swap file 2G 0B -2",
            ],
            desktop=DesktopInfo(
                current_desktop="X-Cinnamon",
                session_type="x11",
                cinnamon_unredirect=False,
                firefox_profile_dir="/home/alice/.mozilla/firefox/xyz98765.default-release",
                moonlight_conf_path="/home/alice/.var/app/com.moonlight_stream.Moonlight/config/Moonlight.conf",
                moonlight_videocfg=4,
                moonlight_videodec=0,
                gamemode_installed=True,
                gamemode_ini_exists=False,
            ),
        )
        b = classify_buckets(p)
        findings = evaluate_all(p, b)

        payload_json = json.dumps(sanitize_audit_payload(p, b, findings, version="0.1.0"))
        report_md = format_markdown_report(p, b, findings, version="0.1.0")

        for leaked in ("alice", "/home/alice", "xyz98765.default-release", "deadbeef-1234-5678-9abc-def012345678", "private.swap"):
            self.assertNotIn(leaked, payload_json, f"Leaked {leaked} in JSON payload")
            self.assertNotIn(leaked, report_md, f"Leaked {leaked} in Markdown report")
        self.assertIn("<firefox-profile>", payload_json)
        self.assertIn("<redacted-uuid>", payload_json)
        self.assertIn("Privacy note:", report_md)

    def test_ensure_private_dir_sets_0700(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "backups", "run1")
            ensure_private_dir(Path_from(target))
            mode = stat.S_IMODE(os.stat(target).st_mode)
            self.assertEqual(mode, 0o700)


def Path_from(s: str):
    from pathlib import Path
    return Path(s)


if __name__ == "__main__":
    unittest.main()
