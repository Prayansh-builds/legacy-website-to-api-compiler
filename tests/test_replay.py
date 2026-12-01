from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from compiler.recorder.filter import filter_har_file
from compiler.replay.engine import replay_workflow
from sandbox.app import create_app


class AsyncWSGITransport(httpx.AsyncBaseTransport):
    """Bridge httpx.WSGITransport for use with httpx.AsyncClient in tests."""

    def __init__(self, wsgi_transport: httpx.WSGITransport) -> None:
        self._wsgi = wsgi_transport

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        resp = self._wsgi.handle_request(request)
        body = resp.read()
        resp.close()
        return httpx.Response(
            status_code=resp.status_code,
            headers=resp.headers,
            content=body,
            request=request,
        )


@pytest.mark.anyio
async def test_replay_succeeds_with_live_csrf_chaining() -> None:
    har_path = Path("captures/session.har")
    requests, _ = filter_har_file(har_path)

    sandbox_app = create_app()
    transport = AsyncWSGITransport(httpx.WSGITransport(app=sandbox_app))

    result = await replay_workflow(requests, transport=transport)

    assert result.final_status == 200
    assert result.step_statuses == [200, 302, 200, 200]
    assert "csrf_token" in result.chained_fields
    assert result.total_elapsed_ms >= 0.0

    tree = HTMLParser(result.final_html)
    rows = tree.css("#attendance-table tbody tr")
    assert len(rows) == 3
    row_text = "\n".join(row.text() for row in rows)
    assert "CS301" in row_text
    assert "CS302" in row_text
    assert "CS303" in row_text
    assert "CS401" not in row_text


@pytest.mark.anyio
async def test_replay_fails_with_403_when_token_chaining_disabled() -> None:
    har_path = Path("captures/session.har")
    requests, _ = filter_har_file(har_path)

    sandbox_app = create_app()
    transport = AsyncWSGITransport(httpx.WSGITransport(app=sandbox_app))

    result = await replay_workflow(requests, transport=transport, enable_token_chaining=False)

    assert result.chained_fields == []
    assert result.step_statuses[0] == 200
    assert result.step_statuses[1] == 403
