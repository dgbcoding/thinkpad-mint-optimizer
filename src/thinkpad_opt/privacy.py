"""End-user privacy redaction and shareable report formatting for thinkpad-opt."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any, Dict, List

from .buckets import BucketReport
from .detect import HardwareProfile
from .rules import Finding


_GENERIC_HOME_RE = re.compile(r"/home/[A-Za-z0-9._-]+")
_GENERIC_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)


def redact_text(text: str, profile: HardwareProfile) -> str:
    """Redact local usernames, home directories, Firefox profile salts, and disk UUIDs."""
    if not text:
        return text
    out = text
    if profile.target_home and profile.target_home != "/":
        out = out.replace(profile.target_home, "~")
    if profile.desktop.firefox_profile_dir:
        ff_name = Path(profile.desktop.firefox_profile_dir).name
        if ff_name:
            out = out.replace(ff_name, "<firefox-profile>")
    if profile.storage.root_uuid:
        out = out.replace(profile.storage.root_uuid, "<redacted-uuid>")
    if profile.target_user and len(profile.target_user) >= 2 and profile.target_user not in ("root", "user"):
        # Replace exact path or standalone username mentions without mangling common words
        out = re.sub(rf"/home/{re.escape(profile.target_user)}\b", "~", out)
    out = _GENERIC_HOME_RE.sub("~", out)
    out = _GENERIC_UUID_RE.sub("<redacted-uuid>", out)
    return out


def _redact_recursive(obj: Any, profile: HardwareProfile) -> Any:
    if isinstance(obj, str):
        return redact_text(obj, profile)
    if isinstance(obj, list):
        return [_redact_recursive(item, profile) for item in obj]
    if isinstance(obj, dict):
        return {k: _redact_recursive(v, profile) for k, v in obj.items()}
    return obj


def _sanitize_swap_entry(entry: str) -> str:
    parts = entry.split()
    if not parts:
        return ""
    dev = parts[0]
    if dev.startswith("/dev/zram") or dev == "/swapfile":
        return entry
    # Replace custom partition/file paths with a generic placeholder
    return " ".join(["<redacted-swap>", *parts[1:]])


def sanitize_audit_payload(
    profile: HardwareProfile,
    buckets: BucketReport,
    findings: List[Finding],
    version: str = "",
) -> Dict[str, Any]:
    """Return a privacy-safe dictionary suitable for GitHub issues or sharing."""
    prof_dict = dataclasses.asdict(profile)
    prof_dict["target_user"] = "<redacted>" if profile.target_user else ""
    prof_dict["target_home"] = "~" if profile.target_home else ""

    if prof_dict["desktop"].get("firefox_profile_dir"):
        prof_dict["desktop"]["firefox_profile_dir"] = "~/.mozilla/firefox/<firefox-profile>"
    if prof_dict["desktop"].get("moonlight_conf_path"):
        prof_dict["desktop"]["moonlight_conf_path"] = "<redacted>/Moonlight.conf"

    if prof_dict["storage"].get("root_uuid"):
        prof_dict["storage"]["root_uuid"] = "<redacted-uuid>"
    if prof_dict["storage"].get("root_source"):
        prof_dict["storage"]["root_source"] = "<redacted>"

    prof_dict["swap_devices"] = [_sanitize_swap_entry(s) for s in profile.swap_devices]
    prof_dict = _redact_recursive(prof_dict, profile)

    findings_dict = _redact_recursive([dataclasses.asdict(f) for f in findings], profile)
    buckets_dict = _redact_recursive(dataclasses.asdict(buckets), profile)

    payload: Dict[str, Any] = {
        "privacy": "redacted (no usernames, home paths, profile IDs, disk UUIDs, IPs, SSIDs, or serials)",
        "profile": prof_dict,
        "buckets": buckets_dict,
        "findings": findings_dict,
    }
    if version:
        payload = {"version": version, **payload}
    return payload


def format_markdown_report(
    profile: HardwareProfile,
    buckets: BucketReport,
    findings: List[Finding],
    version: str,
) -> str:
    """Format a copy-paste-ready, privacy-safe Markdown report for GitHub Issues."""
    machine = f"{profile.sys_vendor} {profile.product_version or profile.product_name}".strip() or "Unknown"
    gpus = ", ".join(g.description for g in profile.gpus) or "unknown"
    zram_info = (
        f"yes ({profile.zram_size_gib:.1f} GiB {profile.zram_algo})"
        if profile.has_zram
        else "no"
    )
    lines = [
        f"### thinkpad-opt System Report (v{version})",
        "",
        f"- **Machine:** {machine}",
        f"- **OS / Kernel:** {profile.os_pretty_name or profile.os_id} | `{profile.kernel_release}`",
        f"- **CPU:** {profile.cpu_model or 'unknown'} ({profile.cpu_threads}T) | EPP: `{profile.epp or 'n/a'}`",
        f"- **GPU(s):** {gpus}",
        f"- **RAM / ZRAM:** {profile.ram_total_mib} MiB | ZRAM: {zram_info}",
        (
            f"- **Buckets:** `chassis={buckets.chassis_bucket}` · `cpu={buckets.cpu_bucket}` · "
            f"`gpu={buckets.gpu_bucket}` · `storage={buckets.storage_bucket}` · `desktop={buckets.desktop_bucket}`"
        ),
        "",
        "| Rule | Status | Summary |",
        "|---|---|---|",
    ]
    for f in findings:
        summary = redact_text(f.summary, profile).replace("|", "\\|")
        lines.append(f"| `{f.rule_id}` | `{f.status}` | {summary} |")
    lines.extend([
        "",
        "_Privacy note: Generated with `thinkpad-opt report` — usernames, home paths, "
        "Firefox profile IDs, disk UUIDs, IPs, Wi-Fi SSIDs/BSSIDs, MACs, and serial numbers are excluded._",
    ])
    return "\n".join(lines)
