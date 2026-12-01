from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import sys
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx
from pydantic import BaseModel, Field
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from compiler.recorder.filter import CapturedRequest, filter_har_file
from compiler.replay.exceptions import SessionExpiredError, UpstreamResponseError
from compiler.replay.extractor import ExtractionResult, extract_table

if TYPE_CHECKING:
    from compiler.spec.models import WorkflowSpec

STRIPPED_HEADERS: frozenset[str] = frozenset({
    "cookie",
    "host",
    "content-length",
    "connection",
})


class TokenRule(BaseModel):
    source_step_index: int
    selector: str
    attr_name: str
    target_field: str


class ReplayResult(BaseModel):
    final_status: int
    total_elapsed_ms: float
    step_statuses: list[int] = Field(default_factory=list)
    chained_fields: list[str] = Field(default_factory=list)
    final_html: str = ""


def _clean_headers(headers: dict[str, str]) -> dict[str, str]:
    return {
        k: v
        for k, v in headers.items()
        if k.lower() not in STRIPPED_HEADERS
    }


def _find_token_in_html(html: str, value: str) -> tuple[str, str] | None:
    """Return (css_selector, attr_name) if value matches a hidden input or meta tag."""
    if not html or not value:
        return None
    tree = HTMLParser(html)
    for node in tree.css('input[type="hidden"][name]'):
        if node.attributes.get("value") == value:
            name = node.attributes.get("name")
            if name:
                return f'input[type="hidden"][name="{name}"]', "value"
    for node in tree.css("meta[name][content]"):
        if node.attributes.get("content") == value:
            name = node.attributes.get("name")
            if name:
                return f'meta[name="{name}"]', "content"
    return None


def detect_token_rules(requests: list[CapturedRequest]) -> dict[int, list[TokenRule]]:
    """Analyze recorded requests to map dynamic hidden/meta tokens from earlier responses."""
    rules: dict[int, list[TokenRule]] = {}
    for step_idx, req in enumerate(requests):
        if req.method.upper() not in {"POST", "PUT", "PATCH"} or not req.form_data:
            continue
        for field_name, field_val in req.form_data.items():
            if not field_val:
                continue
            for src_idx in range(step_idx - 1, -1, -1):
                match = _find_token_in_html(requests[src_idx].response_text, field_val)
                if match is not None:
                    selector, attr_name = match
                    rules.setdefault(step_idx, []).append(
                        TokenRule(
                            source_step_index=src_idx,
                            selector=selector,
                            attr_name=attr_name,
                            target_field=field_name,
                        )
                    )
                    break
    return rules


def _extract_live_token(html: str, rule: TokenRule) -> str | None:
    if not html:
        return None
    tree = HTMLParser(html)
    node = tree.css_first(rule.selector)
    if node is None:
        return None
    return node.attributes.get(rule.attr_name)


def _apply_param_overrides(
    req: CapturedRequest,
    params: dict[str, Any] | None,
    base_url: str | None = None,
) -> tuple[str, dict[str, str], Any | None]:
    """Resolve relative URLs and apply runtime parameter overrides cleanly."""
    resolved_url = urljoin(base_url, req.url) if base_url else req.url
    parsed = urlparse(resolved_url)
    merged_query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    merged_query.update(req.query_params)

    form_data = dict(req.form_data)
    json_body = dict(req.json_body) if isinstance(req.json_body, dict) else req.json_body

    if params:
        for key in list(merged_query.keys()):
            if key in params:
                merged_query[key] = str(params[key])
        for key in list(form_data.keys()):
            if key in params:
                form_data[key] = str(params[key])
        if isinstance(json_body, dict):
            for key in list(json_body.keys()):
                if key in params:
                    json_body[key] = params[key]

    target_url = urlunparse((
        parsed.scheme,
        parsed.netloc,
        parsed.path,
        parsed.params,
        urlencode(merged_query),
        parsed.fragment,
    ))
    return target_url, form_data, json_body


def _check_step_response(
    idx: int,
    method: str,
    url: str,
    expected_status: int,
    response: httpx.Response,
) -> None:
    status = response.status_code
    if status in {401, 403}:
        raise SessionExpiredError(
            f"Step {idx} ({method} {url}) failed authentication with HTTP {status}."
        )
    if expected_status == 200 and status in {301, 302, 303, 307, 308}:
        raw_location = response.headers.get("location", "")
        resolved_location = urljoin(url, raw_location)
        if "/login" in urlparse(resolved_location).path.lower():
            raise SessionExpiredError(
                f"Step {idx} ({method} {url}) redirected to login ({resolved_location}); session expired."
            )
    if 500 <= status < 600:
        raise UpstreamResponseError(
            f"Step {idx} ({method} {url}) returned server error HTTP {status}."
        )
    if 400 <= status < 500 and status != expected_status:
        raise UpstreamResponseError(
            f"Step {idx} ({method} {url}) returned unexpected HTTP {status} (expected {expected_status})."
        )


async def _execute_replay(
    requests: list[CapturedRequest],
    rules_by_step: dict[int, list[TokenRule]],
    transport: httpx.AsyncBaseTransport | None = None,
    params: dict[str, Any] | None = None,
    expected_statuses: list[int] | None = None,
    base_url: str | None = None,
) -> ReplayResult:
    cached_html: dict[int, str] = {}
    step_statuses: list[int] = []
    chained_fields: list[str] = []
    prev_url = base_url

    start = time.perf_counter()
    async with httpx.AsyncClient(follow_redirects=False, transport=transport) as client:
        for idx, req in enumerate(requests):
            headers = _clean_headers(req.headers)
            target_url, form_data, json_body = _apply_param_overrides(
                req,
                params,
                base_url=prev_url,
            )
            if form_data:
                headers = {k: v for k, v in headers.items() if k.lower() != "content-type"}

            for rule in rules_by_step.get(idx, []):
                fresh_val = _extract_live_token(cached_html.get(rule.source_step_index, ""), rule)
                if fresh_val is not None:
                    form_data[rule.target_field] = fresh_val
                    if rule.target_field not in chained_fields:
                        chained_fields.append(rule.target_field)

            response = await client.request(
                method=req.method,
                url=target_url,
                headers=headers,
                data=form_data if form_data else None,
                json=json_body if not form_data and json_body is not None else None,
            )
            if expected_statuses is not None:
                _check_step_response(idx, req.method, target_url, expected_statuses[idx], response)

            step_statuses.append(response.status_code)
            cached_html[idx] = response.text
            prev_url = target_url

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return ReplayResult(
        final_status=step_statuses[-1],
        total_elapsed_ms=round(elapsed_ms, 2),
        step_statuses=step_statuses,
        chained_fields=chained_fields,
        final_html=cached_html[len(requests) - 1],
    )


async def replay_workflow(
    requests: list[CapturedRequest],
    transport: httpx.AsyncBaseTransport | None = None,
    *,
    enable_token_chaining: bool = True,
    params: dict[str, Any] | None = None,
    token_rules: dict[int, list[TokenRule]] | None = None,
) -> ReplayResult:
    """Replay a recorded workflow over HTTP with automatic live CSRF/hidden token chaining."""
    if not requests:
        raise ValueError("Cannot replay an empty workflow.")

    if not enable_token_chaining:
        rules_by_step: dict[int, list[TokenRule]] = {}
    elif token_rules is not None:
        rules_by_step = token_rules
    else:
        rules_by_step = detect_token_rules(requests)

    return await _execute_replay(
        requests,
        rules_by_step=rules_by_step,
        transport=transport,
        params=params,
    )


async def replay_spec(
    spec: WorkflowSpec,
    params: dict[str, Any] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[ReplayResult, ExtractionResult]:
    """Replay a compiled WorkflowSpec with session/upstream diagnostics and table extraction."""
    if not spec.steps:
        raise ValueError(f"WorkflowSpec '{spec.name}' has no steps.")

    requests = [
        CapturedRequest(
            method=step.method,
            url=step.url,
            query_params=step.query_params,
            headers=step.headers,
            form_data=step.form_data,
            json_body=step.json_body,
            status=step.expected_status,
        )
        for step in spec.steps
    ]
    rules_by_step: dict[int, list[TokenRule]] = {}
    for chain in spec.token_chains:
        for step in spec.steps:
            if step.step_index > chain.source_step and chain.target_field in step.form_data:
                rules_by_step.setdefault(step.step_index, []).append(
                    TokenRule(
                        source_step_index=chain.source_step,
                        selector=chain.selector,
                        attr_name=chain.attr_name,
                        target_field=chain.target_field,
                    )
                )
                break

    expected_statuses = [step.expected_status for step in spec.steps]
    replay_result = await _execute_replay(
        requests,
        rules_by_step=rules_by_step,
        transport=transport,
        params=params,
        expected_statuses=expected_statuses,
        base_url=spec.base_url,
    )
    extraction_result = extract_table(replay_result.final_html, rule=spec.extraction)
    return replay_result, extraction_result


def _parse_cli_params(raw_params: list[str]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in raw_params:
        if "=" not in item:
            raise ValueError(f"Invalid --param '{item}': expected KEY=VALUE format.")
        key, val = item.split("=", 1)
        if not key:
            raise ValueError(f"Invalid --param '{item}': key cannot be empty.")
        parsed[key] = val
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m compiler.replay.engine",
        description="Replay a recorded HAR workflow directly over HTTP with CSRF token chaining.",
    )
    parser.add_argument("har_path", type=Path, help="Path to recorded HAR file (e.g. captures/session.har)")
    parser.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Override a detected workflow parameter (repeatable).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        param_overrides = _parse_cli_params(args.param)
        requests, _ = filter_har_file(args.har_path)
        result = asyncio.run(replay_workflow(requests, params=param_overrides or None))
    except (OSError, ValueError, httpx.HTTPError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    has_table = 'id="attendance-table"' in result.final_html
    print(f"Chained fields: {result.chained_fields}")
    print(f"Step statuses:  {result.step_statuses}")
    print(f"Final status:   {result.final_status}")
    print(f"Total latency:  {result.total_elapsed_ms:.2f} ms")
    print(f"Dashboard table present: {has_table}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
