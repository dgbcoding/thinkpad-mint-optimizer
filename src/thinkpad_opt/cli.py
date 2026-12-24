"""Command-line interface for thinkpad-opt."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from . import __version__
from .benchmark import collect_benchmark, compare_benchmarks, format_benchmark
from .buckets import classify_buckets
from .detect import probe_system
from .privacy import format_markdown_report, sanitize_audit_payload
from .rules import VALID_PROFILES, Finding, evaluate_all
from .runner import execute_plan, find_latest_backup, print_plan, run_rollback


def _color(text: str, code: str) -> str:
    if not sys.stdout.isatty():
        return text
    return f"\033[{code}m{text}\033[0m"


def _status_badge(status: str) -> str:
    codes = {
        "PASS": "32",          # green
        "RECOMMEND": "33",     # yellow
        "WARN": "31",          # red
        "SKIP_GUARDED": "36",  # cyan
    }
    return _color(f"[{status:<12}]", codes.get(status, "0"))


def _parse_thresholds(raw: Optional[str]) -> Optional[Tuple[int, int]]:
    if not raw:
        return None
    parts = raw.split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise argparse.ArgumentTypeError("Charge thresholds must look like START:STOP (e.g., 75:85)")
    start, stop = int(parts[0]), int(parts[1])
    if not (0 <= start < stop <= 100):
        raise argparse.ArgumentTypeError("Charge thresholds must satisfy 0 <= START < STOP <= 100")
    return start, stop


def _cmd_audit(args: argparse.Namespace) -> int:
    profile = probe_system()
    buckets = classify_buckets(profile)
    findings = evaluate_all(profile, buckets, opt_profile=args.profile)

    if args.json:
        if args.raw:
            payload = {
                "version": __version__,
                "profile": dataclasses.asdict(profile),
                "buckets": dataclasses.asdict(buckets),
                "findings": [dataclasses.asdict(f) for f in findings],
            }
        else:
            payload = sanitize_audit_payload(profile, buckets, findings, version=__version__)
        print(json.dumps(payload, indent=2))
        return 0

    print(_color(f"thinkpad-opt v{__version__} — Read-Only Hardware & Optimization Audit", "1"))
    print(f"Machine:  {profile.sys_vendor} {profile.product_version or profile.product_name}".strip())
    print(f"OS:       {profile.os_pretty_name or profile.os_id} | Kernel {profile.kernel_release}")
    print(f"CPU:      {profile.cpu_model} ({profile.cpu_threads}T) | EPP={profile.epp or 'n/a'}")
    print(f"GPU(s):   {', '.join(g.description for g in profile.gpus) or 'unknown'}")
    print(f"RAM/Swap: {profile.ram_total_mib} MiB | ZRAM={'yes (' + str(profile.zram_size_gib) + 'G ' + profile.zram_algo + ')' if profile.has_zram else 'no'}")
    print(
        f"Buckets:  chassis={buckets.chassis_bucket} | cpu={buckets.cpu_bucket} | "
        f"gpu={buckets.gpu_bucket} | storage={buckets.storage_bucket} | desktop={buckets.desktop_bucket}"
    )

    if buckets.recommended_paths:
        print(_color("\nRecommended Path for Your Hardware Bucket:", "1"))
        for item in buckets.recommended_paths:
            print(f"  + {item}")

    if buckets.watch_outs:
        print(_color("\nDisclaimers & Watch-Outs:", "1"))
        for item in buckets.watch_outs:
            print(f"  ! {item}")

    print(_color("\nOptimization Scorecard:", "1"))
    for f in findings:
        print(f"  {_status_badge(f.status)} {f.rule_id:<22} {f.summary}")

    rec_count = sum(1 for f in findings if f.status == "RECOMMEND")
    print(f"\nFound {rec_count} actionable recommendation(s). Preview safely with:")
    print(f"  thinkpad-opt apply --profile {args.profile}")
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    profile = probe_system()
    buckets = classify_buckets(profile)
    findings = evaluate_all(profile, buckets, opt_profile=args.profile)
    if args.json:
        print(json.dumps(sanitize_audit_payload(profile, buckets, findings, version=__version__), indent=2))
    else:
        print(format_markdown_report(profile, buckets, findings, version=__version__))
    return 0


def _cmd_benchmark(args: argparse.Namespace) -> int:
    if args.compare:
        print(compare_benchmarks(args.compare[0], args.compare[1]))
        return 0
    data = collect_benchmark()
    print(format_benchmark(data))
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"\nSaved JSON benchmark to {out}")
    return 0


def _filter_findings(
    findings: List[Finding],
    only: Optional[str],
    skip: Optional[str],
    interactive: bool,
) -> List[Finding]:
    selected = [f for f in findings if f.status == "RECOMMEND" and f.actions]
    if only:
        allow = {x.strip() for x in only.split(",") if x.strip()}
        selected = [f for f in selected if f.rule_id in allow]
    if skip:
        deny = {x.strip() for x in skip.split(",") if x.strip()}
        selected = [f for f in selected if f.rule_id not in deny]
    if interactive and sys.stdin.isatty():
        chosen: List[Finding] = []
        for f in selected:
            ans = input(f"Apply [{f.rule_id}] {f.name} ({f.summary})? [y/N]: ").strip().lower()
            if ans in ("y", "yes"):
                chosen.append(f)
        selected = chosen
    return selected


def _cmd_apply(args: argparse.Namespace) -> int:
    profile = probe_system()
    buckets = classify_buckets(profile)
    findings = evaluate_all(
        profile,
        buckets,
        opt_profile=args.profile,
        charge_thresholds=args.charge_thresholds,
    )
    selected = _filter_findings(findings, args.only, args.skip, args.interactive)
    if not selected:
        print("No matching actionable optimizations to apply.")
        return 0

    print_plan(selected)
    if not args.execute:
        print("\nDry-run only. Pass --execute to apply (use sudo for root-level rules).")
        return 0
    return execute_plan(profile, buckets, selected, use_timeshift=not args.no_timeshift)


def _cmd_rollback(args: argparse.Namespace) -> int:
    profile = probe_system()
    bdir = Path(args.backup_dir) if args.backup_dir else find_latest_backup(profile.target_home)
    if bdir is None:
        print("No thinkpad-opt backup directory found yet (nothing has been applied).")
        return 0
    return run_rollback(bdir, execute=args.execute)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="thinkpad-opt",
        description="Hardware-aware audit, benchmark, opt-in optimizer, and rollback for Linux Mint / Ubuntu laptops.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_audit = sub.add_parser("audit", help="Read-only system audit and hardware bucket report")
    p_audit.add_argument("--profile", choices=VALID_PROFILES, default="lap-battery")
    p_audit.add_argument("--json", action="store_true", help="Output privacy-redacted structured JSON")
    p_audit.add_argument("--raw", action="store_true", help="Include unredacted local paths/UUIDs in --json output (local debugging only)")
    p_audit.set_defaults(func=_cmd_audit)

    p_report = sub.add_parser("report", help="Print a privacy-safe report for GitHub Issues or forums")
    p_report.add_argument("--profile", choices=VALID_PROFILES, default="lap-battery")
    p_report.add_argument("--json", action="store_true", help="Output redacted JSON instead of Markdown")
    p_report.set_defaults(func=_cmd_report)

    p_bench = sub.add_parser("benchmark", help="Run repeatable benchmark or compare two JSON runs")
    p_bench.add_argument("--output", help="Save benchmark JSON to file")
    p_bench.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="Compare two JSON benchmark files")
    p_bench.set_defaults(func=_cmd_benchmark)

    p_apply = sub.add_parser("apply", help="Preview (dry-run default) or apply selected optimizations")
    p_apply.add_argument("--profile", choices=VALID_PROFILES, default="lap-battery")
    p_apply.add_argument("--only", help="Comma-separated rule IDs to include")
    p_apply.add_argument("--skip", help="Comma-separated rule IDs to exclude")
    p_apply.add_argument("--charge-thresholds", type=_parse_thresholds, help="Optional ThinkPad charge cap START:STOP (e.g., 75:85)")
    p_apply.add_argument("--interactive", action="store_true", help="Prompt before including each rule")
    p_apply.add_argument("--no-timeshift", action="store_true", help="Skip Timeshift snapshot during --execute")
    p_apply.add_argument("--execute", action="store_true", help="Actually apply changes (default is safe dry-run)")
    p_apply.set_defaults(func=_cmd_apply)

    p_rb = sub.add_parser("rollback", help="Preview or run rollback from the latest backup")
    p_rb.add_argument("--backup-dir", help="Specific backup directory containing rollback.sh")
    p_rb.add_argument("--execute", action="store_true", help="Execute rollback script (default is dry-run)")
    p_rb.set_defaults(func=_cmd_rollback)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
