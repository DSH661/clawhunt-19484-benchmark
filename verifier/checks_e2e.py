"""Browser E2E checks E01-E06 (Playwright + Chromium against the real frontend).

E01  login through the UI, order list renders (20 rows, pager total matches API)
E02  status filter narrows the list (only shipped rows)
E03  create an order through the form; it appears at the top of the list
E04  open the order detail; actions for the current status are offered
E05  B5: after a status transition in the detail, the list row refreshes (no stale status)
E06  B6: after editing a line quantity and saving, the change persists (UI + API)
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from common import make_check

GROUP = "e2e"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _npm_exe():
    for name in ("npm.cmd", "npm"):
        p = shutil.which(name)
        if p:
            return p
    return None


def _node_exe():
    return shutil.which("node")


def _http_ok(url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


class FrontendServer:
    def __init__(self, target: str, api_base: str, workdir: str):
        self.target = target
        self.api_base = api_base
        self.workdir = workdir
        self.proc = None
        self.log_fh = None
        self.url = None
        self.error = None
        self.prep = {}

    def start(self) -> bool:
        try:
            src = os.path.join(self.target, "frontend")
            if not os.path.isdir(src):
                self.error = f"frontend directory missing: {src}"
                return False
            dst = os.path.join(self.workdir, "frontend")
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__"))
            cache = os.environ.get("VERIFIER_NODE_MODULES_CACHE") or os.path.join(tempfile.gettempdir(), "dispatch_e2e_node_modules")
            if os.path.isdir(cache) and os.path.isdir(os.path.join(cache, "vite")):
                shutil.copytree(cache, os.path.join(dst, "node_modules"))
                self.prep["node_modules"] = f"copied from cache {cache}"
            else:
                npm = _npm_exe()
                if not npm:
                    self.error = "npm not found on PATH"
                    return False
                t0 = time.time()
                r = subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=dst, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, timeout=420)
                self.prep["npm_ci_seconds"] = round(time.time() - t0, 1)
                self.prep["npm_ci_rc"] = r.returncode
                if r.returncode != 0:
                    self.error = "npm ci failed: " + r.stdout.decode("utf-8", "replace")[-800:]
                    return False
                try:
                    shutil.copytree(os.path.join(dst, "node_modules"), cache)
                except Exception:  # noqa: BLE001
                    pass
            node = _node_exe()
            vite_bin = os.path.join(dst, "node_modules", "vite", "bin", "vite.js")
            if not node or not os.path.isfile(vite_bin):
                self.error = f"node or vite missing (node={node}, vite={os.path.isfile(vite_bin)})"
                return False
            port = _free_port()
            env = dict(os.environ)
            env["VITE_API_TARGET"] = self.api_base
            env["BROWSER"] = "none"
            self.log_path = os.path.join(self.workdir, "vite-dev.log")
            self.log_fh = open(self.log_path, "wb")
            self.proc = subprocess.Popen(
                [node, vite_bin, "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
                cwd=dst, env=env, stdout=self.log_fh, stderr=subprocess.STDOUT,
            )
            self.url = f"http://127.0.0.1:{port}"
            deadline = time.time() + 60
            while time.time() < deadline:
                if self.proc.poll() is not None:
                    self.log_fh.flush()
                    self.error = f"vite exited early ({self.proc.returncode}): " + open(self.log_path, "rb").read().decode("utf-8", "replace")[-800:]
                    return False
                if _http_ok(self.url + "/"):
                    self.prep["frontend_url"] = self.url
                    return True
                time.sleep(0.3)
            self.error = "vite dev server did not answer within 60s: " + open(self.log_path, "rb").read().decode("utf-8", "replace")[-800:]
            return False
        except Exception as exc:  # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"
            return False

    def stop(self):
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=8)
            except Exception:  # noqa: BLE001
                try:
                    self.proc.kill()
                except Exception:  # noqa: BLE001
                    pass
        if self.log_fh is not None:
            try:
                self.log_fh.close()
            except Exception:  # noqa: BLE001
                pass


def _launch_browser(p):
    """Launch Chromium: prefer an installed build that exists on this machine.

    Playwright's default path may name a revision that is not downloaded
    (e.g. headless-shell); an installed Chromium build works through CDP.
    Override with $VERIFIER_CHROMIUM if needed.
    """
    cands = []
    if os.environ.get("VERIFIER_CHROMIUM"):
        cands.append(os.environ["VERIFIER_CHROMIUM"])
    try:
        cands.append(p.chromium.executable_path)
    except Exception:  # noqa: BLE001
        pass
    bases = []
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        bases.append(os.environ["PLAYWRIGHT_BROWSERS_PATH"])
    bases.append(os.path.join(os.path.expanduser("~"), "AppData", "Local", "ms-playwright"))
    bases.append(os.path.join(os.path.expanduser("~"), ".cache", "ms-playwright"))
    rels = [
        os.path.join("chrome-win64", "chrome.exe"),
        os.path.join("chrome-win", "chrome.exe"),
        os.path.join("chrome-linux", "chrome"),
        os.path.join("chrome-headless-shell-win64", "chrome-headless-shell.exe"),
        os.path.join("chrome-headless-shell-linux64", "chrome-headless-shell"),
    ]
    for base in bases:
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base), reverse=True):
            for rel in rels:
                cands.append(os.path.join(base, name, rel))
    args = ["--no-sandbox", "--disable-dev-shm-usage"]
    last = None
    seen = set()
    for c in cands:
        if not c or c in seen or not os.path.isfile(c):
            continue
        seen.add(c)
        try:
            return p.chromium.launch(executable_path=c, headless=True, args=args)
        except Exception as exc:  # noqa: BLE001
            last = exc
    try:
        return p.chromium.launch(headless=True, args=args)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"no usable chromium (last={last}; default={exc})") from exc


def _all_fail(reason: str):
    names = [
        ("E01", "UI login + order list renders (20 rows, total matches API)"),
        ("E02", "status filter narrows list to shipped rows"),
        ("E03", "create order through the form; appears at top of list"),
        ("E04", "open order detail; actions for current status offered"),
        ("E05", "B5: list row refreshes after detail status transition"),
        ("E06", "B6: edited line quantity persists after save + reopen"),
    ]
    return [make_check(cid, GROUP, name, False, f"skipped: {reason}") for cid, name in names]


def run_e2e(ctx, frontend: FrontendServer) -> list:
    if not frontend or not frontend.url:
        return _all_fail(frontend.error if frontend else "frontend not started")
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001
        return _all_fail(f"playwright not importable: {exc}")

    names = {
        "E01": "UI login + order list renders (20 rows, total matches API)",
        "E02": "status filter narrows list to shipped rows",
        "E03": "create order through the form; appears at top of list",
        "E04": "open order detail; actions for current status offered",
        "E05": "B5: list row refreshes after detail status transition",
        "E06": "B6: edited line quantity persists after save + reopen",
    }
    res = {}
    alice = ctx.tokens.get("alice") or ctx.login("alice")
    api_total = (ctx.get("/api/orders?page=1&page_size=20", token=alice).body or {}).get("total")

    def record(cid, passed, detail):
        res[cid] = make_check(cid, GROUP, names[cid], passed, detail)

    with sync_playwright() as p:
        browser = None
        try:
            browser = _launch_browser(p)
        except Exception as exc:  # noqa: BLE001
            return _all_fail(f"chromium launch failed: {type(exc).__name__}: {exc}")
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_default_timeout(6000)
        try:
            # ---------------- E01
            try:
                page.goto(frontend.url + "/", wait_until="domcontentloaded")
                page.fill('[data-testid="login-user"]', "alice")
                page.fill('[data-testid="login-pass"]', "secret")
                page.click('[data-testid="login-submit"]')
                page.wait_for_selector('[data-testid="orders-list"]', timeout=8000)
                page.wait_for_function(
                    "() => document.querySelectorAll('[data-testid=\"order-row\"]').length === 20",
                    timeout=8000)
                rows = page.query_selector_all('[data-testid="order-row"]')
                statuses = [r.get_attribute("data-status") for r in rows]
                pager = page.inner_text(".pager")
                problems = []
                if len(rows) != 20:
                    problems.append(f"rows={len(rows)}")
                if any(s is None for s in statuses):
                    problems.append("rows missing data-status")
                if api_total is not None and f"({api_total} orders)" not in pager:
                    problems.append(f"pager {pager!r} does not show ({api_total} orders)")
                record("E01", not problems,
                       f"login ok, rows=20, pager={pager.strip()!r}, api_total={api_total}" + ((" | " + "; ".join(problems)) if problems else ""))
            except Exception as exc:  # noqa: BLE001
                record("E01", False, f"{type(exc).__name__}: {exc}")
                browser.close()
                for cid in ("E02", "E03", "E04", "E05", "E06"):
                    res[cid] = make_check(cid, GROUP, names[cid], False, "skipped: E01 failed")
                return [res[k] for k in sorted(res)]

            # ---------------- E02
            try:
                page.select_option('[data-testid="status-filter"]', "shipped")
                page.wait_for_function(
                    "() => { const r = [...document.querySelectorAll('[data-testid=\"order-row\"]')]; return r.length > 0 && r.every(x => x.getAttribute('data-status') === 'shipped'); }",
                    timeout=6000)
                n_shipped = len(page.query_selector_all('[data-testid="order-row"]'))
                page.select_option('[data-testid="status-filter"]', "")
                page.wait_for_function(
                    "() => document.querySelectorAll('[data-testid=\"order-row\"]').length === 20",
                    timeout=6000)
                record("E02", True, f"filter shipped shows {n_shipped} shipped rows; reset shows 20 rows")
            except Exception as exc:  # noqa: BLE001
                record("E02", False, f"{type(exc).__name__}: {exc}")

            # ---------------- E03
            new_order_id = None
            try:
                page.click('[data-testid="nav-create"]')
                page.wait_for_selector('[data-testid="create-order"]')
                page.fill('[data-testid="customer-name"]', "E2E Frontend Co")
                page.fill('[data-testid="line-product"]', "4")
                page.fill('[data-testid="line-warehouse"]', "1")
                page.fill('[data-testid="line-qty-new"]', "1")
                page.click('[data-testid="create-submit"]')
                page.wait_for_selector('[data-testid="orders-list"]', timeout=8000)
                page.wait_for_function(
                    "() => { const r = document.querySelector('[data-testid=\"order-row\"]'); return r && r.innerText.includes('E2E Frontend Co'); }",
                    timeout=8000)
                first = page.query_selector('[data-testid="order-row"]')
                new_order_id = first.get_attribute("data-order-id")
                st = first.get_attribute("data-status")
                txt = first.inner_text()
                ok = st == "pending" and "E2E Frontend Co" in txt
                record("E03", ok, f"created order {new_order_id}, first row status={st}")
            except Exception as exc:  # noqa: BLE001
                record("E03", False, f"{type(exc).__name__}: {exc}")

            # ---------------- E04
            try:
                if not new_order_id:
                    raise RuntimeError("no order created in E03")
                page.click(f'[data-testid="order-row"][data-order-id="{new_order_id}"]')
                page.wait_for_selector('[data-testid="order-detail"]')
                dstatus = page.inner_text('[data-testid="detail-status"]')
                has_btn = page.query_selector('[data-testid="transition-allocated"]') is not None
                ok = "pending" in dstatus and has_btn
                record("E04", ok, f"detail shows {dstatus!r}, transition-allocated button present={has_btn}")
            except Exception as exc:  # noqa: B001
                record("E04", False, f"{type(exc).__name__}: {exc}")

            # ---------------- E05 (B5)
            try:
                if not new_order_id:
                    raise RuntimeError("no order created in E03")
                if page.query_selector('[data-testid="order-detail"]') is None:
                    page.click(f'[data-testid="order-row"][data-order-id="{new_order_id}"]')
                    page.wait_for_selector('[data-testid="order-detail"]')
                page.click('[data-testid="transition-allocated"]')
                page.wait_for_function(
                    "() => (document.querySelector('[data-testid=\"detail-status\"]')?.innerText || '').includes('allocated')",
                    timeout=6000)
                page.click('[data-testid="back-to-list"]')
                page.wait_for_selector('[data-testid="orders-list"]')
                try:
                    page.wait_for_function(
                        "(id) => { const r = document.querySelector(`[data-testid=\"order-row\"][data-order-id=\"${id}\"]`); return r && r.getAttribute('data-status') === 'allocated'; }",
                        arg=new_order_id, timeout=4000)
                    record("E05", True, f"list row {new_order_id} refreshed to allocated after transition")
                except Exception:  # noqa: BLE001
                    row = page.query_selector(f'[data-testid="order-row"][data-order-id="{new_order_id}"]')
                    st = row.get_attribute("data-status") if row else None
                    record("E05", False, f"list row {new_order_id} still shows status={st!r} after detail transition to allocated (stale list)")
            except Exception as exc:  # noqa: BLE001
                record("E05", False, f"{type(exc).__name__}: {exc}")

            # ---------------- E06 (B6)
            try:
                if not new_order_id:
                    raise RuntimeError("no order created in E03")
                if page.query_selector('[data-testid="order-detail"]') is None:
                    page.click(f'[data-testid="order-row"][data-order-id="{new_order_id}"]')
                    page.wait_for_selector('[data-testid="order-detail"]')
                qty_input = page.query_selector_all('[data-testid="line-qty"]')[0]
                old_qty = int(qty_input.input_value())
                new_qty = old_qty + 1
                qty_input.fill(str(new_qty))
                page.click('[data-testid="save-quantities"]')
                page.wait_for_selector('[data-testid="save-confirmation"]', timeout=6000)
                page.click('[data-testid="back-to-list"]')
                page.wait_for_selector('[data-testid="orders-list"]')
                page.click(f'[data-testid="order-row"][data-order-id="{new_order_id}"]')
                page.wait_for_selector('[data-testid="order-detail"]')
                page.wait_for_selector('[data-testid="line-qty"]')
                reopened = int(page.query_selector_all('[data-testid="line-qty"]')[0].input_value())
                api_order = ctx.get(f"/api/orders/{new_order_id}", token=alice)
                api_qty = None
                if api_order.status == 200 and api_order.body:
                    api_qty = api_order.body["items"][0]["quantity"]
                ok = reopened == new_qty and api_qty == new_qty
                record("E06", ok, f"edited qty {old_qty}->{new_qty}; reopened UI shows {reopened}, API shows {api_qty}")
            except Exception as exc:  # noqa: BLE001
                record("E06", False, f"{type(exc).__name__}: {exc}")
        finally:
            try:
                browser.close()
            except Exception:  # noqa: BLE001
                pass
    return [res[k] for k in sorted(res)]
