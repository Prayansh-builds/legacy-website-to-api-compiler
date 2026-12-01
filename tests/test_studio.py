from __future__ import annotations

import httpx
import pytest
import yaml

from studio.server import app as studio_app


@pytest.mark.anyio
async def test_studio_specs_and_code_endpoints() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=studio_app),
        base_url="http://test",
    ) as client:
        specs_resp = await client.get("/api/studio/specs")
        assert specs_resp.status_code == 200
        specs = specs_resp.json()
        names = {s["name"] for s in specs}
        assert {"attendance", "grades"}.issubset(names)

        code_resp = await client.get("/api/studio/code/attendance")
        assert code_resp.status_code == 200
        code_data = code_resp.json()
        assert code_data["name"] == "attendance"
        parsed_yaml = yaml.safe_load(code_data["yaml"])
        assert parsed_yaml["endpoint_path"] == "/api/attendance"
        assert "FastAPI(" in code_data["python"]
        assert "FastMCP.from_fastapi" in code_data["python"]
        assert "class AttendanceRequest" in code_data["python"]

        missing_resp = await client.get("/api/studio/code/does-not-exist")
        assert missing_resp.status_code == 404


@pytest.mark.anyio
async def test_studio_run_and_drift_simulation() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=studio_app),
        base_url="http://test",
    ) as client:
        ok_resp = await client.post(
            "/api/studio/run/attendance",
            json={"params": {"username": "student1", "password": "pass123", "semester": 4}, "simulate_drift": False},
        )
        assert ok_resp.status_code == 200
        ok_data = ok_resp.json()
        assert ok_data["status"] == "ok"
        assert ok_data["row_count"] == 3
        assert [r["code"] for r in ok_data["rows"]] == ["CS401", "CS402", "CS403"]

        bad_resp = await client.post(
            "/api/studio/run/attendance",
            json={"params": {"username": "student1", "password": "wrong", "semester": 4}},
        )
        assert bad_resp.status_code == 401

        drift_resp = await client.post(
            "/api/studio/run/attendance",
            json={"params": {"username": "student1", "password": "pass123", "semester": 4}, "simulate_drift": True},
        )
        assert drift_resp.status_code == 502


@pytest.mark.anyio
async def test_studio_race_attendance() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=studio_app),
        base_url="http://test",
    ) as client:
        race_resp = await client.post(
            "/api/studio/race/attendance",
            json={"params": {"username": "student1", "password": "pass123", "semester": 4}},
        )
        assert race_resp.status_code == 200
        data = race_resp.json()
        assert data["spec_name"] == "attendance"
        assert data["compiled_ms"] > 0
        assert data["playwright_ms"] > 0
        assert data["speedup_factor"] > 1.0
        assert data["row_count"] == 3
        assert [r["code"] for r in data["rows"]] == ["CS401", "CS402", "CS403"]
