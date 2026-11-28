import json
import uuid
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from annexa_scanner.scanner import DetectedComponent, ScanResult


def _tool_version() -> str:
    try:
        return version("annexa-scanner")
    except PackageNotFoundError:
        return "0.0.0"


def _component(c: DetectedComponent) -> dict[str, Any]:
    entry: dict[str, Any] = {"type": c.component_type, "bom-ref": c.ref, "name": c.name}
    if c.version:
        entry["version"] = c.version
    if c.purl:
        entry["purl"] = c.purl
    entry["properties"] = [
        {"name": "annexa:category", "value": c.category},
        {"name": "annexa:ecosystem", "value": c.ecosystem},
        *(
            {"name": "annexa:location", "value": f"{loc.path}:{loc.line}"}
            for loc in c.locations[:50]
        ),
    ]
    return entry


def to_cyclonedx(result: ScanResult, *, serial: uuid.UUID | None = None) -> dict[str, Any]:
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "serialNumber": f"urn:uuid:{serial or uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
            "tools": {
                "components": [
                    {
                        "type": "application",
                        "name": "annexa-scanner",
                        "version": _tool_version(),
                    }
                ]
            },
            "component": {
                "type": "application",
                "name": result.root.name,
                "bom-ref": "root",
            },
        },
        "components": [_component(c) for c in result.components],
    }


def dumps(result: ScanResult) -> str:
    return json.dumps(to_cyclonedx(result), indent=2)
