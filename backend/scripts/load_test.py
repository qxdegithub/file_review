#!/usr/bin/env python3
"""Concurrent black-box workload against an explicitly approved test environment.

The script intentionally requires --confirm-write because every successful request
creates a review in the target system.
"""

from __future__ import annotations

import argparse
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from statistics import mean

import httpx


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = max(0, min(len(ordered) - 1, math.ceil(len(ordered) * ratio) - 1))
    return ordered[position]


def login(client: httpx.Client, base_url: str, email: str, password: str) -> dict[str, str]:
    response = client.post(
        f"{base_url}/api/auth/login",
        json={"email": email, "password": password},
    )
    response.raise_for_status()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def worker(
    *,
    base_url: str,
    email: str,
    password: str,
    content: bytes,
    worker_index: int,
    request_count: int,
    stop_at: float | None,
    ramp_delay: float,
    timeout: float,
) -> tuple[list[float], list[str]]:
    if ramp_delay > 0:
        time.sleep(ramp_delay * worker_index)
    latencies: list[float] = []
    errors: list[str] = []
    completed = 0
    with httpx.Client(timeout=timeout) as client:
        try:
            headers = login(client, base_url, email, password)
        except Exception as exc:
            return [], [f"worker-{worker_index}: login failed: {exc}"]
        while completed < request_count or stop_at is not None:
            if stop_at is not None and time.perf_counter() >= stop_at:
                break
            started = time.perf_counter()
            try:
                response = client.post(
                    f"{base_url}/api/reviews",
                    headers=headers,
                    files={
                        "file": (
                            f"load-{worker_index}-{completed}.txt",
                            content,
                            "text/plain",
                        )
                    },
                    data={
                        "title": f"load-{worker_index}-{completed}",
                        "pack": "contract",
                    },
                )
                elapsed_ms = (time.perf_counter() - started) * 1000
                latencies.append(elapsed_ms)
                if response.status_code != 201:
                    errors.append(
                        f"worker-{worker_index} request-{completed}: "
                        f"HTTP {response.status_code} {response.text[:240]}"
                    )
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - started) * 1000
                latencies.append(elapsed_ms)
                errors.append(
                    f"worker-{worker_index} request-{completed}: "
                    f"{type(exc).__name__}: {exc}"
                )
            completed += 1
    return latencies, errors


def main() -> int:
    parser = argparse.ArgumentParser(description="File Review API load/concurrency/soak driver")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="alice@demo.local")
    parser.add_argument("--password", default="demo-password")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--requests-per-worker", type=int, default=5)
    parser.add_argument(
        "--duration-seconds",
        type=float,
        default=0,
        help="When greater than zero, ignore request count and run until the deadline.",
    )
    parser.add_argument("--ramp-seconds", type=float, default=0)
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--file", type=Path, help="Optional .txt workload file")
    parser.add_argument(
        "--confirm-write",
        action="store_true",
        help="Required acknowledgement that requests create persistent reviews.",
    )
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()

    if not args.confirm_write:
        parser.error("--confirm-write is required because this test writes review records")
    if args.workers < 1 or args.requests_per_worker < 1:
        parser.error("workers and requests-per-worker must be positive")

    base_url = args.base_url.rstrip("/")
    with httpx.Client(timeout=args.timeout) as client:
        health = client.get(f"{base_url}/health")
        health.raise_for_status()

    content = (
        args.file.read_bytes()
        if args.file
        else (
            "甲方（委托方）：负载测试甲方\n"
            "乙方（受托方）：负载测试乙方\n"
            "合同包含违约责任、争议解决和保密条款。付款期限为三十日。"
        ).encode("utf-8")
    )
    stop_at = time.perf_counter() + args.duration_seconds if args.duration_seconds > 0 else None
    suite_started = time.perf_counter()
    all_latencies: list[float] = []
    all_errors: list[str] = []
    lock = threading.Lock()

    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = [
            executor.submit(
                worker,
                base_url=base_url,
                email=args.email,
                password=args.password,
                content=content,
                worker_index=index,
                request_count=args.requests_per_worker,
                stop_at=stop_at,
                ramp_delay=args.ramp_seconds,
                timeout=args.timeout,
            )
            for index in range(args.workers)
        ]
        for future in as_completed(futures):
            latencies, errors = future.result()
            with lock:
                all_latencies.extend(latencies)
                all_errors.extend(errors)

    elapsed = time.perf_counter() - suite_started
    report = {
        "base_url": base_url,
        "workers": args.workers,
        "mode": "soak" if args.duration_seconds > 0 else "fixed",
        "elapsed_seconds": round(elapsed, 3),
        "requests": len(all_latencies),
        "successes": len(all_latencies) - len(all_errors),
        "errors": len(all_errors),
        "throughput_rps": round(len(all_latencies) / elapsed, 3) if elapsed else 0,
        "latency_ms": {
            "min": round(min(all_latencies), 2) if all_latencies else 0,
            "mean": round(mean(all_latencies), 2) if all_latencies else 0,
            "p50": round(percentile(all_latencies, 0.50), 2),
            "p95": round(percentile(all_latencies, 0.95), 2),
            "p99": round(percentile(all_latencies, 0.99), 2),
            "max": round(max(all_latencies), 2) if all_latencies else 0,
        },
        "error_samples": all_errors[:20],
    }
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    print(serialized)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(serialized + "\n", encoding="utf-8")
    return 0 if not all_errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
