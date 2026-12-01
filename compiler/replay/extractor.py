from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any, Literal

from pydantic import BaseModel, Field
from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode

from compiler.recorder.filter import filter_har_file


class SelectorDriftError(Exception):
    """Raised when an explicit extraction rule no longer matches target HTML."""


class ColumnSpec(BaseModel):
    index: int
    header: str
    key: str
    inferred_type: Literal["int", "float", "str"]


class TableExtractionRule(BaseModel):
    table_selector: str
    row_selector: str
    columns: list[ColumnSpec] = Field(default_factory=list)


class ExtractionResult(BaseModel):
    rule: TableExtractionRule
    row_count: int
    rows: list[dict[str, Any]] = Field(default_factory=list)


def _to_snake_case(header: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", header.strip().lower()).strip("_")
    return cleaned or "col"


def _infer_column_type(values: list[str]) -> Literal["int", "float", "str"]:
    non_empty = [v.strip() for v in values if v.strip()]
    if not non_empty:
        return "str"
    try:
        for v in non_empty:
            int(v)
        return "int"
    except ValueError:
        pass
    try:
        for v in non_empty:
            float(v)
        return "float"
    except ValueError:
        pass
    return "str"


def _cast_value(raw: str, target_type: Literal["int", "float", "str"]) -> int | float | str:
    text = raw.strip()
    if not text:
        return ""
    if target_type == "int":
        try:
            return int(text)
        except ValueError:
            return text
    if target_type == "float":
        try:
            return float(text)
        except ValueError:
            return text
    return text


def _build_table_selector(table: LexborNode) -> str:
    table_id = (table.attributes.get("id") or "").strip()
    if table_id:
        return f"table#{table_id}"
    raw_class = (table.attributes.get("class") or "").strip()
    if raw_class:
        first_class = raw_class.split()[0]
        return f"table.{first_class}"
    return "table"


def _pick_primary_table(tree: HTMLParser) -> tuple[LexborNode, list[LexborNode], list[LexborNode], bool]:
    best: tuple[tuple[int, int, int], LexborNode, list[LexborNode], list[LexborNode], bool] | None = None
    for table in tree.css("table"):
        thead_ths = table.css("thead th")
        headers = thead_ths if thead_ths else table.css("tr th")
        tbody_rows = [r for r in table.css("tbody tr") if r.css("td")]
        has_tbody = bool(tbody_rows)
        data_rows = tbody_rows if has_tbody else [r for r in table.css("tr") if r.css("td")]

        if not headers or not data_rows:
            continue
        score = (1 if thead_ths else 0, 1 if has_tbody else 0, len(data_rows))
        if best is None or score > best[0]:
            best = (score, table, headers, data_rows, has_tbody)

    if best is None:
        raise ValueError("No valid data table with headers and rows found in HTML.")
    _, table, headers, data_rows, has_tbody = best
    return table, headers, data_rows, has_tbody


def infer_extraction_rule(html: str) -> TableExtractionRule:
    """Infer a deterministic CSS table extraction rule and column types from HTML."""
    tree = HTMLParser(html)
    table, headers, data_rows, has_tbody = _pick_primary_table(tree)

    table_selector = _build_table_selector(table)
    row_selector = f"{table_selector} tbody tr" if has_tbody else f"{table_selector} tr"

    used_keys: dict[str, int] = {}
    columns: list[ColumnSpec] = []
    for idx, th in enumerate(headers):
        header_text = th.text(strip=True)
        base_key = _to_snake_case(header_text)
        count = used_keys.get(base_key, 0) + 1
        used_keys[base_key] = count
        key = base_key if count == 1 else f"{base_key}_{count}"

        col_values: list[str] = []
        for row in data_rows:
            cells = row.css("td")
            if idx < len(cells):
                col_values.append(cells[idx].text(strip=True))

        columns.append(
            ColumnSpec(
                index=idx,
                header=header_text,
                key=key,
                inferred_type=_infer_column_type(col_values),
            )
        )

    return TableExtractionRule(
        table_selector=table_selector,
        row_selector=row_selector,
        columns=columns,
    )


def extract_table(html: str, rule: TableExtractionRule | None = None) -> ExtractionResult:
    """Extract an HTML table into typed JSON rows using an inferred or explicit rule."""
    tree = HTMLParser(html)
    if rule is None:
        rule = infer_extraction_rule(html)
    elif tree.css_first(rule.table_selector) is None:
        raise SelectorDriftError(
            f"Table selector '{rule.table_selector}' not found in HTML."
        )

    rows: list[dict[str, Any]] = []
    for row_node in tree.css(rule.row_selector):
        cells = row_node.css("td")
        if not cells:
            continue
        row_dict: dict[str, Any] = {}
        for col in rule.columns:
            raw = cells[col.index].text(strip=True) if col.index < len(cells) else ""
            row_dict[col.key] = _cast_value(raw, col.inferred_type)
        rows.append(row_dict)

    return ExtractionResult(rule=rule, row_count=len(rows), rows=rows)


def _load_html_from_path(input_path: Path) -> str:
    if input_path.suffix.lower() == ".har":
        requests, _ = filter_har_file(input_path)
        for req in reversed(requests):
            if req.response_text.strip():
                return req.response_text
        raise ValueError(f"No non-empty HTML response found in {input_path}")
    return input_path.read_text(encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m compiler.replay.extractor",
        description="Infer a table extraction rule and convert an HTML table into JSON.",
    )
    parser.add_argument(
        "input_path",
        type=Path,
        help="Path to a recorded .har file or an .html snapshot",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        html = _load_html_from_path(args.input_path)
        result = extract_table(html)
    except (OSError, ValueError, SelectorDriftError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print("Inferred TableExtractionRule:")
    print(result.rule.model_dump_json(indent=2))
    print(f"\nExtracted {result.row_count} rows:")
    print(json.dumps(result.rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
