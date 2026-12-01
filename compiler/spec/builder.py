from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from compiler.recorder.filter import CapturedRequest, filter_har_file
from compiler.recorder.params import ParameterSpec, detect_parameters
from compiler.replay.engine import STRIPPED_HEADERS, TokenRule, detect_token_rules
from compiler.replay.extractor import infer_extraction_rule
from compiler.spec.models import TokenChainRule, WorkflowSpec, WorkflowStep

SCRUBBED_HEADERS: frozenset[str] = STRIPPED_HEADERS | frozenset({"authorization", "cookie"})


def _last_non_empty_html(requests: list[CapturedRequest]) -> str:
    for req in reversed(requests):
        if req.response_text.strip():
            return req.response_text
    raise ValueError("No non-empty HTML response found in HAR.")


def _scrub_dict(data: dict[str, str], sensitive_keys: set[str]) -> dict[str, str]:
    return {k: ("" if k in sensitive_keys else v) for k, v in data.items()}


def compile_har_to_spec(
    har_path: str | Path,
    name: str,
    endpoint_path: str | None = None,
    scrub_secrets: bool = True,
) -> WorkflowSpec:
    """Compile a recorded HAR file into a lightweight, deterministic WorkflowSpec IR."""
    requests, _ = filter_har_file(Path(har_path))
    if not requests:
        raise ValueError(f"No stateful requests found in {har_path}")

    rules_by_step = detect_token_rules(requests)
    token_chains: list[TokenChainRule] = [
        TokenChainRule(
            source_step=rule.source_step_index,
            selector=rule.selector,
            target_field=rule.target_field,
            attr_name=rule.attr_name,
        )
        for step_rules in rules_by_step.values()
        for rule in step_rules
    ]

    raw_params = detect_parameters(requests)
    sensitive_keys = {p.name for p in raw_params if p.is_sensitive}
    parameters: list[ParameterSpec] = [
        p.model_copy(update={"default_value": ""}) if (scrub_secrets and p.is_sensitive) else p
        for p in raw_params
    ]

    steps: list[WorkflowStep] = []
    for idx, req in enumerate(requests):
        headers = {
            k: v
            for k, v in req.headers.items()
            if not (scrub_secrets and k.lower() in SCRUBBED_HEADERS)
        }
        query_params = _scrub_dict(req.query_params, sensitive_keys) if scrub_secrets else dict(req.query_params)
        form_data = _scrub_dict(req.form_data, sensitive_keys) if scrub_secrets else dict(req.form_data)

        json_body: dict[str, Any] | list[Any] | None = req.json_body
        if scrub_secrets and isinstance(json_body, dict):
            json_body = {k: ("" if k in sensitive_keys else v) for k, v in json_body.items()}

        steps.append(
            WorkflowStep(
                step_index=idx,
                method=req.method,
                url=req.url,
                query_params=query_params,
                headers=headers,
                form_data=form_data,
                json_body=json_body,
                expected_status=req.status,
            )
        )

    parsed_first = urlparse(requests[0].url)
    base_url = f"{parsed_first.scheme}://{parsed_first.netloc}"
    resolved_endpoint = endpoint_path or f"/api/{name.strip('/')}"
    extraction = infer_extraction_rule(_last_non_empty_html(requests))

    return WorkflowSpec(
        name=name,
        base_url=base_url,
        endpoint_path=resolved_endpoint,
        parameters=parameters,
        token_chains=token_chains,
        steps=steps,
        extraction=extraction,
    )


def save_spec_yaml(spec: WorkflowSpec, out_path: str | Path) -> None:
    """Serialize a WorkflowSpec to a YAML file."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = yaml.safe_dump(spec.model_dump(mode="json"), sort_keys=False)
    path.write_text(rendered, encoding="utf-8")


def load_spec_yaml(path: str | Path) -> WorkflowSpec:
    """Load and validate a WorkflowSpec from a YAML file."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return WorkflowSpec.model_validate(data)


def spec_to_replay_inputs(
    spec: WorkflowSpec,
) -> tuple[list[CapturedRequest], dict[int, list[TokenRule]]]:
    """Convert a WorkflowSpec into (requests, rules_by_step) for replay_workflow."""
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
        # Match the first POST/PUT/PATCH step after source_step that carries target_field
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
    return requests, rules_by_step
