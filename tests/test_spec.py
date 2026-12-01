from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from compiler.replay.engine import replay_workflow
from compiler.replay.extractor import extract_table
from compiler.spec.builder import (
    compile_har_to_spec,
    load_spec_yaml,
    save_spec_yaml,
    spec_to_replay_inputs,
)
from sandbox.app import create_app
from tests.test_replay import AsyncWSGITransport


def test_compile_and_yaml_round_trip_scrubs_secrets(tmp_path: Path) -> None:
    spec = compile_har_to_spec("captures/session.har", name="attendance")

    assert spec.name == "attendance"
    assert spec.version == "1.0.0"
    assert spec.base_url == "http://127.0.0.1:5001"
    assert spec.endpoint_path == "/api/attendance"
    assert [c.target_field for c in spec.token_chains] == ["csrf_token"]
    assert spec.extraction.table_selector == "table#attendance-table"

    by_name = {p.name: p for p in spec.parameters}
    assert by_name["password"].is_sensitive is True
    assert by_name["password"].default_value == ""
    assert spec.steps[1].form_data["password"] == ""
    for step in spec.steps:
        lower_headers = {k.lower() for k in step.headers}
        assert "cookie" not in lower_headers
        assert "authorization" not in lower_headers

    yaml_path = tmp_path / "attendance.yaml"
    save_spec_yaml(spec, yaml_path)
    yaml_text = yaml_path.read_text(encoding="utf-8")
    assert "pass123" not in yaml_text

    loaded = load_spec_yaml(yaml_path)
    assert loaded == spec


@pytest.mark.anyio
async def test_replay_from_loaded_spec_with_semester_4(tmp_path: Path) -> None:
    spec = compile_har_to_spec("captures/session.har", name="attendance")
    yaml_path = tmp_path / "attendance.yaml"
    save_spec_yaml(spec, yaml_path)
    loaded = load_spec_yaml(yaml_path)

    requests, token_rules = spec_to_replay_inputs(loaded)
    transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))

    result = await replay_workflow(
        requests,
        transport=transport,
        params={"password": "pass123", "semester": "4"},
        token_rules=token_rules,
    )
    assert result.final_status == 200
    assert "csrf_token" in result.chained_fields

    extracted = extract_table(result.final_html, rule=loaded.extraction)
    assert extracted.row_count == 3
    assert [row["code"] for row in extracted.rows] == ["CS401", "CS402", "CS403"]
