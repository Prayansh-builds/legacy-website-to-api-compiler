from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from compiler.recorder.filter import CapturedRequest, filter_har, main


def _har_entry(
    method: str,
    url: str,
    status: int,
    mime_type: str = "text/html",
    text: str = "",
    encoding: str | None = None,
    post_data: dict[str, Any] | None = None,
    query_string: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    content: dict[str, Any] = {"mimeType": mime_type, "text": text}
    if encoding is not None:
        content["encoding"] = encoding
    req: dict[str, Any] = {
        "method": method,
        "url": url,
        "headers": [{"name": "User-Agent", "value": "pytest"}],
        "queryString": query_string or [],
    }
    if post_data is not None:
        req["postData"] = post_data
    return {"request": req, "response": {"status": status, "content": content}}


def test_filter_har_removes_noise_and_decodes_base64() -> None:
    login_html = '<form><input type="hidden" name="csrf_token" value="tok123"></form>'
    encoded_html = base64.b64encode(login_html.encode("utf-8")).decode("ascii")

    har_data = {
        "log": {
            "entries": [
                _har_entry("GET", "http://portal.local/static/app.css", 200, "text/css", "body{}"),
                _har_entry("GET", "http://portal.local/static/bundle.js", 200, "application/javascript", "console.log(1)"),
                _har_entry("GET", "http://portal.local/logo.png", 200, "image/png", "PNG"),
                _har_entry("GET", "http://portal.local/fonts/inter.woff2", 200, "font/woff2", "WOFF"),
                _har_entry("GET", "http://portal.local/favicon.ico", 404, "text/html", ""),
                _har_entry("POST", "https://www.google-analytics.com/g/collect?v=2", 204, "text/plain", ""),
                _har_entry("GET", "http://cdn.portal.local/theme?id=1", 200, "text/css", "h1{}"),
                _har_entry(
                    "GET",
                    "http://portal.local/login",
                    200,
                    "text/html; charset=utf-8",
                    encoded_html,
                    encoding="base64",
                ),
                _har_entry(
                    "POST",
                    "http://portal.local/login",
                    302,
                    "text/html",
                    "",
                    post_data={
                        "mimeType": "application/x-www-form-urlencoded",
                        "params": [
                            {"name": "csrf_token", "value": "tok123"},
                            {"name": "username", "value": "student1"},
                        ],
                    },
                ),
                _har_entry(
                    "GET",
                    "http://portal.local/api/attendance?semester=3",
                    200,
                    "application/json",
                    '{"rows": []}',
                    query_string=[{"name": "semester", "value": "3"}],
                ),
            ]
        }
    }

    kept, raw_count = filter_har(har_data)
    assert raw_count == 10
    assert len(kept) == 3
    assert all(isinstance(item, CapturedRequest) for item in kept)

    assert kept[0].method == "GET"
    assert kept[0].url == "http://portal.local/login"
    assert kept[0].response_text == login_html
    assert kept[0].response_mime == "text/html"

    assert kept[1].method == "POST"
    assert kept[1].status == 302
    assert kept[1].form_data == {"csrf_token": "tok123", "username": "student1"}

    assert kept[2].method == "GET"
    assert kept[2].url == "http://portal.local/api/attendance"
    assert kept[2].query_params == {"semester": "3"}
    assert kept[2].response_text == '{"rows": []}'


def test_filter_cli_prints_summary(tmp_path: Path, capsys: Any) -> None:
    har_path = tmp_path / "mini.har"
    har_path.write_text(
        json.dumps({"log": {"entries": [_har_entry("GET", "http://portal.local/login", 200, text="ok")]}}),
        encoding="utf-8",
    )
    code = main([str(har_path)])
    assert code == 0
    out = capsys.readouterr().out
    assert "Raw entries: 1 | Kept entries: 1" in out
    assert "http://portal.local/login" in out
