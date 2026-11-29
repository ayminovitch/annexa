from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    key: str
    name: str
    vendor: str
    website: str
    category: str
    description: str


@dataclass(frozen=True, slots=True)
class Catalog:
    version: str
    entries: tuple[CatalogEntry, ...]

    def get(self, key: str) -> CatalogEntry | None:
        return next((e for e in self.entries if e.key == key), None)

    def categories(self) -> list[tuple[str, list[CatalogEntry]]]:
        grouped: dict[str, list[CatalogEntry]] = {}
        for entry in self.entries:
            grouped.setdefault(entry.category, []).append(entry)
        return sorted(grouped.items())
