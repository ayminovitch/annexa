from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, kw_only=True)
class BomComponent:
    name: str
    version: str = "unpinned"
    component_type: str = "library"


@dataclass(frozen=True, kw_only=True)
class BomSnapshot:
    components: tuple[BomComponent, ...]

    @classmethod
    def from_cyclonedx(cls, data: Mapping[str, Any]) -> "BomSnapshot":
        raw_components = data.get("components", [])
        parsed = [
            BomComponent(
                name=str(item["name"]),
                version=str(item.get("version", "unpinned")),
                component_type=str(item.get("type", "library")),
            )
            for item in raw_components
            if isinstance(item, Mapping) and "name" in item
        ]
        parsed.sort(key=lambda c: (c.name, c.version, c.component_type))
        return cls(components=tuple(parsed))


@dataclass(frozen=True, kw_only=True)
class BomDiff:
    added: tuple[BomComponent, ...]
    removed: tuple[BomComponent, ...]
    changed: tuple[tuple[BomComponent, BomComponent], ...]

    @property
    def has_drift(self) -> bool:
        return bool(self.added or self.removed or self.changed)

    def format_pr_comment(self) -> str:
        if not self.has_drift:
            return (
                "### Annexa Compliance Impact\n"
                "No AI-BOM drift detected against the main branch baseline."
            )

        lines = [
            "### Annexa Compliance Impact: Drift Detected",
            "This PR modifies AI components and may invalidate existing "
            "EU AI Act assessments:",
        ]
        for comp in self.added:
            lines.append(f"- **Added:** `{comp.name}` (`{comp.version}`)")
        for comp in self.removed:
            lines.append(f"- **Removed:** `{comp.name}` (`{comp.version}`)")
        for before, after in self.changed:
            lines.append(
                f"- **Changed:** `{before.name}` "
                f"(`{before.version}` -> `{after.version}`)"
            )
        return "\n".join(lines)


def diff_boms(baseline: BomSnapshot, candidate: BomSnapshot) -> BomDiff:
    base_map = {c.name: c for c in baseline.components}
    cand_map = {c.name: c for c in candidate.components}

    added = tuple(cand_map[name] for name in sorted(cand_map) if name not in base_map)
    removed = tuple(base_map[name] for name in sorted(base_map) if name not in cand_map)
    changed = tuple(
        (base_map[name], cand_map[name])
        for name in sorted(base_map.keys() & cand_map.keys())
        if base_map[name] != cand_map[name]
    )
    return BomDiff(added=added, removed=removed, changed=changed)
