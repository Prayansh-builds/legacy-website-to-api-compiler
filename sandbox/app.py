from __future__ import annotations

import os
import secrets
from typing import TypedDict

from flask import Flask, Response, redirect, render_template_string, request, session, url_for


class AttendanceRecord(TypedDict):
    code: str
    subject: str
    semester: str
    attended: int
    total: int


class GradeRecord(TypedDict):
    course_code: str
    title: str
    term: str
    credits: int
    grade: str
    points: float


ATTENDANCE_DATA: list[AttendanceRecord] = [
    {"code": "CS301", "subject": "Data Structures", "semester": "3", "attended": 38, "total": 40},
    {"code": "CS302", "subject": "Discrete Mathematics", "semester": "3", "attended": 34, "total": 40},
    {"code": "CS303", "subject": "Digital Logic", "semester": "3", "attended": 30, "total": 36},
    {"code": "CS401", "subject": "Operating Systems", "semester": "4", "attended": 41, "total": 44},
    {"code": "CS402", "subject": "Database Systems", "semester": "4", "attended": 35, "total": 40},
    {"code": "CS403", "subject": "Computer Networks", "semester": "4", "attended": 32, "total": 38},
]

GRADES_DATA: list[GradeRecord] = [
    {"course_code": "CS301", "title": "Data Structures", "term": "2025", "credits": 4, "grade": "A+", "points": 9.5},
    {"course_code": "CS302", "title": "Discrete Mathematics", "term": "2025", "credits": 3, "grade": "A", "points": 8.5},
    {"course_code": "CS303", "title": "Digital Logic", "term": "2025", "credits": 3, "grade": "A", "points": 8.0},
    {"course_code": "CS401", "title": "Operating Systems", "term": "2026", "credits": 4, "grade": "O", "points": 10.0},
    {"course_code": "CS402", "title": "Database Systems", "term": "2026", "credits": 4, "grade": "A+", "points": 9.5},
    {"course_code": "CS403", "title": "Computer Networks", "term": "2026", "credits": 3, "grade": "A", "points": 8.5},
]

DEMO_USERS: dict[str, str] = {
    "student1": "pass123",
}

LOGIN_TEMPLATE = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Legacy College Portal - Login</title></head>
<body>
  <h1>Legacy College Portal</h1>
  {% if error %}<p class="error">{{ error }}</p>{% endif %}
  <form method="post" action="/login">
    <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
    <label>Username: <input type="text" name="username" required></label><br>
    <label>Password: <input type="password" name="password" required></label><br>
    <button type="submit">Sign In</button>
  </form>
</body>
</html>
"""

DASHBOARD_TEMPLATE = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Legacy College Portal - Dashboard</title></head>
<body>
  <h1>Attendance Dashboard ({{ user }})</h1>
  <nav>
    <a href="/dashboard?semester=all">All</a> |
    <a href="/dashboard?semester=3">Semester 3</a> |
    <a href="/dashboard?semester=4">Semester 4</a> |
    <a href="/grades?term=2026">Grades</a> |
    <a href="/logout">Logout</a>
  </nav>
  <table id="attendance-table" border="1">
    <thead>
      <tr>
        <th>Code</th>
        <th>Subject</th>
        <th>Semester</th>
        <th>Attended</th>
        <th>Total</th>
        <th>Percentage</th>
      </tr>
    </thead>
    <tbody>
      {% for row in rows %}
      <tr>
        <td>{{ row.code }}</td>
        <td>{{ row.subject }}</td>
        <td>{{ row.semester }}</td>
        <td>{{ row.attended }}</td>
        <td>{{ row.total }}</td>
        <td>{{ "%.1f%%"|format((row.attended / row.total) * 100) }}</td>
      </tr>
      {% endfor %}
    </tbody>
  </table>
</body>
</html>
"""

GRADES_TEMPLATE = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Legacy College Portal - Grades</title></head>
<body>
  <h1>Grades ({{ user }} - Term {{ term }})</h1>
  <nav>
    <a href="/dashboard">Dashboard</a> |
    <a href="/grades?term=2025">Term 2025</a> |
    <a href="/grades?term=2026">Term 2026</a> |
    <a href="/logout">Logout</a>
  </nav>
  <table id="grades-table" border="1">
    <thead>
      <tr>
        <th>Course Code</th>
        <th>Title</th>
        <th>Credits</th>
        <th>Grade</th>
        <th>Points</th>
      </tr>
    </thead>
    <tbody>
      {% for row in rows %}
      <tr>
        <td>{{ row.course_code }}</td>
        <td>{{ row.title }}</td>
        <td>{{ row.credits }}</td>
        <td>{{ row.grade }}</td>
        <td>{{ "%.1f"|format(row.points) }}</td>
      </tr>
      {% endfor %}
    </tbody>
  </table>
</body>
</html>
"""


def create_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)

    @app.get("/login")
    def login_get() -> str:
        token = secrets.token_urlsafe(24)
        session["csrf_token"] = token
        return render_template_string(LOGIN_TEMPLATE, csrf_token=token, error=None)

    @app.post("/login")
    def login_post() -> Response | tuple[str, int]:
        expected_token = session.get("csrf_token")
        provided_token = request.form.get("csrf_token", "")
        if not expected_token or not secrets.compare_digest(expected_token, provided_token):
            return Response("Forbidden: invalid or missing CSRF token", status=403)

        username = request.form.get("username", "")
        password = request.form.get("password", "")
        if DEMO_USERS.get(username) != password:
            new_token = secrets.token_urlsafe(24)
            session["csrf_token"] = new_token
            return render_template_string(LOGIN_TEMPLATE, csrf_token=new_token, error="Invalid credentials"), 401

        session["csrf_token"] = secrets.token_urlsafe(24)
        session["user"] = username
        return redirect(url_for("dashboard"), code=302)

    @app.get("/dashboard")
    def dashboard() -> Response | str:
        user = session.get("user")
        if not user:
            return redirect(url_for("login_get"), code=302)

        semester = request.args.get("semester", "all")
        if semester in {"3", "4"}:
            rows = [r for r in ATTENDANCE_DATA if r["semester"] == semester]
        else:
            rows = ATTENDANCE_DATA

        return render_template_string(DASHBOARD_TEMPLATE, user=user, rows=rows)

    @app.get("/grades")
    def grades() -> Response | str:
        user = session.get("user")
        if not user:
            return redirect(url_for("login_get"), code=302)

        term = request.args.get("term", "2026")
        if term not in {"2025", "2026"}:
            term = "2026"
        rows = [r for r in GRADES_DATA if r["term"] == term]
        return render_template_string(GRADES_TEMPLATE, user=user, term=term, rows=rows)

    @app.get("/logout")
    def logout() -> Response:
        session.clear()
        return redirect(url_for("login_get"), code=302)

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001)
