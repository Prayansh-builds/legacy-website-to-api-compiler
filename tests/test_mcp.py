from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType
from typing import Any

from fastmcp import Client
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
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _extract_tool_payload(result: Any) -> dict[str, Any]:
    if getattr(result, "structured_content", None):
        return dict(result.structured_content)
    for item in getattr(result, "content", []):
        text = getattr(item, "text", None)
        if text:
            return dict(json.loads(text))
    raise AssertionError(f"Could not extract JSON payload from tool result: {result}")


@pytest.mark.anyio
async def test_mcp_server_exposes_and_executes_attendance_tool(tmp_path: Path) -> None:
    workflow_spec = load_spec_yaml("specs/attendance.yaml")
    out_file = generate_fastapi_code(workflow_spec, tmp_path / "attendance_api.py")

    mod = _load_module(out_file, "generated_attendance_mcp_test")
    app = mod.app
    mcp = mod.mcp
    app.state.replay_transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))

    async with Client(mcp) as client:
        tools = await client.list_tools()
        tool_names = [t.name for t in tools]
        assert "run_attendance" in tool_names

        attendance_tool = next(t for t in tools if t.name == "run_attendance")
        props = attendance_tool.input_schema.get("properties", {})
        assert {"username", "password", "semester"}.issubset(props.keys())

        result = await client.call_tool(
            "run_attendance",
            {"username": "student1", "password": "pass123", "semester": 4},
        )
        payload = _extract_tool_payload(result)
        assert payload["row_count"] == 3
        assert [row["code"] for row in payload["rows"]] == ["CS401", "CS402", "CS403"]
