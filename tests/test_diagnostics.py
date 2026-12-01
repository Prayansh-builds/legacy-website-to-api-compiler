from __future__ import annotations

import httpx
import pytest

from compiler.replay.engine import replay_spec
from compiler.replay.exceptions import SessionExpiredError
from compiler.replay.extractor import SelectorDriftError
from compiler.spec.builder import load_spec_yaml
from sandbox.app import create_app
from tests.test_replay import AsyncWSGITransport


@pytest.mark.anyio
async def test_replay_spec_raises_session_expired_on_bad_credentials() -> None:
    spec = load_spec_yaml("specs/attendance.yaml")
    transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))

    with pytest.raises(SessionExpiredError, match="401"):
        await replay_spec(spec, params={"password": "wrong-password"}, transport=transport)


@pytest.mark.anyio
async def test_replay_spec_raises_selector_drift_on_missing_table() -> None:
    spec = load_spec_yaml("specs/attendance.yaml")
    spec.extraction.table_selector = "table#non-existent"
    transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))

    with pytest.raises(SelectorDriftError, match="table#non-existent"):
        await replay_spec(spec, params={"password": "pass123", "semester": "4"}, transport=transport)


@pytest.mark.anyio
async def test_replay_spec_succeeds_with_valid_credentials() -> None:
    spec = load_spec_yaml("specs/attendance.yaml")
    transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))

    replay_res, extract_res = await replay_spec(
        spec,
        params={"password": "pass123", "semester": "4"},
        transport=transport,
    )

    assert replay_res.final_status == 200
    assert "csrf_token" in replay_res.chained_fields
    assert extract_res.row_count == 3
    assert [row["code"] for row in extract_res.rows] == ["CS401", "CS402", "CS403"]
