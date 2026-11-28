# annexa-scanner

Finds AI SDKs, model libraries, vector stores and model identifiers in Python, JavaScript, TypeScript and Jupyter notebooks, without running the code, and writes a CycloneDX 1.6 AI-BOM.

```bash
pipx install annexa-scanner

annexa-scan scan .                                   # table with the first location of each component
annexa-scan scan . -f cyclonedx -o ai-bom.cdx.json   # CycloneDX with purls, versions and file:line locations
annexa-scan scan . --fail-on-findings                # exit 1 if anything is found
annexa-scan report .                                 # send a signed AI-BOM to Annexa from CI
```

What it detects:

- Python imports, including `importlib.import_module`, read with the `ast` module.
- JavaScript and TypeScript `import`, `require()` and dynamic `import()` of known AI packages, including the `@ai-sdk/*` and `@langchain/*` families.
- Code cells in `.ipynb` notebooks, with `%` and `!` magics ignored. Locations point at the cell, such as `explore.ipynb#cell3:2`.
- Model identifiers passed to SDKs: `model=`, `model:`, `from_pretrained(...)`, `SentenceTransformer(...)`, `pipeline(task, model)` and AI SDK provider calls like `openai("gpt-4.1-mini")`. Hugging Face ids become `pkg:huggingface` components; hosted model names become `machine-learning-model` components.

Versions come from `requirements*.txt`, `uv.lock`, `poetry.lock`, `package.json` and `package-lock.json`. Virtual environments, `node_modules`, build output, minified bundles and hidden directories are skipped.

In GitHub Actions, use the `ayminovitch/annexa` action described in [docs/ci-integration.md](https://github.com/ayminovitch/annexa/blob/master/docs/ci-integration.md).
