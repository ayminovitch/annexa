import json
import uuid
from pathlib import Path

from typer.testing import CliRunner

from annexa_scanner.catalog import lookup
from annexa_scanner.cli import app
from annexa_scanner.cyclonedx import to_cyclonedx
from annexa_scanner.scanner import scan_project


def make_project(root: Path) -> Path:
    (root / "app").mkdir()
    (root / "app" / "llm.py").write_text(
        "import openai\nfrom langchain_core.prompts import ChatPromptTemplate\n"
        "from google import genai\nfrom google.cloud import storage\n"
    )
    (root / "app" / "ml.py").write_text(
        "import sklearn\nimport importlib\nimportlib.import_module('torch')\n"
    )
    (root / "app" / "broken.py").write_text("def nope(:\n")
    (root / ".venv" / "lib").mkdir(parents=True)
    (root / ".venv" / "lib" / "x.py").write_text("import anthropic\n")
    (root / "venv").mkdir()
    (root / "venv" / "y.py").write_text("import anthropic\n")
    (root / "requirements.txt").write_text(
        "openai==1.54.0\nscikit_learn==1.5.2 ; python_version>'3'\n"
    )
    return root


def test_catalog_lookup_prefers_longest_module() -> None:
    assert lookup("google.genai.types") is not None
    assert lookup("google.cloud.storage") is None
    assert lookup("sklearn.linear_model") is not None


def test_scan_finds_sdks_with_locations_and_versions(tmp_path: Path) -> None:
    result = scan_project(make_project(tmp_path))
    names = {c.name: c for c in result.components}
    assert set(names) == {"openai", "langchain-core", "google-genai", "scikit-learn", "torch"}
    assert names["openai"].version == "1.54.0"
    assert names["scikit-learn"].version == "1.5.2"
    assert names["openai"].locations[0].path == "app/llm.py"
    assert names["torch"].locations[0].line == 3
    assert result.files_skipped == 1


def test_cyclonedx_output_is_valid_shape(tmp_path: Path) -> None:
    bom = to_cyclonedx(scan_project(make_project(tmp_path)))
    uuid.UUID(bom["serialNumber"].removeprefix("urn:uuid:"))
    assert bom["specVersion"] == "1.6"
    openai = next(c for c in bom["components"] if c["name"] == "openai")
    assert openai["purl"] == "pkg:pypi/openai@1.54.0"
    assert {"name": "annexa:location", "value": "app/llm.py:1"} in openai["properties"]


def test_cli_json_and_fail_on_findings(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["scan", str(make_project(tmp_path)), "--format", "json"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["bomFormat"] == "CycloneDX"
    failing = runner.invoke(app, ["scan", str(tmp_path), "--fail-on-findings"])
    assert failing.exit_code == 1
    missing = runner.invoke(app, ["scan", str(tmp_path / "nope")])
    assert missing.exit_code == 2
