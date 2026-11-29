from pathlib import Path

import yaml

from annexa.compliance.domain.catalog import Catalog, CatalogEntry


def load_catalog(path: Path) -> Catalog:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    entries = tuple(
        CatalogEntry(
            key=str(item["key"]),
            name=str(item["name"]),
            vendor=str(item["vendor"]),
            website=str(item["website"]),
            category=str(item["category"]),
            description=" ".join(str(item["description"]).split()),
        )
        for item in data["tools"]
    )
    keys = [e.key for e in entries]
    if len(keys) != len(set(keys)):
        raise ValueError("Catalogue keys must be unique.")
    return Catalog(version=str(data["version"]), entries=entries)
