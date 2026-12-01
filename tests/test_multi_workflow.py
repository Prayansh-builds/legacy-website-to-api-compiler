from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType
from urllib.parse import urlencode

import httpx
import pytest
from selectolax.lexbor import LexborHTMLParser

from compiler.codegen.generator import generate_fastapi_code
from compiler.spec.builder import compile_har_to_spec, load_spec_yaml, save_spec_yaml
from sandbox.app import create_app
from tests.test_replay import AsyncWSGITransport


def _load_module(module_path: Path, module_name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _record_grades_har(har_path: Path) -> None:
    """Drive GET /login -> POST /login -> GET /dashboard -> GET /grades?term=2026 and write HAR."""
    base = "http://127.0.0.1:5001"
    entries: list[dict[str, object]] = []

    with httpx.Client(
        transport=httpx.WSGITransport(app=create_app()),
        follow_redirects=False,
    ) as client:
        r0 = client.get(f"{base}/login")
        csrf_node = LexborHTMLParser(r0.text).css_first('input[name="csrf_token"]')
        assert csrf_node is not None
        csrf_val = csrf_node.attributes["value"] or ""
        entries.append({
            "request": {"method": "GET", "url": f"{base}/login", "headers": [], "queryString": []},
            "response": {"status": r0.status_code, "content": {"mimeType": "text/html", "text": r0.text}},
        })

        form = {"csrf_token": csrf_val, "username": "student1", "password": "pass123"}
        r1 = client.post(f"{base}/login", data=form)
        entries.append({
            "request": {
                "method": "POST",
                "url": f"{base}/login",
                "headers": [],
                "queryString": [],
                "postData": {
                    "mimeType": "application/x-www-form-urlencoded",
                    "text": urlencode(form),
                },
            },
            "response": {"status": r1.status_code, "content": {"mimeType": "text/html", "text": r1.text}},
        })

        r2 = client.get(f"{base}/dashboard")
        entries.append({
            "request": {"method": "GET", "url": f"{base}/dashboard", "headers": [], "queryString": []},
            "response": {"status": r2.status_code, "content": {"mimeType": "text/html", "text": r2.text}},
        })

        r3 = client.get(f"{base}/grades", params={"term": "2026"})
        entries.append({
            "request": {
                "method": "GET",
                "url": f"{base}/grades?term=2026",
                "headers": [],
                "queryString": [{"name": "term", "value": "2026"}],
            },
            "response": {"status": r3.status_code, "content": {"mimeType": "text/html", "text": r3.text}},
        })

    har_path.parent.mkdir(parents=True, exist_ok=True)
    har_path.write_text(json.dumps({"log": {"entries": entries}}, indent=2), encoding="utf-8")


@pytest.mark.anyio
async def test_compile_and_run_grades_alongside_attendance(tmp_path: Path) -> None:
    grades_har = tmp_path / "grades.har"
    _record_grades_har(grades_har)

    spec = compile_har_to_spec(grades_har, name="grades")
    grades_spec_path = Path("specs/grades.yaml")
    save_spec_yaml(spec, grades_spec_path)

    yaml_text = grades_spec_path.read_text(encoding="utf-8")
    assert "pass123" not in yaml_text

    loaded = load_spec_yaml(grades_spec_path)
    params_by_name = {p.name: p for p in loaded.parameters}
    assert params_by_name["password"].default_value == ""
    assert params_by_name["term"].default_value == "2026"
    assert params_by_name["term"].inferred_type == "int"

    assert loaded.extraction.table_selector == "table#grades-table"
    cols_by_key = {c.key: c for c in loaded.extraction.columns}
    assert cols_by_key["credits"].inferred_type == "int"
    assert cols_by_key["points"].inferred_type == "float"

    grades_api_path = generate_fastapi_code(loaded, Path("generated/grades_api.py"))
    grades_mod = _load_module(grades_api_path, "generated_grades_api_multi")
    grades_app = grades_mod.app
    grades_app.state.replay_transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))

    attendance_api_path = generate_fastapi_code(
        load_spec_yaml("specs/attendance.yaml"),
        Path("generated/attendance_api.py"),
    )
    attendance_mod = _load_module(attendance_api_path, "generated_attendance_api_multi")
    attendance_app = attendance_mod.app
    attendance_app.state.replay_transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=grades_app),
        base_url="http://test",
    ) as grades_client:
        resp = await grades_client.post(
            "/api/grades",
            json={"username": "student1", "password": "pass123", "term": 2025},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["row_count"] == 3
        assert [r["course_code"] for r in data["rows"]] == ["CS301", "CS302", "CS303"]
        assert isinstance(data["rows"][0]["credits"], int)
        assert isinstance(data["rows"][0]["points"], float)
        assert data["rows"][0]["points"] == 9.5

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=attendance_app),
        base_url="http://test",
    ) as att_client:
        att_resp = await att_client.post(
            "/api/attendance",
            json={"username": "student1", "password": "pass123", "semester": 4},
        )
        assert att_resp.status_code == 200
        att_data = att_resp.json()
        assert att_data["row_count"] == 3
        assert [r["code"] for r in att_data["rows"]] == ["CS401", "CS402", "CS403"]
