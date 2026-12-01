from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from compiler.recorder.filter import filter_har_file
from compiler.replay.engine import replay_workflow
from compiler.replay.extractor import SelectorDriftError, extract_table, infer_extraction_rule
from sandbox.app import create_app
from tests.test_replay import AsyncWSGITransport


def _get_session_dashboard_html() -> str:
    requests, _ = filter_har_file(Path("captures/session.har"))
    return requests[-1].response_text


def test_infer_and_extract_attendance_table() -> None:
    html = _get_session_dashboard_html()
    rule = infer_extraction_rule(html)

    assert rule.table_selector == "table#attendance-table"
    assert rule.row_selector == "table#attendance-table tbody tr"
    assert [col.key for col in rule.columns] == [
        "code",
        "subject",
        "semester",
        "attended",
        "total",
        "percentage",
    ]
    by_key = {col.key: col for col in rule.columns}
    assert by_key["attended"].inferred_type == "int"
    assert by_key["total"].inferred_type == "int"
    assert by_key["semester"].inferred_type == "int"
    assert by_key["percentage"].inferred_type == "str"
    assert by_key["code"].inferred_type == "str"

    result = extract_table(html)
    assert result.row_count == 3
    assert result.rows[0] == {
        "code": "CS301",
        "subject": "Data Structures",
        "semester": 3,
        "attended": 38,
        "total": 40,
        "percentage": "95.0%",
    }


@pytest.mark.anyio
async def test_saved_rule_applies_to_semester_4_and_detects_drift() -> None:
    sem3_html = _get_session_dashboard_html()
    saved_rule = infer_extraction_rule(sem3_html)

    requests, _ = filter_har_file(Path("captures/session.har"))
    transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))
    sem4_replay = await replay_workflow(requests, transport=transport, params={"semester": "4"})

    sem4_result = extract_table(sem4_replay.final_html, rule=saved_rule)
    assert sem4_result.row_count == 3
    assert [row["code"] for row in sem4_result.rows] == ["CS401", "CS402", "CS403"]
    assert sem4_result.rows[0]["attended"] == 41

    drifted_html = sem4_replay.final_html.replace('id="attendance-table"', 'id="renamed-table"')
    with pytest.raises(SelectorDriftError, match="table#attendance-table"):
        extract_table(drifted_html, rule=saved_rule)
