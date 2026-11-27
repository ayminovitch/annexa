# annexa-scanner

Finds AI SDKs, model libraries and vector stores in a Python codebase with static AST analysis, without running the code, and writes a CycloneDX 1.6 AI-BOM.

```bash
annexa-scan scan .                          # table with first location of each component
annexa-scan scan . -f json -o ai-bom.json   # CycloneDX with purls, versions and file:line locations
annexa-scan scan . --fail-on-findings       # exit 1 if anything is found
annexa-scan report .                        # send a signed AI-BOM to Annexa from CI
```

Versions come from `requirements*.txt`, `uv.lock` or `poetry.lock`. Virtual environments, `node_modules`, build output and hidden directories are skipped.
