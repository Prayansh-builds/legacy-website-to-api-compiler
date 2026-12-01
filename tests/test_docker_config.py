from __future__ import annotations

from pathlib import Path

import yaml


def test_docker_files_exist_and_are_valid() -> None:
    dockerfile = Path("Dockerfile")
    dockerignore = Path(".dockerignore")
    compose_file = Path("docker-compose.yml")

    assert dockerfile.exists()
    assert dockerignore.exists()
    assert compose_file.exists()

    df_text = dockerfile.read_text(encoding="utf-8")
    assert "FROM python:3.12-slim" in df_text
    assert "uv sync --frozen" in df_text
    assert "playwright install --with-deps chromium" in df_text
    assert "EXPOSE 8080" in df_text
    assert "studio.server:app" in df_text

    di_lines = {line.strip() for line in dockerignore.read_text(encoding="utf-8").splitlines()}
    assert ".venv/" in di_lines
    assert ".git/" in di_lines
    assert ".env" in di_lines
    assert "generated/*.py" in di_lines

    compose_data = yaml.safe_load(compose_file.read_text(encoding="utf-8"))
    assert "services" in compose_data
    studio_svc = compose_data["services"]["studio"]
    assert studio_svc["build"] == "."
    assert "8080:8080" in studio_svc["ports"]
    assert "PORT=8080" in studio_svc["environment"]
    assert "healthcheck" in studio_svc
