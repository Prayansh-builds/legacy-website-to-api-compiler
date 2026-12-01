from __future__ import annotations

from pathlib import Path

import yaml


def test_readme_and_render_blueprint_are_ready() -> None:
    readme = Path("README.md")
    render_yaml = Path("render.yaml")

    assert readme.exists()
    assert render_yaml.exists()

    readme_text = readme.read_text(encoding="utf-8")
    assert "```mermaid" in readme_text
    assert "flowchart LR" in readme_text
    assert "16.2x" in readme_text
    assert "compiler.cli studio" in readme_text
    assert "compiler.cli compile-spec" in readme_text
    assert "compiler.cli generate" in readme_text
    assert "docker compose up --build" in readme_text

    render_data = yaml.safe_load(render_yaml.read_text(encoding="utf-8"))
    assert "services" in render_data
    svc = render_data["services"][0]
    assert svc["type"] == "web"
    assert svc["name"] == "legacy-website-to-api-compiler"
    assert svc["runtime"] == "docker"
    assert svc["plan"] == "free"
    assert svc["dockerfilePath"] == "./Dockerfile"
    assert svc["healthCheckPath"] == "/api/studio/specs"
