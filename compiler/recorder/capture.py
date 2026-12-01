from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys
from urllib.parse import urlparse

from playwright.async_api import Error as PlaywrightError, async_playwright


def count_har_entries(har_path: Path) -> int:
    """Return the number of recorded HTTP entries in a HAR file."""
    data = json.loads(har_path.read_text(encoding="utf-8"))
    entries = data.get("log", {}).get("entries", [])
    return len(entries) if isinstance(entries, list) else 0


def _validate_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Invalid URL '{url}': expected http:// or https:// URL.")
    return url


async def record_session(url: str, out_path: Path) -> int:
    """Launch visible Chromium, record HAR traffic until user finishes, and return entry count."""
    _validate_url(url)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    done_event = asyncio.Event()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        browser.on("disconnected", lambda *_: done_event.set())

        context = await browser.new_context(
            record_har_path=str(out_path),
            service_workers="block",
        )
        context.on("close", lambda *_: done_event.set())

        page = await context.new_page()
        page.on("close", lambda *_: done_event.set())

        try:
            await page.goto(url, wait_until="domcontentloaded")
        except PlaywrightError as exc:
            await context.close()
            await browser.close()
            raise RuntimeError(f"Failed to open {url}: {exc}") from exc

        print(f"\nRecording traffic for: {url}")
        print(f"HAR output path:       {out_path}")
        print("Complete your workflow in the browser, then press Enter here (or close the browser)...")

        enter_task = asyncio.create_task(asyncio.to_thread(sys.stdin.readline))
        close_task = asyncio.create_task(done_event.wait())
        try:
            _, pending = await asyncio.wait(
                {enter_task, close_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
        finally:
            # Closing the context flushes the HAR file to disk.
            try:
                await context.close()
            except PlaywrightError:
                pass
            try:
                await browser.close()
            except PlaywrightError:
                pass

    if not out_path.exists():
        raise RuntimeError(f"HAR file was not created at {out_path}")
    return count_har_entries(out_path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m compiler.recorder.capture",
        description="Record browser HTTP traffic into a HAR file using Playwright.",
    )
    parser.add_argument("url", help="Target starting URL (e.g. http://127.0.0.1:5001/login)")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("captures/session.har"),
        help="Output HAR file path (default: captures/session.har)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        total = asyncio.run(record_session(args.url, args.out))
    except KeyboardInterrupt:
        print("\nRecording cancelled by user.", file=sys.stderr)
        return 130
    except (ValueError, RuntimeError, PlaywrightError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Saved HAR to {args.out} ({total} recorded entries).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
