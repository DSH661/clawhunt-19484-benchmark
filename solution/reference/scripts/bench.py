"""Benchmark the Dispatch Desk API query counts and latency.

Usage: python scripts/bench.py [--host HOST] [--port PORT]
"""
import argparse
import json
import statistics
import sys
import time
import urllib.request

ENDPOINTS = [
    ("GET", "/api/health", None, None),
    ("GET", "/api/orders?page=1&page_size=20", None, None),
    ("GET", "/api/orders?page=1&page_size=20&status=shipped", None, None),
    ("GET", "/api/orders/1", None, None),
    ("GET", "/api/dashboard", None, None),
    ("GET", "/api/warehouses", None, None),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--token", default=None, help="bearer token")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()

    base = f"http://{args.host}:{args.port}"
    results = []
    for _ in range(args.rounds):
        for method, path, _, _ in ENDPOINTS:
            req = urllib.request.Request(base + path, method=method)
            if args.token:
                req.add_header("Authorization", f"Bearer {args.token}")
            t0 = time.perf_counter()
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    body = resp.read()
                    qc = resp.headers.get("X-Query-Count")
                    status = resp.status
            except urllib.error.HTTPError as exc:
                status = exc.code
                qc = exc.headers.get("X-Query-Count") if exc.headers else None
                body = exc.read()
            elapsed_ms = (time.perf_counter() - t0) * 1000
            results.append(
                {
                    "method": method,
                    "path": path,
                    "status": status,
                    "queries": int(qc) if qc is not None else None,
                    "elapsed_ms": round(elapsed_ms, 2),
                    "bytes": len(body),
                }
            )
    print(json.dumps({"rounds": args.rounds, "results": results}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
