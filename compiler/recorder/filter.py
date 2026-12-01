from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import sys
from typing import Any
from urllib.parse import parse_qsl, urlparse, urlunparse

from pydantic import BaseModel, Field

STATIC_EXTENSIONS: frozenset[str] = frozenset({
    ".css",
    ".js",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".ico",
    ".webp",
    ".woff",
    ".woff2",
    ".ttf",
})

STATIC_MIME_PREFIXES: tuple[str, ...] = (
    "text/css",
    "text/javascript",
    "application/javascript",
    "application/x-javascript",
    "image/",
    "font/",
)

ANALYTICS_DOMAINS: frozenset[str] = frozenset({
    "google-analytics.com",
    "googletagmanager.com",
    "analytics.google.com",
    "doubleclick.net",
    "connect.facebook.net",
    "facebook.net",
    "segment.io",
    "segment.com",
    "mixpanel.com",
    "amplitude.com",
    "hotjar.com",
    "sentry.io",
    "datadoghq.com",
    "clarity.ms",
    "plausible.io",
})


class CapturedRequest(BaseModel):
    method: str
    url: str
    query_params: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    form_data: dict[str, str] = Field(default_factory=dict)
    json_body: Any | None = None
    status: int
    response_mime: str = ""
    response_text: str = ""


def _is_analytics_host(host: str) -> bool:
    host = host.lower()
    return any(host == domain or host.endswith(f".{domain}") for domain in ANALYTICS_DOMAINS)


def _is_noise(entry: dict[str, Any]) -> bool:
    req = entry.get("request", {})
    resp = entry.get("response", {})
    url = str(req.get("url", ""))
    parsed = urlparse(url)
    path = parsed.path.lower()
    host = parsed.hostname or ""

    if path == "/favicon.ico" or any(path.endswith(ext) for ext in STATIC_EXTENSIONS):
        return True
    if _is_analytics_host(host):
        return True

    status = int(resp.get("status", 0) or 0)
    if 300 <= status < 400:
        return False

    mime = str(resp.get("content", {}).get("mimeType", "")).lower().split(";")[0].strip()
    if mime and mime.startswith(STATIC_MIME_PREFIXES):
        return True

    return False


def _decode_response_text(content: dict[str, Any]) -> str:
    text = content.get("text")
    if not text:
        return ""
    if str(content.get("encoding", "")).lower() == "base64":
        return base64.b64decode(text).decode("utf-8", errors="replace")
    return str(text)


def _extract_query_params(req: dict[str, Any], parsed_query: str) -> dict[str, str]:
    params: dict[str, str] = {}
    for item in req.get("queryString", []):
        name = item.get("name")
        if name is not None:
            params[str(name)] = str(item.get("value", ""))
    if not params and parsed_query:
        params = dict(parse_qsl(parsed_query, keep_blank_values=True))
    return params


def _extract_body(req: dict[str, Any]) -> tuple[dict[str, str], Any | None]:
    post_data = req.get("postData") or {}
    mime = str(post_data.get("mimeType", "")).lower()
    form_data: dict[str, str] = {}
    json_body: Any | None = None

    params = post_data.get("params") or []
    if params:
        for item in params:
            name = item.get("name")
            if name is not None:
                form_data[str(name)] = str(item.get("value", ""))
        return form_data, None

    text = post_data.get("text")
    if not text:
        return form_data, None

    if "application/json" in mime:
        try:
            json_body = json.loads(text)
        except json.JSONDecodeError:
            json_body = None
    elif "application/x-www-form-urlencoded" in mime:
        form_data = dict(parse_qsl(str(text), keep_blank_values=True))

    return form_data, json_body


def _normalize_entry(entry: dict[str, Any]) -> CapturedRequest:
    req = entry.get("request", {})
    resp = entry.get("response", {})
    raw_url = str(req.get("url", ""))
    parsed = urlparse(raw_url)
    clean_url = urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))

    headers = {
        str(h["name"]): str(h.get("value", ""))
        for h in req.get("headers", [])
        if h.get("name") and not str(h["name"]).startswith(":")
    }
    query_params = _extract_query_params(req, parsed.query)
    form_data, json_body = _extract_body(req)

    content = resp.get("content") or {}
    response_mime = str(content.get("mimeType", "")).split(";")[0].strip()
    response_text = _decode_response_text(content)

    return CapturedRequest(
        method=str(req.get("method", "GET")).upper(),
        url=clean_url,
        query_params=query_params,
        headers=headers,
        form_data=form_data,
        json_body=json_body,
        status=int(resp.get("status", 0) or 0),
        response_mime=response_mime,
        response_text=response_text,
    )


def filter_har(har_data: dict[str, Any]) -> tuple[list[CapturedRequest], int]:
    """Filter noise from parsed HAR JSON and return (kept_requests, raw_count)."""
    entries = har_data.get("log", {}).get("entries", [])
    if not isinstance(entries, list):
        raise ValueError("Invalid HAR format: log.entries must be a list.")
    kept = [_normalize_entry(entry) for entry in entries if not _is_noise(entry)]
    return kept, len(entries)


def filter_har_file(har_path: Path) -> tuple[list[CapturedRequest], int]:
    """Load and filter a HAR file from disk."""
    data = json.loads(har_path.read_text(encoding="utf-8"))
    return filter_har(data)


def _print_summary(kept: list[CapturedRequest], raw_count: int) -> None:
    print(f"Raw entries: {raw_count} | Kept entries: {len(kept)} | Filtered out: {raw_count - len(kept)}")
    print(f"{'#':<3} {'Method':<7} {'Status':<6} {'RespLen':<8} {'URL'}")
    print("-" * 72)
    for idx, req in enumerate(kept, start=1):
        query = "&".join(f"{k}={v}" for k, v in req.query_params.items())
        display_url = f"{req.url}?{query}" if query else req.url
        print(f"{idx:<3} {req.method:<7} {req.status:<6} {len(req.response_text):<8} {display_url}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m compiler.recorder.filter",
        description="Filter noise from a HAR file and normalize stateful workflow requests.",
    )
    parser.add_argument("har_path", type=Path, help="Path to input HAR file (e.g. captures/session.har)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        kept, raw_count = filter_har_file(args.har_path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    _print_summary(kept, raw_count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
