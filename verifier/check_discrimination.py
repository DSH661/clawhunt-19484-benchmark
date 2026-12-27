#!/usr/bin/env python3
"""Discrimination runner (#19484).

For every variant under verifier/variants/:
  - copy solution/reference to a temp dir,
  - overlay the variant's `files/` tree (shortcut S1-S7 or alternative ALT),
  - run the full independent verifier (44 checks) against it,
  - a shortcut (expected=fail) is OK when the verifier reports overall FAIL
    (and records the first failing check); the alternative implementation
    (expected=pass) is OK only when the verifier reports overall PASS.

Writes verifier/discrimination-report.json. Exit 0 iff every variant behaved
as expected.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

VERIFIER_DIR = os.path.dirname(os.path.abspath(__file__))
PKG_ROOT = os.path.dirname(VERIFIER_DIR)
REFERENCE = os.path.join(PKG_ROOT, "solution", "reference")
VARIANTS_DIR = os.path.join(VERIFIER_DIR, "variants")


def load_variants(only=None):
    out = []
    for name in sorted(os.listdir(VARIANTS_DIR)):
        vdir = os.path.join(VARIANTS_DIR, name)
        vj = os.path.join(vdir, "variant.json")
        if not os.path.isfile(vj):
            continue
        meta = json.load(open(vj, encoding="utf-8"))
        if only and meta["id"] not in only:
            continue
        out.append((vdir, meta))
    out.sort(key=lambda x: (x[1]["expected"] != "fail", x[1]["id"]))
    return out


def apply_overlay(target: str, files_dir: str) -> list[str]:
    copied = []
    for root, _, files in os.walk(files_dir):
        for fn in files:
            src = os.path.join(root, fn)
            rel = os.path.relpath(src, files_dir)
            dst = os.path.join(target, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(rel.replace(os.sep, "/"))
    return sorted(copied)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pg-url", default=None)
    ap.add_argument("--pg-log", default=None)
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--out", default=os.path.join(VERIFIER_DIR, "discrimination-report.json"))
    ap.add_argument("--only", nargs="*", default=None, help="variant ids, e.g. S1-no-ownership ALT-raw-sql")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args(argv)

    variants = load_variants(args.only)
    if not variants:
        print("no variants found")
        return 2
    records = []
    overall_ok = True
    started = time.time()
    for vdir, meta in variants:
        vid = meta["id"]
        workdir = tempfile.mkdtemp(prefix=f"disc-{vid}-")
        target = os.path.join(workdir, "target")
        shutil.copytree(REFERENCE, target, ignore=shutil.ignore_patterns("node_modules", "__pycache__", "dist", ".git", ".pytest_cache"))
        overlaid = apply_overlay(target, os.path.join(vdir, "files"))
        report_path = os.path.join(workdir, "report.json")
        cmd = [args.python, os.path.join(VERIFIER_DIR, "run_verifier.py"), "--target", target,
               "--label", vid, "--report", report_path]
        if args.pg_url:
            cmd += ["--pg-url", args.pg_url]
        if args.pg_log:
            cmd += ["--pg-log", args.pg_log]
        t0 = time.time()
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
        elapsed = round(time.time() - t0, 1)
        report = None
        if os.path.isfile(report_path):
            try:
                report = json.load(open(report_path, encoding="utf-8"))
            except Exception:  # noqa: BLE001
                report = None
        if report is None:
            rec = {"id": vid, "kind": meta["kind"], "expected": meta["expected"], "overall": "ERROR",
                   "ok": False, "elapsed_s": elapsed, "overlaid_files": overlaid,
                   "error": proc.stdout.decode("utf-8", "replace")[-800:]}
        else:
            checks = report.get("checks", [])
            failed = [c for c in checks if not c["passed"]]
            first = None
            if failed:
                first = {"id": failed[0]["id"], "name": failed[0]["name"], "detail": failed[0]["detail"][:400]}
            overall = report.get("overall", "FAIL")
            want = "FAIL" if meta["expected"] == "fail" else "PASS"
            rec = {
                "id": vid,
                "kind": meta["kind"],
                "description": meta.get("description", ""),
                "expected": meta["expected"],
                "overall": overall,
                "ok": overall == want and report.get("fatal") is None,
                "passed": report.get("summary", {}).get("passed"),
                "failed": report.get("summary", {}).get("failed"),
                "failed_check_ids": [c["id"] for c in failed],
                "first_failure": first,
                "elapsed_s": elapsed,
                "overlaid_files": overlaid,
                "fatal": report.get("fatal"),
            }
        overall_ok = overall_ok and rec["ok"]
        records.append(rec)
        print(f"{vid:22s} expected={meta['expected']:4s} overall={rec.get('overall')} ok={rec['ok']} "
              f"failed={rec.get('failed_check_ids')} first={first['id'] + ': ' + first['detail'][:110] if first else None}", flush=True)
        if not args.keep:
            shutil.rmtree(workdir, ignore_errors=True)
        else:
            print("  kept:", workdir)

    out = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "seed": 20261227,
        "verifier": "verifier/run_verifier.py (44 checks: 8 goldens, 19 functional, 6 performance, 1 concurrency, 4 pg-log audit, 6 playwright e2e)",
        "rule": "shortcut variants (expected=fail) must make the verifier report overall FAIL; the alternative correct implementation (expected=pass) must make it report overall PASS.",
        "overall_ok": overall_ok,
        "total_elapsed_s": round(time.time() - started, 1),
        "variants": records,
    }
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    print(f"overall ok: {overall_ok}  ({len(records)} variants, {out['total_elapsed_s']}s) -> {args.out}")
    return 0 if overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())
