import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from annexa.entrypoints.cli import app


def test_openapi_command_writes_the_spec(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-that-is-long-enough-to-pass")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    output = tmp_path / "openapi.json"
    result = CliRunner().invoke(app, ["openapi", "--output", str(output)])
    assert result.exit_code == 0, result.output
    spec = json.loads(output.read_text())
    assert spec["openapi"].startswith("3.")
    assert "/systems/{system_id}/transparency" in spec["paths"]
    assert "/console" not in spec["paths"]
