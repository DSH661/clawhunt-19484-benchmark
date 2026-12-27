#!/usr/bin/env python3
"""Regenerate MANIFEST.sha256 for the #19484 benchmark package (deterministic, sorted).

Covers every regular file in the package except MANIFEST.sha256 itself,
package-report.json and build junk (node_modules/, __pycache__/, .pytest_cache/,
.git/, *.pyc, *.pyo, *.db, .DS_Store, Thumbs.db). logs/ ARE covered, so the
intended order is:

    1. python verifier/run_verifier.py ...          (final reports + evidence)
    2. python tools/check_package.py                (writes package-report.json)
    3. python tools/make_manifest.py                (writes MANIFEST.sha256)
    4. python tools/check_package.py --no-write     (re-verifies the manifest)

Line format: "<sha256>  <posix-relative-path>\\n", sorted by relative path.

Usage (from anywhere):
    python tools/make_manifest.py            # write MANIFEST.sha256
    python tools/make_manifest.py --check    # verify existing MANIFEST.sha256, exit 1 on mismatch
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_NAME = "MANIFEST.sha256"
EXCLUDED_DIRS = {"node_modules", "__pycache__", ".pytest_cache", ".git", ".venv", "venv"}
EXCLUDED_FILES = {MANIFEST_NAME, "package-report.json", ".DS_Store", "Thumbs.db"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".db"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_excluded(rel: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in rel.parts[:-1]):
        return True
    if rel.name in EXCLUDED_FILES or rel.suffix in EXCLUDED_SUFFIXES:
        return True
    return False


def package_files():
    out = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if is_excluded(rel):
            continue
        out.append(rel)
    out.sort(key=lambda r: r.as_posix())
    return out


def build_lines():
    return [f"{sha256_file(ROOT / rel)}  {rel.as_posix()}" for rel in package_files()]


def main():
    ap = argparse.ArgumentParser(description="Generate or check MANIFEST.sha256")
    ap.add_argument("--check", action="store_true", help="verify MANIFEST.sha256 instead of writing it")
    args = ap.parse_args()

    mp = ROOT / MANIFEST_NAME
    if args.check:
        if not mp.is_file():
            print("manifest: MISSING")
            sys.exit(1)
        expected = build_lines()
        actual = [ln for ln in mp.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if expected == actual:
            print(f"manifest: ok ({len(actual)} files)")
            sys.exit(0)
        exp_map = {ln.split("  ", 1)[1]: ln.split("  ", 1)[0] for ln in expected}
        act_map = {ln.split("  ", 1)[1]: ln.split("  ", 1)[0] for ln in actual}
        missing = sorted(set(exp_map) - set(act_map))
        extra = sorted(set(act_map) - set(exp_map))
        changed = sorted(k for k in set(exp_map) & set(act_map) if exp_map[k] != act_map[k])
        print(f"manifest: MISMATCH missing={missing[:5]} extra={extra[:5]} changed={changed[:5]}")
        sys.exit(1)
    lines = build_lines()
    mp.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"manifest written: {len(lines)} files -> {mp}")


if __name__ == "__main__":
    main()
