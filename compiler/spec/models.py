from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from compiler.recorder.params import ParameterSpec
from compiler.replay.extractor import TableExtractionRule


class TokenChainRule(BaseModel):
    source_step: int
    selector: str
    target_field: str
    attr_name: str = "value"


class WorkflowStep(BaseModel):
    step_index: int
    method: str
    url: str
    query_params: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    form_data: dict[str, str] = Field(default_factory=dict)
    json_body: dict[str, Any] | list[Any] | None = None
    expected_status: int


class WorkflowSpec(BaseModel):
    name: str
    version: str = "1.0.0"
    base_url: str
    endpoint_path: str
    parameters: list[ParameterSpec] = Field(default_factory=list)
    token_chains: list[TokenChainRule] = Field(default_factory=list)
    steps: list[WorkflowStep] = Field(default_factory=list)
    extraction: TableExtractionRule
