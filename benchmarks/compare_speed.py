from __future__ import annotations

import asyncio
import math
from pathlib import Path
import socket
import statistics
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from playwright.async_api import Browser, async_playwright
from werkzeug.serving import make_server

from compiler.cli import rewrite_base_origin
from compiler.recorder.filter import CapturedRequest, filter_har_file
from compiler.replay.engine import replay_workflow
from compiler.replay.extractor import extract_table
from sandbox.app import create_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(base_url: str, timeout_s: float = 5.0) -> None:
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        try:
            resp = httpx.get(f"{base_url}/login", timeout=1.0)
            if resp.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.05)
    raise RuntimeError(f"Sandbox server did not become ready at {base_url}")


async def _run_playwright_once(browser: Browser, base_url: str) -> int:
    context = await browser.new_context()
    try:
        page = await context.new_page()
        await page.goto(f"{base_url}/login", wait_until="domcontentloaded")
        await page.fill('input[name="username"]', "student1")
        await page.fill('input[name="password"]', "pass123")
        await page.click('button[type="submit"]')
        await page.wait_for_url("**/dashboard")
        await page.click('a[href="/dashboard?semester=4"]')
        await page.wait_for_url("**/dashboard?semester=4")
        rows = await page.locator("#attendance-table tbody tr").all_inner_texts()
        return len(rows)
    finally:
        await context.close()


async def _run_compiled_once(requests: list[CapturedRequest]) -> int:
    result = await replay_workflow(requests, params={"semester": "4"})
    if result.final_status != 200:
        raise RuntimeError(f"Unexpected status {result.final_status}")
    extracted = extract_table(result.final_html)
    return extracted.row_count


def _percentile_95(samples: list[float]) -> float:
    ordered = sorted(samples)
    idx = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[idx]


async def run_benchmark(iterations: int = 10) -> None:
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    server = make_server("127.0.0.1", port, create_app())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _wait_for_server(base_url)

    try:
        requests, _ = filter_har_file(Path("captures/session.har"))
        requests = rewrite_base_origin(requests, base_url)

        playwright_ms: list[float] = []
        compiled_ms: list[float] = []

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                # Warmup
                assert await _run_playwright_once(browser, base_url) == 3
                for _ in range(iterations):
                    t0 = time.perf_counter()
                    count = await _run_playwright_once(browser, base_url)
                    assert count == 3
                    playwright_ms.append((time.perf_counter() - t0) * 1000.0)
            finally:
                await browser.close()

        # Warmup
        assert await _run_compiled_once(requests) == 3
        for _ in range(iterations):
            t0 = time.perf_counter()
            count = await _run_compiled_once(requests)
            assert count == 3
            compiled_ms.append((time.perf_counter() - t0) * 1000.0)

        pw_min, pw_avg, pw_p95 = min(playwright_ms), statistics.mean(playwright_ms), _percentile_95(playwright_ms)
        cp_min, cp_avg, cp_p95 = min(compiled_ms), statistics.mean(compiled_ms), _percentile_95(compiled_ms)
        speedup = pw_avg / cp_avg if cp_avg > 0 else float("inf")

        print(f"Benchmark ({iterations} warm iterations, Semester 4 workflow)")
        print(f"{'Pipeline':<24} {'Min (ms)':>10} {'Avg (ms)':>10} {'p95 (ms)':>10}")
        print("-" * 58)
        print(f"{'Playwright (headless)':<24} {pw_min:>10.2f} {pw_avg:>10.2f} {pw_p95:>10.2f}")
        print(f"{'Compiled (httpx+lexbor)':<24} {cp_min:>10.2f} {cp_avg:>10.2f} {cp_p95:>10.2f}")
        print("-" * 58)
        print(f"Speedup Factor: {speedup:.1f}x faster")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    asyncio.run(run_benchmark(iterations=10))
