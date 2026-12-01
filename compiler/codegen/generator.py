from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import pprint
import re

from jinja2 import Environment, FileSystemLoader

from compiler.recorder.params import ParameterSpec
from compiler.spec.models import WorkflowSpec

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


@dataclass(frozen=True)
class RenderedParamField:
    name: str
    py_type: str
    required: bool
    default_literal: str


def _to_pascal_case(name: str) -> str:
    parts = [p for p in re.split(r"[^a-zA-Z0-9]+", name) if p]
    return "".join(p[:1].upper() + p[1:] for p in parts) or "Workflow"


def _to_snake_identifier(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", name.strip().lower()).strip("_")
    return cleaned or "workflow"


def _cast_default_literal(param: ParameterSpec) -> tuple[bool, str]:
    if param.default_value == "":
        return True, ""
    raw = param.default_value
    if param.inferred_type == "int":
        return False, repr(int(raw))
    if param.inferred_type == "float":
        return False, repr(float(raw))
    if param.inferred_type == "bool":
        return False, repr(raw.lower() == "true")
    return False, repr(raw)


def render_fastapi_code(spec: WorkflowSpec) -> str:
    """Render a self-contained FastAPI app module string from a WorkflowSpec."""
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = env.get_template("fastapi_app.py.j2")

    param_fields = [
        RenderedParamField(
            name=p.name,
            py_type=p.inferred_type,
            required=req,
            default_literal=lit,
        )
        for p in spec.parameters
        for req, lit in [_cast_default_literal(p)]
    ]

    return template.render(
        spec=spec,
        pascal_name=_to_pascal_case(spec.name),
        safe_name=_to_snake_identifier(spec.name),
        spec_literal=pprint.pformat(spec.model_dump(mode="json"), width=100, sort_dicts=False),
        param_fields=param_fields,
        columns=spec.extraction.columns,
    )


def generate_fastapi_code(spec: WorkflowSpec, out_path: str | Path) -> Path:
    """Render a self-contained FastAPI app module from a WorkflowSpec to disk."""
    rendered = render_fastapi_code(spec)
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(rendered, encoding="utf-8")
    return target
