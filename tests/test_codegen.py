from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import httpx
import pytest

from compiler.codegen.generator import generate_fastapi_code
from compiler.spec.builder import load_spec_yaml
from sandbox.app import create_app
from tests.test_replay import AsyncWSGITransport


def _load_module(module_path: Path, module_name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.anyio
async def test_generated_fastapi_app_openapi_and_endpoints(tmp_path: Path) -> None:
    workflow_spec = load_spec_yaml("specs/attendance.yaml")
    out_file = generate_fastapi_code(workflow_spec, tmp_path / "attendance_api.py")
    assert out_file.exists()

    mod = _load_module(out_file, "generated_attendance_api_test")
    app = mod.app
    app.state.replay_transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "workflow": "attendance"}

        openapi = await client.get("/openapi.json")
        assert openapi.status_code == 200
        schemas = openapi.json()["components"]["schemas"]
        assert "AttendanceRequest" in schemas
        assert "AttendanceRow" in schemas

        req_props = schemas["AttendanceRequest"]["properties"]
        assert set(req_props.keys()) == {"username", "password", "semester"}
        assert schemas["AttendanceRequest"]["required"] == ["password"]
        assert req_props["semester"]["type"] == "integer"

        row_props = schemas["AttendanceRow"]["properties"]
        assert set(row_props.keys()) == {"code", "subject", "semester", "attended", "total", "percentage"}
        assert row_props["attended"]["type"] == "integer"
        assert row_props["total"]["type"] == "integer"

        ok_resp = await client.post(
            "/api/attendance",
            json={"username": "student1", "password": "pass123", "semester": 4},
        )
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert body["row_count"] == 3
        assert [r["code"] for r in body["rows"]] == ["CS401", "CS402", "CS403"]
        assert isinstance(body["rows"][0]["attended"], int)

        bad_resp = await client.post(
            "/api/attendance",
            json={"username": "student1", "password": "wrong-password", "semester": 4},
        )
        assert bad_resp.status_code == 401
