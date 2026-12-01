from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
from pathlib import Path
import sys
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx
import uvicorn

from compiler.recorder.filter import CapturedRequest, filter_har_file
from compiler.recorder.params import detect_parameters
from compiler.replay.engine import _parse_cli_params, detect_token_rules, replay_workflow
from compiler.codegen.generator import generate_fastapi_code
from compiler.replay.extractor import SelectorDriftError, extract_table, infer_extraction_rule
from compiler.spec.builder import compile_har_to_spec, load_spec_yaml, save_spec_yaml


def rewrite_base_origin(requests: list[CapturedRequest], base_url: str) -> list[CapturedRequest]:
    """Rewrite scheme and host:port of every CapturedRequest to match base_url."""
    target = urlparse(base_url)
    if target.scheme not in {"http", "https"} or not target.netloc:
        raise ValueError(f"Invalid --url '{base_url}': expected http:// or https:// URL.")
    rewritten: list[CapturedRequest] = []
    for req in requests:
        parsed = urlparse(req.url)
        new_url = urlunparse((
            target.scheme,
            target.netloc,
            parsed.path,
            parsed.params,
            parsed.query,
            parsed.fragment,
        ))
        rewritten.append(req.model_copy(update={"url": new_url}))
    return rewritten


def _last_non_empty_html(requests: list[CapturedRequest]) -> str:
    for req in reversed(requests):
        if req.response_text.strip():
            return req.response_text
    raise ValueError("No non-empty HTML response found in HAR.")


def run_inspect(har_path: Path) -> int:
    requests, raw_count = filter_har_file(har_path)
    rules = detect_token_rules(requests)
    chained = sorted({r.target_field for step_rules in rules.values() for r in step_rules})
    params = detect_parameters(requests)
    extraction_rule = infer_extraction_rule(_last_non_empty_html(requests))

    print(f"HAR: {har_path} ({raw_count} raw -> {len(requests)} kept)")
    print(f"Steps ({len(requests)}):")
    for idx, req in enumerate(requests):
        print(f"  [{idx}] {req.method} {req.url} -> {req.status}")

    print(f"Auto-chained fields: {chained}")
    print(f"Parameters ({len(params)}):")
    for p in params:
        val = "***" if p.is_sensitive else p.default_value
        print(f"  - {p.name} ({p.location}, step={p.step_index}, type={p.inferred_type}, default={val})")

    print(f"Extraction rule: {extraction_rule.table_selector} ({len(extraction_rule.columns)} columns)")
    for col in extraction_rule.columns:
        print(f"  - [{col.index}] {col.header} -> {col.key}: {col.inferred_type}")
    return 0


async def execute_run(
    har_path: Path,
    *,
    param_overrides: dict[str, Any] | None = None,
    base_url: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    requests, _ = filter_har_file(har_path)
    if base_url:
        requests = rewrite_base_origin(requests, base_url)

    replay = await replay_workflow(
        requests,
        transport=transport,
        params=param_overrides or None,
    )
    if replay.final_status != 200:
        raise RuntimeError(f"Replay failed with final HTTP status {replay.final_status} (steps={replay.step_statuses})")

    extracted = extract_table(replay.final_html)
    return {
        "status": replay.final_status,
        "elapsed_ms": replay.total_elapsed_ms,
        "row_count": extracted.row_count,
        "rows": extracted.rows,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m compiler.cli",
        description="Legacy Website-to-API Compiler CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    inspect_p = sub.add_parser("inspect", help="Inspect a HAR file for steps, parameters, and table schema.")
    inspect_p.add_argument("har_path", type=Path, help="Path to recorded HAR file")

    run_p = sub.add_parser("run", help="Replay a recorded HAR workflow and output extracted JSON.")
    run_p.add_argument("har_path", type=Path, help="Path to recorded HAR file")
    run_p.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Override a detected workflow parameter (repeatable).",
    )
    run_p.add_argument(
        "--url",
        default=None,
        help="Optional base URL override (e.g. http://127.0.0.1:5001).",
    )

    spec_p = sub.add_parser("compile-spec", help="Compile a HAR file into a scrubbed YAML WorkflowSpec IR.")
    spec_p.add_argument("har_path", type=Path, help="Path to recorded HAR file")
    spec_p.add_argument("--name", required=True, help="Workflow name (e.g. attendance)")
    spec_p.add_argument("--endpoint", default=None, help="Optional API endpoint path (default: /api/<name>)")
    spec_p.add_argument("--out", type=Path, required=True, help="Output YAML spec path (e.g. specs/attendance.yaml)")
    spec_p.add_argument(
        "--no-scrub",
        action="store_true",
        help="Disable credential/header scrubbing (not recommended).",
    )

    gen_p = sub.add_parser("generate", help="Generate a standalone FastAPI module from a YAML WorkflowSpec.")
    gen_p.add_argument("spec_path", type=Path, help="Path to YAML WorkflowSpec (e.g. specs/attendance.yaml)")
    gen_p.add_argument("--out", type=Path, required=True, help="Output Python module path (e.g. generated/attendance_api.py)")

    serve_p = sub.add_parser("serve", help="Generate and serve a compiled FastAPI + MCP app with uvicorn.")
    serve_p.add_argument("spec_path", type=Path, help="Path to YAML WorkflowSpec (e.g. specs/attendance.yaml)")
    serve_p.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    serve_p.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")

    studio_p = sub.add_parser("studio", help="Start the interactive Studio web UI server.")
    studio_p.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    studio_p.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080)")
    return parser


def _import_generated_app(module_path: Path, module_name: str) -> Any:
    mod_spec = importlib.util.spec_from_file_location(module_name, module_path)
    if mod_spec is None or mod_spec.loader is None:
        raise RuntimeError(f"Could not load generated module at {module_path}")
    module = importlib.util.module_from_spec(mod_spec)
    sys.modules[module_name] = module
    mod_spec.loader.exec_module(module)
    return module.app


def main(
    argv: list[str] | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "inspect":
            return run_inspect(args.har_path)
        if args.command == "compile-spec":
            spec = compile_har_to_spec(
                args.har_path,
                name=args.name,
                endpoint_path=args.endpoint,
                scrub_secrets=not args.no_scrub,
            )
            save_spec_yaml(spec, args.out)
            print(f"Compiled spec '{spec.name}' -> {args.out} ({len(spec.steps)} steps, {len(spec.parameters)} params)")
            return 0
        if args.command == "generate":
            spec = load_spec_yaml(args.spec_path)
            written = generate_fastapi_code(spec, args.out)
            print(f"Generated FastAPI app for '{spec.name}' -> {written}")
            return 0
        if args.command == "serve":
            spec = load_spec_yaml(args.spec_path)
            safe_name = spec.name.strip().lower().replace("-", "_")
            out_path = Path("generated") / f"{safe_name}_api.py"
            generate_fastapi_code(spec, out_path)
            app = _import_generated_app(out_path, f"generated_{safe_name}_api")
            uvicorn.run(app, host=args.host, port=args.port)
            return 0
        if args.command == "studio":
            uvicorn.run("studio.server:app", host=args.host, port=args.port)
            return 0
        if args.command == "run":
            overrides = _parse_cli_params(args.param)
            payload = asyncio.run(
                execute_run(
                    args.har_path,
                    param_overrides=overrides,
                    base_url=args.url,
                    transport=transport,
                )
            )
            print(json.dumps(payload, indent=2))
            return 0
    except (OSError, ValueError, RuntimeError, SelectorDriftError, httpx.HTTPError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
