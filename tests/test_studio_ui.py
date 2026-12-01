from __future__ import annotations

import httpx
import pytest

from studio.server import app as studio_app


@pytest.mark.anyio
async def test_studio_ui_serves_dashboard_html() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=studio_app),
        base_url="http://test",
    ) as client:
        resp = await client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
        assert "Legacy Website-to-API Compiler Studio" in resp.text
        assert "/api/studio/race" in resp.text
