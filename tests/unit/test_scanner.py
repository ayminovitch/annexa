import json
import uuid
from pathlib import Path

from typer.testing import CliRunner

from annexa_scanner.catalog import lookup
from annexa_scanner.cli import app
from annexa_scanner.cyclonedx import to_cyclonedx
from annexa_scanner.scanner import Location, classify_model, scan_project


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


def test_scan_javascript_typescript_with_lockfile_versions(tmp_path: Path) -> None:
    (tmp_path / "web" / "src").mkdir(parents=True)
    (tmp_path / "web" / "src" / "chat.ts").write_text(
        'import OpenAI from "openai";\n'
        "import { streamText } from 'ai';\n"
        'import { openai } from "@ai-sdk/openai";\n'
        "const Anthropic = require('@anthropic-ai/sdk');\n"
        'import "./local";\n'
        'const result = streamText({ model: openai("gpt-4.1-mini") });\n'
        "const client = new Anthropic();\n"
        'await client.messages.create({ model: "claude-sonnet-4-5", max_tokens: 10 });\n'
    )
    (tmp_path / "web" / "src" / "vision.jsx").write_text(
        "const faceapi = await import('face-api.js');\n"
    )
    (tmp_path / "web" / "node_modules" / "openai").mkdir(parents=True)
    (tmp_path / "web" / "node_modules" / "openai" / "index.js").write_text("require('cohere-ai')")
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"ai": "^5.0.10"}}))
    (tmp_path / "package-lock.json").write_text(
        json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "": {},
                    "node_modules/openai": {"version": "5.20.1"},
                    "node_modules/@anthropic-ai/sdk": {"version": "0.60.0"},
                    "node_modules/x/node_modules/openai": {"version": "1.0.0"},
                },
            }
        )
    )
    result = scan_project(tmp_path)
    found = {(c.ecosystem, c.name): c for c in result.components}
    assert found[("npm", "openai")].version == "5.20.1"
    assert found[("npm", "@anthropic-ai/sdk")].version == "0.60.0"
    assert found[("npm", "ai")].version == "5.0.10"
    assert found[("npm", "@ai-sdk/openai")].category == "orchestration"
    assert found[("npm", "face-api.js")].category == "biometrics"
    assert ("npm", "cohere-ai") not in found
    assert found[("hosted-model", "gpt-4.1-mini")].locations[0].line == 6
    assert ("hosted-model", "claude-sonnet-4-5") in found

    bom = to_cyclonedx(result)
    anthropic_sdk = next(c for c in bom["components"] if c["name"] == "@anthropic-ai/sdk")
    assert anthropic_sdk["purl"] == "pkg:npm/%40anthropic-ai/sdk@0.60.0"
    model = next(c for c in bom["components"] if c["name"] == "gpt-4.1-mini")
    assert model["type"] == "machine-learning-model" and "purl" not in model


def test_scan_notebooks_and_model_references(tmp_path: Path) -> None:
    notebook = {
        "cells": [
            {"cell_type": "markdown", "source": ["import openai"]},
            {
                "cell_type": "code",
                "source": ["%pip install transformers\n", "import transformers\n"],
            },
            {
                "cell_type": "code",
                "source": [
                    "from transformers import AutoModel\n",
                    'm = AutoModel.from_pretrained("bert-base-uncased")\n',
                    'e = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")\n',
                ],
            },
            {"cell_type": "code", "source": ["def broken(:\n"]},
        ]
    }
    (tmp_path / "explore.ipynb").write_text(json.dumps(notebook))
    (tmp_path / "serve.py").write_text(
        "from openai import OpenAI\n"
        'OpenAI().chat.completions.create(model="gpt-4o", messages=[])\n'
        'settings(model="default", model_name=name)\n'
        'load(model="config.yaml")\n'
    )
    result = scan_project(tmp_path)
    found = {(c.ecosystem, c.name): c for c in result.components}
    assert found[("pypi", "transformers")].locations[0] == Location("explore.ipynb#cell2", 2)
    hf = found[("huggingface", "sentence-transformers/all-MiniLM-L6-v2")]
    assert hf.purl == "pkg:huggingface/sentence-transformers/all-MiniLM-L6-v2"
    assert ("hosted-model", "bert-base-uncased") in found
    assert ("hosted-model", "gpt-4o") in found
    assert not any(name in {"default", "config.yaml"} for _, name in found)
    assert ("pypi", "openai") in found


def test_classify_model_rejects_noise() -> None:
    assert classify_model("meta-llama/Llama-3.1-8B-Instruct") == "huggingface"
    assert classify_model("gpt-4o-mini") == "hosted-model"
    assert classify_model("anthropic.claude-3-haiku-20240307-v1:0") == "hosted-model"
    for noise in ("auto", "User", "path/to/file.json", "https://x.test/m", "a/b/c", "my model"):
        assert classify_model(noise) is None
