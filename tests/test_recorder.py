from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from compiler.recorder.capture import _validate_url, count_har_entries, main


def test_validate_url() -> None:
    assert _validate_url("http://127.0.0.1:5001/login") == "http://127.0.0.1:5001/login"
    with pytest.raises(ValueError, match="Invalid URL"):
        _validate_url("not-a-url")


def test_count_har_entries(tmp_path: Path) -> None:
    har_file = tmp_path / "sample.har"
    har_file.write_text(json.dumps({"log": {"entries": [{"a": 1}, {"a": 2}]}}), encoding="utf-8")
    assert count_har_entries(har_file) == 2


def test_main_rejects_invalid_url() -> None:
    assert main(["ftp://example.com"]) == 1


def test_cli_help() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "compiler.recorder.capture", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "Record browser HTTP traffic into a HAR file" in result.stdout
