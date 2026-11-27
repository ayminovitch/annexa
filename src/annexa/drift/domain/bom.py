from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

MAX_COMPONENTS = 5000


@dataclass(frozen=True, kw_only=True)
class BomComponent:
    name: str
    version: str = "unpinned"
    component_type: str = "library"

    @property
    def key(self) -> tuple[str, str]:
        return (self.component_type, self.name.lower())


@dataclass(frozen=True, kw_only=True)
class BomSnapshot:
    components: tuple[BomComponent, ...]

    @classmethod
    def from_cyclonedx(cls, data: Mapping[str, Any]) -> "BomSnapshot":
        raw = data.get("components", [])
        if not isinstance(raw, list):
            raise ValueError("components must be a list")
        if len(raw) > MAX_COMPONENTS:
            raise ValueError(f"at most {MAX_COMPONENTS} components are accepted")
        unique: dict[tuple[str, str], BomComponent] = {}
        for item in raw:
            if not isinstance(item, Mapping) or not isinstance(item.get("name"), str):
                continue
            component = BomComponent(
                name=item["name"][:200],
                version=str(item.get("version") or "unpinned")[:100],
                component_type=str(item.get("type") or "library")[:50],
            )
            unique[component.key] = component
        return cls(components=tuple(sorted(unique.values(), key=lambda c: c.key)))

    def to_cyclonedx(self) -> dict[str, Any]:
        return {
            "bomFormat": "CycloneDX",
            "specVersion": "1.6",
            "components": [
                {"type": c.component_type, "name": c.name, "version": c.version}
                for c in self.components
            ],
        }


@dataclass(frozen=True, kw_only=True)
class BomDiff:
    added: tuple[BomComponent, ...]
    removed: tuple[BomComponent, ...]
    changed: tuple[tuple[BomComponent, BomComponent], ...]

    @property
    def has_drift(self) -> bool:
        return bool(self.added or self.removed or self.changed)

    def summary(self) -> dict[str, list[str]]:
        return {
            "added": [f"{c.name}@{c.version}" for c in self.added],
            "removed": [f"{c.name}@{c.version}" for c in self.removed],
            "changed": [f"{a.name}: {a.version} -> {b.version}" for a, b in self.changed],
        }

    def format_pr_comment(self, affected_systems: list[str]) -> str:
        if not self.has_drift:
            return (
                "### Annexa compliance impact\n"
                "No AI component changes compared with the default branch."
            )
        lines = [
            "### Annexa compliance impact: AI components changed",
            "Merging this pull request will send these systems back for review:"
            if affected_systems
            else "No registered AI system is linked to this repository yet.",
        ]
        lines.extend(f"- {_md(name)}" for name in affected_systems)
        lines.append("")
        for comp in self.added:
            lines.append(f"- Added `{_md(comp.name)}` {_md(comp.version)}")
        for comp in self.removed:
            lines.append(f"- Removed `{_md(comp.name)}` {_md(comp.version)}")
        for before, after in self.changed:
            lines.append(
                f"- Changed `{_md(before.name)}` {_md(before.version)} to {_md(after.version)}"
            )
        return "\n".join(lines)


def _md(value: str) -> str:
    return value.replace("`", "'").replace("\n", " ").replace("@", "@​")


def diff_boms(baseline: BomSnapshot, candidate: BomSnapshot) -> BomDiff:
    base = {c.key: c for c in baseline.components}
    cand = {c.key: c for c in candidate.components}
    return BomDiff(
        added=tuple(cand[k] for k in sorted(cand.keys() - base.keys())),
        removed=tuple(base[k] for k in sorted(base.keys() - cand.keys())),
        changed=tuple(
            (base[k], cand[k])
            for k in sorted(base.keys() & cand.keys())
            if base[k].version != cand[k].version
        ),
    )
