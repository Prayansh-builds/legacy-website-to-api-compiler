from __future__ import annotations

import re

from flask.testing import FlaskClient
import pytest

from sandbox.app import create_app


@pytest.fixture()
def client() -> FlaskClient:
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token input not found in login form"
    return match.group(1)


def test_login_fails_with_403_on_missing_or_bad_csrf(client: FlaskClient) -> None:
    client.get("/login")

    res_missing = client.post("/login", data={"username": "student1", "password": "pass123"})
    assert res_missing.status_code == 403

    res_bad = client.post(
        "/login",
        data={"csrf_token": "invalid-token", "username": "student1", "password": "pass123"},
    )
    assert res_bad.status_code == 403


def test_login_succeeds_with_valid_csrf_and_filters_semester_3(client: FlaskClient) -> None:
    login_page = client.get("/login")
    assert login_page.status_code == 200
    csrf_token = _extract_csrf(login_page.get_data(as_text=True))

    res_login = client.post(
        "/login",
        data={"csrf_token": csrf_token, "username": "student1", "password": "pass123"},
        follow_redirects=False,
    )
    assert res_login.status_code == 302
    assert res_login.headers["Location"].endswith("/dashboard")

    res_all = client.get("/dashboard")
    assert res_all.status_code == 200
    all_html = res_all.get_data(as_text=True)
    assert "CS301" in all_html
    assert "CS401" in all_html

    res_sem3 = client.get("/dashboard?semester=3")
    assert res_sem3.status_code == 200
    sem3_html = res_sem3.get_data(as_text=True)
    assert 'id="attendance-table"' in sem3_html
    assert "CS301" in sem3_html
    assert "CS302" in sem3_html
    assert "CS401" not in sem3_html

    res_logout = client.get("/logout", follow_redirects=False)
    assert res_logout.status_code == 302
    res_after_logout = client.get("/dashboard", follow_redirects=False)
    assert res_after_logout.status_code == 302
    assert res_after_logout.headers["Location"].endswith("/login")
