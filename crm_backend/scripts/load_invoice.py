#!/usr/bin/env python3
"""
Issue invoices at a chosen concurrency and print p50 and p95.

The invoice button is the money path and the only write in the product that
serialises on a per-workspace row: the serial comes from
``UPDATE tenants SET next_invoice_serial = ... RETURNING``, which holds that
row until the transaction commits, because a gap-free GST series is the whole
point of it. That means concurrent issues *in one workspace* queue behind each
other by design, and a number measured once, informally, tells you nothing
about where the ceiling is.

So this script exists to make the measurement repeatable:

    python scripts/load_invoice.py --base-url http://localhost:8000 \\
        --token "$TOKEN" --contact-id 5 --levels 1,8,30,64 --per-level 64

What it prints for each level: requests, failures, p50, p95, p99, and issues
per second. It also checks the thing a load test can quietly break - the
series. Every number issued in a run has to be distinct and consecutive, and
the script says so, because a fast invoice with a gap in the serials is worse
than a slow one.

Two shapes are worth measuring and they answer different questions:

* one workspace (``--workspaces 1``) is the serialisation ceiling: how many
  invoices per second one workspace can issue, and how long the last caller
  waits behind the queue.
* several workspaces (``--targets targets.json``) is the realistic shape: 30
  people using the product at once are 30 workspaces far more often than 30
  people in one. Different workspaces never touch the same counter row, so
  this number should barely move.

``--targets`` takes a JSON list of ``{"token": "...", "contact_id": 5}``; the
run spreads callers over those targets round-robin.

What it measured on 15 Dec 2026, on a two-core development box with the demo
database, one uvicorn worker, 64 requests per level:

    concurrency   1   p50   13.8ms   p95   15.2ms   69.7/s
    concurrency   8   p50  118.7ms   p95  166.7ms   63.4/s
    concurrency  30   p50  430.8ms   p95 1060.4ms   54.2/s
    concurrency  64   p50  843.3ms   p95 1148.7ms   54.1/s

The point of those numbers is what did *not* change them. Thirty concurrent
issues spread over five workspaces, which never touch the same counter row,
came out at p95 659-1062ms and about 50/s - the same ceiling. Turning
synchronous_commit off, which removes the commit flush, moved nothing: 66/s.
Giving the API four workers made it worse (p95 2216ms, 28/s), which is what
per-worker connection pools against a fixed server connection limit look like.
So the serial row lock is not what these numbers are made of: they are one
database instance's ceiling on this hardware, around 50-70 invoices a second.
Re-measure on the host that will run it, because its disk and CPU are the
unknowns, and keep DB_POOL_SIZE multiplied by the worker count under the
database's connection limit.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from dataclasses import dataclass, field
from typing import Iterable, Optional

import httpx


@dataclass
class Level:
    concurrency: int
    latencies: list[float] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    numbers: list[tuple[int, str]] = field(default_factory=list)
    started: float = 0.0
    finished: float = 0.0

    @property
    def seconds(self) -> float:
        return max(self.finished - self.started, 1e-6)

    def percentile(self, pct: float) -> float:
        if not self.latencies:
            return float("nan")
        ordered = sorted(self.latencies)
        index = min(int(round((pct / 100) * (len(ordered) - 1))), len(ordered) - 1)
        return ordered[index]

    def report(self) -> dict:
        return {
            "concurrency": self.concurrency,
            "requests": len(self.latencies) + len(self.failures),
            "ok": len(self.latencies),
            "failed": len(self.failures),
            "p50_ms": round(self.percentile(50) * 1000, 1),
            "p95_ms": round(self.percentile(95) * 1000, 1),
            "p99_ms": round(self.percentile(99) * 1000, 1),
            "max_ms": round(max(self.latencies) * 1000, 1) if self.latencies else None,
            "per_second": round(len(self.latencies) / self.seconds, 2),
            "first_failure": self.failures[0] if self.failures else None,
        }


def _body(contact_id: int) -> dict:
    """One invoice line, priced so the tax has something to round."""
    return {
        "contact_id": contact_id,
        "items": [
            {
                "description": "Load test line",
                "quantity": "1",
                "unit_price": "100.00",
                "hsn_sac": "9983",
                "unit": "hour",
                "tax_rate_bp": 1800,
            }
        ],
    }


async def _one(client: httpx.AsyncClient, base: str, token: str, contact_id: int, level: Level, gate: asyncio.Semaphore) -> None:
    async with gate:
        started = time.perf_counter()
        try:
            response = await client.post(
                f"{base}/v1/api/finance/invoices/issue",
                json=_body(contact_id),
                headers={"Authorization": f"Bearer {token}"},
                timeout=120.0,
            )
        except Exception as exc:  # noqa: BLE001 - the failure text is the point
            level.failures.append(f"{type(exc).__name__}: {exc}")
            return
        level.latencies.append(time.perf_counter() - started)
        if response.status_code != 201:
            level.failures.append(f"{response.status_code} {response.text[:160]}")
            return
        try:
            payload = response.json()
            level.numbers.append((int(payload.get("tenant_id") or 0), payload.get("invoice_number", "")))
        except ValueError:
            level.failures.append("201 without JSON")


async def run_level(base: str, targets: list[dict], concurrency: int, total: int) -> Level:
    level = Level(concurrency=concurrency)
    gate = asyncio.Semaphore(concurrency)
    limits = httpx.Limits(max_connections=concurrency + 8, max_keepalive_connections=concurrency + 8)
    async with httpx.AsyncClient(limits=limits) as client:
        level.started = time.perf_counter()
        tasks = []
        for index in range(total):
            target = targets[index % len(targets)]
            tasks.append(_one(client, base, target["token"], target["contact_id"], level, gate))
        await asyncio.gather(*tasks)
        level.finished = time.perf_counter()
    return level


def series_problem(numbers: Iterable[str], tenant_id: Optional[int] = None) -> Optional[str]:
    """
    A gap or a repeat in the serials a run issued.

    The serial is the compliance artefact: a duplicate is two documents with
    one number, and a gap is a number an auditor will ask about. Both are worth
    failing a load test over, which is why this is checked rather than assumed.
    """
    serials = []
    for number in numbers:
        if not number:
            continue
        try:
            serials.append(int(number.rsplit("/", 1)[-1]))
        except (ValueError, IndexError):
            return f"unreadable invoice number {number!r}"
    if not serials:
        return None
    if len(set(serials)) != len(serials):
        return "the same serial was issued twice"
    ordered = sorted(serials)
    if ordered != list(range(ordered[0], ordered[0] + len(ordered))):
        missing = sorted(set(range(ordered[0], ordered[-1] + 1)) - set(ordered))
        return f"gap in the series: {missing[:10]}"
    return None


async def main_async(args: argparse.Namespace) -> int:
    targets = [{"token": args.token, "contact_id": args.contact_id}]
    if args.targets:
        with open(args.targets, encoding="utf-8") as handle:
            targets = json.load(handle)
        if not targets:
            print("--targets held no targets", file=sys.stderr)
            return 2

    levels = [int(part) for part in args.levels.split(",") if part.strip()]
    reports = []
    problems = []
    for concurrency in levels:
        level = await run_level(args.base_url.rstrip("/"), targets, concurrency, args.per_level)
        report = level.report()
        report["workspaces"] = len(targets)
        reports.append(report)
        # A series is per workspace: five workspaces each starting at 1 is five
        # correct series, not four duplicates.
        by_workspace: dict[int, list[str]] = {}
        for tenant_id, number in level.numbers:
            by_workspace.setdefault(tenant_id, []).append(number)
        for tenant_id, numbers in sorted(by_workspace.items()):
            problem = series_problem(numbers)
            if problem:
                problems.append(f"concurrency {concurrency}, workspace {tenant_id}: {problem}")
        print(
            f"concurrency {concurrency:>3}  "
            f"n={report['requests']:>4}  failed={report['failed']:>3}  "
            f"p50={report['p50_ms']:>7}ms  p95={report['p95_ms']:>7}ms  "
            f"p99={report['p99_ms']:>7}ms  {report['per_second']:>6}/s"
            + (f"  first failure: {report['first_failure']}" if report["first_failure"] else "")
        )

    if args.json:
        print(json.dumps({"levels": reports, "series_problems": problems}, indent=1))
    if problems:
        for problem in problems:
            print(f"SERIES: {problem}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--token", help="bearer token for a single-workspace run")
    parser.add_argument("--contact-id", type=int, help="contact to invoice in a single-workspace run")
    parser.add_argument("--targets", help="JSON list of {token, contact_id} to spread callers over workspaces")
    parser.add_argument("--levels", default="1,8,30,64", help="concurrency levels, comma separated")
    parser.add_argument("--per-level", type=int, default=64, help="requests per level")
    parser.add_argument("--json", action="store_true", help="also print machine-readable results")
    args = parser.parse_args()
    if not args.targets and (not args.token or not args.contact_id):
        parser.error("give either --targets, or --token and --contact-id")
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
