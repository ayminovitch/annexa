from pathlib import Path

import yaml

from annexa.compliance.domain.frameworks import Control, Framework, Signal


def _coverage(control: dict[str, object]) -> str:
    value = str(control.get("coverage") or "full")
    if value not in ("full", "partial"):
        raise ValueError(f"Coverage must be full or partial, not {value}.")
    return value


def load_frameworks(path: Path) -> tuple[Framework, ...]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    frameworks: list[Framework] = []
    for item in data["frameworks"]:
        controls = tuple(
            Control(
                id=str(c["id"]),
                title=str(c["title"]),
                group=str(c["group"]),
                signals=tuple(Signal(s) for s in c.get("signals") or []),
                annexa=" ".join(str(c["annexa"]).split()),
                ai_act=tuple(str(a) for a in c.get("ai_act") or []),
                partial_only=_coverage(c) == "partial",
            )
            for c in item["controls"]
        )
        ids = [c.id for c in controls]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Control ids must be unique in {item['key']}.")
        frameworks.append(
            Framework(
                key=str(item["key"]),
                name=str(item["name"]),
                version=str(item["version"]),
                source=str(item["source"]),
                summary=" ".join(str(item["summary"]).split()),
                controls=controls,
            )
        )
    keys = [f.key for f in frameworks]
    if len(keys) != len(set(keys)):
        raise ValueError("Framework keys must be unique.")
    return tuple(frameworks)
