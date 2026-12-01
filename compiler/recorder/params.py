from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Literal

from pydantic import BaseModel

from compiler.recorder.filter import CapturedRequest, filter_har_file
from compiler.replay.engine import detect_token_rules

SENSITIVE_KEYWORDS: tuple[str, ...] = ("password", "passwd", "secret", "token", "key")


class ParameterSpec(BaseModel):
    name: str
    location: Literal["query", "form", "json"]
    step_index: int
    default_value: str
    inferred_type: Literal["int", "float", "bool", "str"]
    is_sensitive: bool


def infer_type(value: str) -> Literal["int", "float", "bool", "str"]:
    """Infer a primitive type label from a string value."""
    if value.lower() in {"true", "false"}:
        return "bool"
    try:
        int(value)
        return "int"
    except ValueError:
        pass
    try:
        float(value)
        return "float"
    except ValueError:
        pass
    return "str"


def _is_sensitive_name(name: str) -> bool:
    lowered = name.lower()
    return any(kw in lowered for kw in SENSITIVE_KEYWORDS)


def detect_parameters(
    requests: list[CapturedRequest],
    excluded_fields: set[str] | None = None,
) -> list[ParameterSpec]:
    """Extract deduplicated user-configurable parameters from recorded requests."""
    auto_chained = {
        rule.target_field
        for rules in detect_token_rules(requests).values()
        for rule in rules
    }
    excluded = auto_chained | (excluded_fields or set())

    specs: list[ParameterSpec] = []
    seen: set[tuple[str, str]] = set()

    def _add(name: str, location: Literal["query", "form", "json"], step_idx: int, value: object) -> None:
        if name in excluded or (name, location) in seen:
            return
        seen.add((name, location))
        default_str = str(value)
        specs.append(
            ParameterSpec(
                name=name,
                location=location,
                step_index=step_idx,
                default_value=default_str,
                inferred_type=infer_type(default_str),
                is_sensitive=_is_sensitive_name(name),
            )
        )

    for step_idx, req in enumerate(requests):
        for name, val in req.query_params.items():
            _add(name, "query", step_idx, val)
        for name, val in req.form_data.items():
            _add(name, "form", step_idx, val)
        if isinstance(req.json_body, dict):
            for name, val in req.json_body.items():
                _add(str(name), "json", step_idx, val)

    return specs


def _print_params(specs: list[ParameterSpec]) -> None:
    print(f"Detected parameters: {len(specs)}")
    print(f"{'Name':<16} {'Location':<10} {'Step':<6} {'Default':<14} {'Type':<8} {'Sensitive'}")
    print("-" * 70)
    for spec in specs:
        display_default = "***" if spec.is_sensitive else spec.default_value
        print(
            f"{spec.name:<16} {spec.location:<10} {spec.step_index:<6} "
            f"{display_default:<14} {spec.inferred_type:<8} {spec.is_sensitive}"
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m compiler.recorder.params",
        description="Detect user-configurable input parameters from a recorded HAR file.",
    )
    parser.add_argument("har_path", type=Path, help="Path to recorded HAR file (e.g. captures/session.har)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        requests, _ = filter_har_file(args.har_path)
        specs = detect_parameters(requests)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    _print_params(specs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
