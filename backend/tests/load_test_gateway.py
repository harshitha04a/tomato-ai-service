"""Manual 50-concurrent-stream smoke test for the deployed/local gateway.

Run from repository root:
  $env:TOMATO_API_KEY='...'
  $env:TOMATO_BASE_URL='http://127.0.0.1:8000'
  python backend/tests/load_test_gateway.py

This measures end-to-end streaming latency, not pure gateway overhead.
"""
import asyncio
import os
import statistics
import time
from datetime import datetime, timezone

import httpx

BASE_URL = os.getenv("TOMATO_BASE_URL", "http://127.0.0.1:8000")
API_KEY = os.environ["TOMATO_API_KEY"]
TOTAL = int(os.getenv("TOMATO_TOTAL_REQUESTS", "50"))
CONCURRENCY = int(os.getenv("TOMATO_CONCURRENCY", "50"))


async def main():
    semaphore = asyncio.Semaphore(CONCURRENCY)
    latencies = []
    failures = []
    headers = {"Authorization": f"Bearer {API_KEY}"}
    payload = {
        "model": "auto",
        "messages": [{"role": "user", "content": "Reply with exactly OK."}],
        "stream": True,
        "max_tokens": 8,
        "stream_options": {"include_usage": True},
    }

    async with httpx.AsyncClient(timeout=180) as client:
        async def one(index: int):
            async with semaphore:
                started = time.perf_counter()
                try:
                    async with client.stream(
                        "POST",
                        f"{BASE_URL}/v1/chat/completions",
                        headers=headers,
                        json=payload,
                    ) as response:
                        if response.status_code >= 400:
                            body = (await response.aread()).decode("utf-8", errors="replace")
                            failures.append({"index": index, "status": response.status_code, "body": body[:300]})
                            return
                        async for _chunk in response.aiter_text():
                            pass
                    elapsed = (time.perf_counter() - started) * 1000
                    latencies.append(elapsed)
                except Exception as exc:
                    failures.append({"index": index, "error": str(exc)})

        wall_start = time.perf_counter()
        request_started_at = datetime.now(timezone.utc)
        await asyncio.gather(*(one(i) for i in range(TOTAL)))
        wall_ms = (time.perf_counter() - wall_start) * 1000

    ordered = sorted(latencies)
    def percentile(p):
        if not ordered:
            return None
        return round(ordered[min(int((len(ordered) - 1) * p), len(ordered) - 1)], 2)

    gateway_overheads = []
    async with httpx.AsyncClient(timeout=30) as client:
        for _ in range(10):
            try:
                response = await client.get(
                    f"{BASE_URL}/api/traces?limit=200",
                    headers=headers,
                )
                response.raise_for_status()
                traces = response.json().get("traces", [])
                gateway_overheads = [
                    int(trace["gateway_overhead_ms"])
                    for trace in traces
                    if trace.get("operation") == "gateway.request"
                    and trace.get("created_at")
                    and datetime.fromisoformat(
                        trace["created_at"].replace("Z", "+00:00")
                    ) >= request_started_at
                ]
                if len(gateway_overheads) >= len(latencies):
                    break
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                failures.append({"trace_metrics_error": str(exc)})
                break
            await asyncio.sleep(1)

    ordered_overheads = sorted(gateway_overheads)

    def overhead_percentile(p):
        if not ordered_overheads:
            return None
        return round(
            ordered_overheads[
                min(int((len(ordered_overheads) - 1) * p), len(ordered_overheads) - 1)
            ],
            2,
        )

    print({
        "requests": TOTAL,
        "concurrency": CONCURRENCY,
        "successful_http_responses": len(latencies),
        "failures": failures[:10],
        "wall_time_ms": round(wall_ms, 2),
        "p50_end_to_end_ms": percentile(0.50),
        "p95_end_to_end_ms": percentile(0.95),
        "average_end_to_end_ms": round(statistics.mean(latencies), 2) if latencies else None,
        "gateway_overhead_samples": len(gateway_overheads),
        "p50_gateway_overhead_ms": overhead_percentile(0.50),
        "p95_gateway_overhead_ms": overhead_percentile(0.95),
        "gateway_overhead_target_met": (
            overhead_percentile(0.95) is not None
            and overhead_percentile(0.95) < 50
        ),
    })


if __name__ == "__main__":
    asyncio.run(main())
