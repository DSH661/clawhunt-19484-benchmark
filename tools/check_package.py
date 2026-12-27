#!/usr/bin/env python3
"""Benchmark package self-check (#19484): are the four required parts present and consistent?

Usage (from anywhere):
    python tools/check_package.py                # check + write package-report.json
    python tools/check_package.py --no-write     # check only, do not touch package-report.json

Four parts:
    1. task          task statement (TASK.md) + baseline/repro docs + initial workspace
                     (FastAPI backend, React frontend, seed, contract + bug tests, bench, Docker/Make/native scripts)
    2. solution      reference workspace + reference-solution.patch + DESIGN.md + BENCHMARKS.md
    3. verification  rubric + independent verifier + goldens + 7 shortcut variants + 1 alternative
                     + reports + evidence + discrimination report
    4. provenance    README, SOURCES, LICENSE, THIRD-PARTY, UNIQUENESS, tools, reproducible logs, MANIFEST

Output
    stdout: one line per part, summary line "4/4 parts present" (or "N/4 parts present"), then
            the MANIFEST.sha256 verification line when the manifest exists.
    file:   package-report.json (deterministic: no timestamps, sorted checks; safe to re-run
            after MANIFEST.sha256 was generated without changing the report's own bytes).

Exit code 0 iff all four parts are present/consistent (and the manifest verifies, if present).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_NAME = "package-report.json"
MANIFEST_NAME = "MANIFEST.sha256"
TITLE = "Dispatch Desk full-stack bug-fixing benchmark (#19484)"
SEED = 20261227
EXCLUDED_DIRS = {"node_modules", "__pycache__", ".pytest_cache", ".git", ".venv", "venv"}
EXCLUDED_FILES = {REPORT_NAME, MANIFEST_NAME, ".DS_Store", "Thumbs.db"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".db"}

EXPECTED_GROUPS = {"goldens": 8, "functional": 19, "performance": 6, "concurrency": 1, "audit": 4, "e2e": 6}
EXPECTED_TOTAL_CHECKS = 44
EXPECTED_IDS = (
    [f"G{i:02d}" for i in range(1, 9)]
    + [f"F{i:02d}" for i in range(1, 20)]
    + [f"P{i:02d}" for i in range(1, 7)]
    + ["C01"]
    + [f"A{i:02d}" for i in range(1, 5)]
    + [f"E{i:02d}" for i in range(1, 7)]
)
# checks that must FAIL on the initial (defective) workspace and PASS on the reference
REQUIRED_INITIAL_FAILURES = [
    "G07", "F14", "F15", "F17", "F19", "P01", "P03", "P05", "C01", "A02", "A03", "A04", "E05", "E06",
]
VARIANT_IDS = ["S1-no-ownership", "S2-python-dashboard", "S3-response-cache", "S4-utc-bucket",
               "S5-float-money", "S6-backend-only", "S7-unlocked-stock", "ALT-raw-sql"]
SHORTCUT_IDS = VARIANT_IDS[:7]
PATCH_FILES = [
    "app/money.py",
    "app/auth.py",
    "app/services.py",
    "app/routers/orders.py",
    "app/routers/warehouses.py",
    "frontend/src/App.tsx",
    "frontend/src/components/OrderDetail.tsx",
]

TEST_FILES = [
    "README.md", "requirements.txt", "requirements-dev.txt", "pytest.ini", "Makefile", "Dockerfile",
    "docker-compose.yml", ".gitattributes", ".gitignore", "app/__init__.py", "app/main.py",
    "app/config.py", "app/db.py", "app/models.py", "app/money.py", "app/auth.py", "app/services.py",
    "app/schemas.py", "app/seed.py", "app/routers/__init__.py", "app/routers/auth.py",
    "app/routers/orders.py", "app/routers/warehouses.py", "scripts/bench.py", "scripts/ensure_db.py",
    "scripts/native_pg.ps1", "scripts/native_pg.sh", "tests/__init__.py", "tests/conftest.py",
    "tests/test_contracts.py", "tests/test_bugs.py", "frontend/package.json", "frontend/package-lock.json",
    "frontend/vite.config.ts", "frontend/tsconfig.json", "frontend/index.html", "frontend/src/main.tsx",
    "frontend/src/App.tsx", "frontend/src/api.ts", "frontend/src/types.ts", "frontend/src/styles.css",
    "frontend/src/components/OrdersList.tsx", "frontend/src/components/OrderDetail.tsx",
    "frontend/src/components/CreateOrder.tsx", "frontend/src/components/Dashboard.tsx",
]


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


def iter_package_files():
    files = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if is_excluded(rel):
            continue
        files.append(rel)
    files.sort(key=lambda r: r.as_posix())
    return files


def read_text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def load_json(rel: str):
    return json.loads(read_text(rel))


class Part:
    def __init__(self, pid: str, title: str):
        self.id = pid
        self.title = title
        self.checks = []

    def file(self, rel: str, *, min_bytes: int = 1):
        p = ROOT / rel
        ok = p.is_file() and p.stat().st_size >= min_bytes
        detail = f"{p.stat().st_size} bytes" if p.is_file() else "missing"
        self.checks.append({"item": rel, "ok": bool(ok), "detail": detail})
        return ok

    def glob(self, pattern: str, *, min_count: int, min_bytes: int = 1):
        files = sorted(p for p in ROOT.glob(pattern) if p.is_file() and p.stat().st_size >= min_bytes)
        ok = len(files) >= min_count
        names = [p.relative_to(ROOT).as_posix() for p in files]
        detail = f"{len(files)} file(s) matched {pattern}"
        self.checks.append({"item": f"glob:{pattern}", "ok": bool(ok), "detail": detail})
        return files

    def text(self, item: str, ok: bool, detail: str):
        self.checks.append({"item": item, "ok": bool(ok), "detail": detail})
        return bool(ok)

    @property
    def present(self) -> bool:
        return bool(self.checks) and all(c["ok"] for c in self.checks)

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "present": self.present,
            "checks_total": len(self.checks),
            "checks_passed": sum(1 for c in self.checks if c["ok"]),
            "failed": [c["item"] for c in self.checks if not c["ok"]],
            "checks": self.checks,
        }


def check_workspace(part: Part, root_rel: str):
    for rel in TEST_FILES:
        min_bytes = 20
        if rel.endswith("package-lock.json"):
            min_bytes = 1000
        elif rel in ("__init__.py", "tests/__init__.py", "app/__init__.py", "app/routers/__init__.py"):
            min_bytes = 0
        part.file(f"{root_rel}/{rel}", min_bytes=min_bytes)


def verify_task(part: Part):
    part.file("task/TASK.md", min_bytes=6000)
    task = read_text("task/TASK.md")
    for token in ("B1", "B2", "B3", "B4", "B5", "B6", "X-Query-Count", "ASIA" if False else "Asia/Shanghai"):
        part.text(f"TASK.md mentions {token}", token in task, "found" if token in task else "missing")
    part.file("task/docs/baseline.md", min_bytes=1500)
    part.file("task/docs/repro.md", min_bytes=1500)
    check_workspace(part, "task/initial")
    seed = read_text("task/initial/app/seed.py")
    part.text("seed.py declares SEED = 20261227", "SEED = 20261227" in seed, "deterministic seed")
    part.text("seed.py has no real PII markers", "password" not in seed.lower(), "synthetic users only")


def verify_solution(part: Part):
    check_workspace(part, "solution/reference")
    part.file("solution/reference-solution.patch", min_bytes=3000)
    part.file("solution/DESIGN.md", min_bytes=1500)
    part.file("solution/BENCHMARKS.md", min_bytes=1000)
    patch = read_text("solution/reference-solution.patch")
    for rel in PATCH_FILES:
        part.text(f"patch touches {rel}", rel in patch, "diff entry present" if rel in patch else "missing from patch")
    # the reference must actually differ from the initial workspace on the fixed files
    for rel in PATCH_FILES:
        a = (ROOT / "task/initial" / rel).read_bytes()
        b = (ROOT / "solution/reference" / rel).read_bytes()
        part.text(f"reference differs from initial: {rel}", a != b, "fixed" if a != b else "identical to defective initial")
    # and must be identical everywhere else (no accidental change)
    same = []
    for p in sorted((ROOT / "task/initial").rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT / "task/initial").as_posix()
        if rel in PATCH_FILES or "__pycache__" in rel or rel.endswith(".pyc"):
            continue
        q = ROOT / "solution/reference" / rel
        if not q.is_file() or q.read_bytes() != p.read_bytes():
            same.append(rel)
    part.text("reference differs from initial only on the fixed files", not same, f"unexpected diffs: {same}" if same else "clean")


def verify_verification(part: Part):
    for rel in ("verifier/run_verifier.py", "verifier/common.py", "verifier/checks_goldens.py",
                "verifier/checks_functional.py", "verifier/checks_perf.py", "verifier/checks_concurrency.py",
                "verifier/checks_audit.py", "verifier/checks_e2e.py", "verifier/check_discrimination.py",
                "verifier/requirements.txt", "verifier/goldens.json", "verifier/report.json",
                "verifier/initial-report.json", "verifier/discrimination-report.json",
                "rubric.md", "rubric.json"):
        part.file(rel, min_bytes=100)
    # independence: the verifier must never import target code
    for rel in ("verifier/run_verifier.py", "verifier/common.py", "verifier/checks_functional.py",
                "verifier/checks_perf.py", "verifier/checks_concurrency.py", "verifier/checks_audit.py",
                "verifier/checks_goldens.py", "verifier/checks_e2e.py"):
        txt = read_text(rel)
        bad = re.search(r"^\s*(from\s+app\b|import\s+app\b)", txt, re.M)
        part.text(f"verifier independent: {rel}", bad is None, "no import of target code" if bad is None else f"imports target: {bad.group(0)}")
    # reports
    ref = load_json("verifier/report.json")
    ini = load_json("verifier/initial-report.json")
    part.text("reference report overall PASS", ref.get("overall") == "PASS", f"overall={ref.get('overall')}")
    part.text("reference report 44/44", ref.get("summary", {}).get("total") == EXPECTED_TOTAL_CHECKS and ref.get("summary", {}).get("failed") == 0,
              f"passed={ref.get('summary', {}).get('passed')}/{ref.get('summary', {}).get('total')}")
    ref_ids = [c["id"] for c in ref.get("checks", [])]
    part.text("reference report has the 44 expected check ids", ref_ids == EXPECTED_IDS, f"{len(ref_ids)} ids")
    ref_groups = ref.get("summary", {}).get("groups", {})
    part.text("reference report groups match", {k: v["total"] for k, v in ref_groups.items()} == EXPECTED_GROUPS,
              json.dumps({k: v["total"] for k, v in ref_groups.items()}, sort_keys=True))
    part.text("initial report overall FAIL", ini.get("overall") == "FAIL", f"overall={ini.get('overall')}")
    ini_failed = {c["id"] for c in ini.get("checks", []) if not c["passed"]}
    missing = [cid for cid in REQUIRED_INITIAL_FAILURES if cid not in ini_failed]
    part.text("initial report fails every defect-discriminating check", not missing,
              f"{len(ini_failed)} failed; missing={missing}" if missing else f"{len(ini_failed)} failed incl. all required")
    part.text("initial report passes at least 20 checks (not a broken workspace)",
              ini.get("summary", {}).get("passed", 0) >= 20, f"passed={ini.get('summary', {}).get('passed')}")
    for vid in VARIANT_IDS:
        part.file(f"verifier/variants/{vid}/variant.json", min_bytes=40)
    part.glob("verifier/variants/*/files/**/*", min_count=8)
    disc = load_json("verifier/discrimination-report.json")
    part.text("discrimination overall_ok", disc.get("overall_ok") is True, f"overall_ok={disc.get('overall_ok')}")
    by_id = {v["id"]: v for v in disc.get("variants", [])}
    for vid in SHORTCUT_IDS:
        v = by_id.get(vid, {})
        part.text(f"shortcut {vid} fails", v.get("overall") == "FAIL" and v.get("ok") is True,
                  f"overall={v.get('overall')} failed_checks={v.get('failed_check_ids')}")
    alt = by_id.get("ALT-raw-sql", {})
    part.text("alternative implementation passes", alt.get("overall") == "PASS" and alt.get("ok") is True,
              f"overall={alt.get('overall')} passed={alt.get('passed')}")
    for rel in ("verifier/evidence/checks-reference.json", "verifier/evidence/checks-initial.json",
                "verifier/evidence/bench-reference.json", "verifier/evidence/bench-initial.json"):
        part.file(rel, min_bytes=200)
    # goldens consistency
    g = load_json("verifier/goldens.json")
    part.text("goldens contain G01-G08", sorted(g) == [f"G{i:02d}" for i in range(1, 9)], f"{sorted(g)}")
    # rubric decidable yes/no items with check ids
    rub = read_text("rubric.md")
    part.text("rubric covers AC1-AC5", all(x in rub for x in ("AC1", "AC2", "AC3", "AC4", "AC5")), "AC1-AC5 present")
    part.text("rubric.json parses with 5 criteria", len(load_json("rubric.json").get("acceptance_criteria", [])) == 5, "5 criteria")


def verify_provenance(part: Part):
    part.file("README.md", min_bytes=1500)
    part.file("SOURCES.md", min_bytes=400)
    part.file("LICENSE", min_bytes=800)
    part.file("THIRD-PARTY.md", min_bytes=600)
    part.file("UNIQUENESS.md", min_bytes=400)
    part.file("tools/check_package.py", min_bytes=3000)
    part.file("tools/make_manifest.py", min_bytes=1000)
    lic = read_text("LICENSE")
    lic_norm = " ".join(lic.lower().split())
    part.text("LICENSE is MIT", "MIT License" in lic and "Permission is hereby granted" in lic, "MIT text present")
    part.text("LICENSE grants AI training/evaluation/rewriting",
              "machine learning" in lic_norm and "training" in lic_norm and "rewrite" in lic_norm,
              "explicit AI grant present")
    src = read_text("SOURCES.md")
    part.text("SOURCES states synthetic data, no PII", "synthetic" in src.lower() and "no real" in src.lower(), "synthetic + no real data")
    logs = {
        "logs/pytest.log": ["failed", "passed"],
        "logs/pytest-reference.log": ["passed"],
        "logs/verifier-initial.log": ["overall: FAIL", "passed,"],
        "logs/verifier-reference.log": ["overall: PASS", "44/44 passed, 0 failed"],
        "logs/discrimination.log": ["overall ok: True"],
        "logs/initial-bench.log": ["all within budget: False"],
        "logs/reference-bench.log": ["all within budget: True"],
        "logs/check_package.log": ["parts present"],
        "logs/clean-repro.log": ["clean-repro"],
    }
    for rel, needles in logs.items():
        if not (ROOT / rel).is_file():
            part.checks.append({"item": rel, "ok": False, "detail": "missing"})
            continue
        txt = read_text(rel)
        miss = [n for n in needles if n not in txt]
        part.checks.append({"item": rel, "ok": not miss, "detail": "ok" if not miss else f"missing {miss}"})


def verify_manifest() -> tuple[bool, str]:
    mp = ROOT / MANIFEST_NAME
    if not mp.is_file():
        return False, "manifest: absent"
    actual = [ln for ln in mp.read_text(encoding="utf-8").splitlines() if ln.strip()]
    exp_map = {}
    for rel in iter_package_files():
        exp_map[rel.as_posix()] = sha256_file(ROOT / rel)
    act_map = {}
    for ln in actual:
        try:
            h, name = ln.split("  ", 1)
        except ValueError:
            return False, "manifest: malformed line"
        act_map[name] = h
    if exp_map == act_map:
        return True, f"manifest: ok ({len(act_map)} files)"
    missing = sorted(set(exp_map) - set(act_map))
    extra = sorted(set(act_map) - set(exp_map))
    changed = sorted(k for k in set(exp_map) & set(act_map) if exp_map[k] != act_map[k])
    return False, f"manifest: MISMATCH missing={missing[:5]} extra={extra[:5]} changed={changed[:5]}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-write", action="store_true", help="do not touch package-report.json")
    args = ap.parse_args()

    parts = [
        Part("1", "task: task statement + docs + initial workspace"),
        Part("2", "solution: reference workspace + patch + design + benchmarks"),
        Part("3", "verification: rubric + independent verifier + goldens + variants + reports"),
        Part("4", "provenance: README/SOURCES/LICENSE/THIRD-PARTY/UNIQUENESS + tools + logs"),
    ]
    verify_task(parts[0])
    verify_solution(parts[1])
    verify_verification(parts[2])
    verify_provenance(parts[3])

    present = sum(1 for p in parts if p.present)
    for p in parts:
        state = "OK" if p.present else "MISSING"
        print(f"part {p.id} {p.title}: {state} ({sum(1 for c in p.checks if c['ok'])}/{len(p.checks)} checks)")
        for c in p.checks:
            if not c["ok"]:
                print(f"    FAILED: {c['item']} -> {c['detail']}")
    print(f"{present}/4 parts present")

    manifest_ok, manifest_msg = verify_manifest()
    print(manifest_msg)

    report = {
        "schema_version": 1,
        "title": TITLE,
        "seed": SEED,
        "parts_present": present,
        "parts_total": 4,
        "all_present": present == 4,
        "manifest": {"file": MANIFEST_NAME, "files": len(iter_package_files())},
        "parts": [p.to_dict() for p in parts],
        "totals": {
            "checks": sum(len(p.checks) for p in parts),
            "passed": sum(sum(1 for c in p.checks if c["ok"]) for p in parts),
            "failed": sum(sum(1 for c in p.checks if not c["ok"]) for p in parts),
        },
        "expected_check_ids": EXPECTED_IDS,
        "variant_ids": VARIANT_IDS,
    }
    if not args.no_write:
        rp = ROOT / REPORT_NAME
        rp.write_text(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")

    ok = present == 4 and (manifest_ok or manifest_msg == "manifest: absent")
    if manifest_msg.startswith("manifest: MISMATCH"):
        ok = False
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
