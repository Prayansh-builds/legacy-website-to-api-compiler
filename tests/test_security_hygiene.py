from __future__ import annotations

from pathlib import Path

from compiler.spec.builder import load_spec_yaml

FORBIDDEN_HEADER_KEYS: frozenset[str] = frozenset({"cookie", "set-cookie", "authorization"})


def test_compiled_specs_have_no_leaked_secrets_or_html_blobs() -> None:
    specs_dir = Path("specs")
    yaml_files = sorted(specs_dir.glob("*.yaml"))
    names = {p.name for p in yaml_files}
    assert {"attendance.yaml", "grades.yaml"}.issubset(names)

    for yaml_path in yaml_files:
        raw_text = yaml_path.read_text(encoding="utf-8")
        lowered = raw_text.lower()
        assert "pass123" not in raw_text, f"Plaintext password found in {yaml_path}"
        assert "<html" not in lowered, f"Raw HTML blob found in {yaml_path}"
        assert "<table" not in lowered, f"Raw table HTML found in {yaml_path}"

        spec = load_spec_yaml(yaml_path)
        for param in spec.parameters:
            if param.is_sensitive:
                assert param.default_value == "", (
                    f"Sensitive parameter '{param.name}' in {yaml_path} was not scrubbed"
                )
        for step in spec.steps:
            step_header_keys = {k.lower() for k in step.headers}
            assert not (step_header_keys & FORBIDDEN_HEADER_KEYS), (
                f"Sensitive header leaked in {yaml_path} step {step.step_index}"
            )
