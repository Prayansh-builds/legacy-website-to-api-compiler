from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from selectolax.lexbor import LexborHTMLParser

from compiler.recorder.filter import filter_har_file
from compiler.recorder.params import detect_parameters, infer_type
from compiler.replay.engine import replay_workflow
from sandbox.app import ATTENDANCE_DATA, create_app
from tests.test_replay import AsyncWSGITransport


def test_infer_type() -> None:
    assert infer_type("3") == "int"
    assert infer_type("95.5") == "float"
    assert infer_type("true") == "bool"
    assert infer_type("false") == "bool"
    assert infer_type("student1") == "str"


def test_detect_parameters_on_session_har() -> None:
    requests, _ = filter_har_file(Path("captures/session.har"))
    specs = detect_parameters(requests)
    by_name = {s.name: s for s in specs}

    assert "csrf_token" not in by_name
    assert set(by_name.keys()) == {"username", "password", "semester"}

    assert by_name["username"].location == "form"
    assert by_name["username"].inferred_type == "str"
    assert by_name["username"].is_sensitive is False

    assert by_name["password"].location == "form"
    assert by_name["password"].is_sensitive is True

    assert by_name["semester"].location == "query"
    assert by_name["semester"].default_value == "3"
    assert by_name["semester"].inferred_type == "int"
    assert by_name["semester"].is_sensitive is False


@pytest.mark.anyio
async def test_replay_with_semester_overrides() -> None:
    requests, _ = filter_har_file(Path("captures/session.har"))
    transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))

    res_sem4 = await replay_workflow(requests, transport=transport, params={"semester": "4"})
    assert res_sem4.final_status == 200
    rows_sem4 = LexborHTMLParser(res_sem4.final_html).css("#attendance-table tbody tr")
    assert len(rows_sem4) == 3
    text_sem4 = "\n".join(r.text() for r in rows_sem4)
    assert "CS401" in text_sem4
    assert "CS402" in text_sem4
    assert "CS301" not in text_sem4

    res_all = await replay_workflow(requests, transport=transport, params={"semester": "all"})
    assert res_all.final_status == 200
    rows_all = LexborHTMLParser(res_all.final_html).css("#attendance-table tbody tr")
    assert len(rows_all) == len(ATTENDANCE_DATA)
    text_all = "\n".join(r.text() for r in rows_all)
    assert "CS301" in text_all
    assert "CS401" in text_all
