"""Safe dry-run/execute runner with automatic backups, findmnt guard, and rollback script generation."""

from __future__ import annotations

import datetime as dt
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import List

from .buckets import BucketReport
from .detect import HardwareProfile
from .rules import ActionStep, Finding, apply_fstab_noatime_text, apply_moonlight_text


def _backup_root(needs_root: bool, target_home: str) -> Path:
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    if needs_root and os.geteuid() == 0:
        return Path("/var/backups/thinkpad-opt") / stamp
    base = Path(target_home or str(Path.home())) / ".local" / "share" / "thinkpad-opt" / "backups"
    return base / stamp


def find_latest_backup(target_home: str) -> Path | None:
    candidates: List[Path] = []
    for root in (
        Path("/var/backups/thinkpad-opt"),
        Path(target_home or str(Path.home())) / ".local" / "share" / "thinkpad-opt" / "backups",
    ):
        if root.is_dir():
            for child in root.iterdir():
                if child.is_dir() and (child / "rollback.sh").exists():
                    candidates.append(child)
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.name)


def print_plan(findings: List[Finding]) -> None:
    print("\n=== DRY-RUN PLAN (no changes will be made without --execute) ===")
    total_actions = 0
    for f in findings:
        print(f"\n[{f.rule_id}] {f.name} ({f.risk} risk, {'root' if f.needs_root else 'user'})")
        print(f"  Why: {f.summary}")
        if f.detail:
            print(f"  Note: {f.detail}")
        for step in f.actions:
            total_actions += 1
            if step.kind == "cmd" or step.kind == "gsettings":
                cmd_str = " ".join(shlex.quote(c) for c in step.command)
                print(f"  -> {step.description}: {cmd_str}")
            elif step.kind == "write_file":
                print(f"  -> {step.description} ({len(step.content.splitlines())} lines)")
            else:
                print(f"  -> {step.description} [{step.target}]")
    print(f"\nTotal actions planned: {total_actions}")


def ensure_private_dir(path: Path) -> Path:
    """Create a directory with owner-only permissions (0700)."""
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def _backup_file(path_str: str, backup_dir: Path) -> Path | None:
    src = Path(path_str)
    if not src.exists():
        return None
    rel = src.as_posix().lstrip("/").replace("/", "__")
    files_dir = ensure_private_dir(backup_dir / "files")
    dst = files_dir / rel
    shutil.copy2(src, dst)
    return dst


def _write_rollback_script(backup_dir: Path, rollback_lines: List[str], timeshift_note: str) -> Path:
    script_path = backup_dir / "rollback.sh"
    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "# Auto-generated rollback script for thinkpad-opt run",
        f"# Backup dir: {backup_dir}",
        "",
        *rollback_lines,
        "",
        f"echo {shlex.quote(timeshift_note)}",
    ]
    script_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(script_path, 0o755)
    return script_path


def execute_plan(
    profile: HardwareProfile,
    buckets: BucketReport,
    findings: List[Finding],
    use_timeshift: bool = True,
) -> int:
    """Apply selected findings with backups, safety checks, and rollback generation."""
    if not findings:
        print("Nothing to apply.")
        return 0

    needs_root = any(a.needs_root for f in findings for a in f.actions)
    if needs_root and os.geteuid() != 0:
        print("ERROR: Selected rules require root privileges. Re-run with sudo.", flush=True)
        return 1

    backup_dir = ensure_private_dir(_backup_root(needs_root, profile.target_home))
    print(f"Backup directory: {backup_dir} (mode 0700)")

    timeshift_note = "Timeshift: not created for this run."
    if use_timeshift and needs_root and shutil.which("timeshift"):
        print("Creating Timeshift snapshot (safety net)...")
        proc = subprocess.run(
            ["timeshift", "--create", "--comments", "Pre thinkpad-opt apply", "--scripted"],
            check=False,
        )
        if proc.returncode != 0:
            print("ERROR: Timeshift snapshot failed. Aborting apply (use --no-timeshift to skip).")
            return proc.returncode
        timeshift_note = "Timeshift snapshot created: 'Pre thinkpad-opt apply' (restore with: sudo timeshift --restore)"

    rollback_lines: List[str] = []
    disable_av1 = bool(buckets.guards.get("allow_disable_av1"))

    for f in findings:
        print(f"\nApplying [{f.rule_id}] {f.name}...")
        for step in f.actions:
            ok = _execute_step(profile, step, backup_dir, rollback_lines, disable_av1)
            if not ok:
                rb = _write_rollback_script(backup_dir, rollback_lines, timeshift_note)
                print(f"ERROR while applying [{f.rule_id}]. Partial rollback script saved: {rb}")
                return 1

    rb = _write_rollback_script(backup_dir, rollback_lines, timeshift_note)
    print(f"\nAll selected optimizations applied cleanly.")
    print(f"Rollback script saved to: {rb}")
    print(f"Preview rollback: thinkpad-opt rollback --backup-dir {shlex.quote(str(backup_dir))}")
    return 0


def _execute_step(
    profile: HardwareProfile,
    step: ActionStep,
    backup_dir: Path,
    rollback_lines: List[str],
    disable_av1: bool,
) -> bool:
    if step.kind == "write_file":
        target = Path(step.target)
        bak = _backup_file(step.target, backup_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(step.content, encoding="utf-8")
        print(f"  wrote {target}")
        if bak is not None:
            rollback_lines.append(f"cp -a {shlex.quote(str(bak))} {shlex.quote(step.target)}")
        else:
            rollback_lines.append(f"rm -f {shlex.quote(step.target)}")
        if step.rollback_note and "rm -f" not in step.rollback_note:
            rollback_lines.append(step.rollback_note)
        return True

    if step.kind == "edit_fstab":
        bak = _backup_file(step.target, backup_dir)
        orig = Path(step.target).read_text(encoding="utf-8")
        updated, changed = apply_fstab_noatime_text(orig, profile.storage.root_uuid)
        if not changed:
            print("  /etc/fstab already has noatime; skipping.")
            return True
        Path(step.target).write_text(updated, encoding="utf-8")
        verify = subprocess.run(["findmnt", "--verify"], check=False)
        if verify.returncode != 0:
            print("  ERROR: findmnt --verify failed! Restoring /etc/fstab backup.")
            if bak is not None:
                shutil.copy2(bak, step.target)
            return False
        subprocess.run(["mount", "-o", "remount,noatime", "/"], check=False)
        if bak is not None:
            rollback_lines.append(f"cp -a {shlex.quote(str(bak))} /etc/fstab && findmnt --verify && mount -o remount /")
        print("  added noatime and validated with findmnt --verify")
        return True

    if step.kind == "edit_moonlight":
        bak = _backup_file(step.target, backup_dir)
        orig = Path(step.target).read_text(encoding="utf-8")
        updated = apply_moonlight_text(orig, disable_av1=disable_av1)
        Path(step.target).write_text(updated, encoding="utf-8")
        if bak is not None:
            rollback_lines.append(f"cp -a {shlex.quote(str(bak))} {shlex.quote(step.target)}")
        print(f"  updated {step.target}")
        return True

    if step.kind in ("cmd", "gsettings"):
        env = os.environ.copy()
        if step.command and step.command[0] == "apt-get":
            env["DEBIAN_FRONTEND"] = "noninteractive"
        print(f"  run: {' '.join(shlex.quote(c) for c in step.command)}")
        proc = subprocess.run(step.command, env=env, check=False)
        if proc.returncode != 0:
            print(f"  ERROR: command exited with code {proc.returncode}")
            return False
        if step.rollback_note:
            rollback_lines.append(step.rollback_note)
        return True

    return True


def run_rollback(backup_dir: Path, execute: bool) -> int:
    rb = backup_dir / "rollback.sh"
    if not rb.exists():
        print(f"ERROR: No rollback script found at {rb}")
        return 1
    if not execute:
        print(f"=== DRY-RUN ROLLBACK PREVIEW ({rb}) ===")
        print(rb.read_text(encoding="utf-8"))
        print("Re-run with --execute (and sudo if system changes were applied) to restore.")
        return 0
    proc = subprocess.run(["bash", str(rb)], check=False)
    return proc.returncode
