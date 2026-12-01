from __future__ import annotations

import json
from typing import Any

import httpx

from compiler.cli import main
from sandbox.app import create_app
from tests.test_replay import AsyncWSGITransport


def test_cli_inspect_standalone(capsys: Any) -> None:
    code = main(["inspect", "captures/session.har"])
    assert code == 0
    out = capsys.readouterr().out
    assert "4 raw -> 4 kept" in out
    assert "Auto-chained fields: ['csrf_token']" in out
    assert "semester (query" in out
    assert "table#attendance-table" in out


def test_cli_run_with_semester_4_override(capsys: Any) -> None:
    transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))
    code = main(
        ["run", "captures/session.har", "--param", "semester=4"],
        transport=transport,
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == 200
    assert payload["row_count"] == 3
    assert [row["code"] for row in payload["rows"]] == ["CS401", "CS402", "CS403"]


def test_cli_run_non_200_returns_nonzero(capsys: Any) -> None:
    transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))
    code = main(
        ["run", "captures/session.har", "--param", "password=wrongpass"],
        transport=transport,
    )
    assert code == 1
    err = capsys.readouterr().err
    assert "401" in err
