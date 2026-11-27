import ast
import os
import re
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from annexa_scanner.catalog import lookup

SKIP_DIRS = frozenset(
    {
        "node_modules",
        "site-packages",
        "dist-packages",
        "venv",
        "env",
        "build",
        "dist",
        "__pycache__",
        "migrations",
    }
)
MAX_FILE_BYTES = 2_000_000
_REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*==\s*([^\s;#]+)")


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass(frozen=True)
class Location:
    path: str
    line: int


@dataclass
class DetectedComponent:
    name: str
    category: str
    version: str | None = None
    locations: list[Location] = field(default_factory=list)

    @property
    def purl(self) -> str:
        base = f"pkg:pypi/{canonical(self.name)}"
        return f"{base}@{self.version}" if self.version else base


@dataclass
class ScanResult:
    root: Path
    components: list[DetectedComponent]
    files_scanned: int
    files_skipped: int


class _ImportVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.found: list[tuple[str, int]] = []

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.found.append((alias.name, node.lineno))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module and node.level == 0:
            self.found.append((node.module, node.lineno))
            for alias in node.names:
                self.found.append((f"{node.module}.{alias.name}", node.lineno))

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if (
            name in {"import_module", "__import__"}
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            self.found.append((node.args[0].value, node.lineno))
        self.generic_visit(node)


def iter_python_files(root: Path) -> Iterator[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS)
        for filename in sorted(filenames):
            if filename.endswith(".py"):
                yield Path(dirpath) / filename


def pinned_versions(root: Path) -> dict[str, str]:
    versions: dict[str, str] = {}
    for req in sorted(root.glob("requirements*.txt")):
        for line in req.read_text(encoding="utf-8", errors="ignore").splitlines():
            match = _REQUIREMENT.match(line)
            if match:
                versions[canonical(match.group(1))] = match.group(2)
    for lock_name in ("poetry.lock", "uv.lock"):
        lock = root / lock_name
        if lock.is_file():
            try:
                data = tomllib.loads(lock.read_text(encoding="utf-8"))
            except tomllib.TOMLDecodeError:
                continue
            for package in data.get("package", []):
                name, version = package.get("name"), package.get("version")
                if isinstance(name, str) and isinstance(version, str):
                    versions[canonical(name)] = version
    return versions


def scan_project(root: Path) -> ScanResult:
    root = root.resolve()
    detected: dict[str, DetectedComponent] = {}
    scanned = skipped = 0
    for path in iter_python_files(root):
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                skipped += 1
                continue
            tree = ast.parse(path.read_bytes(), filename=str(path))
        except (SyntaxError, ValueError, OSError):
            skipped += 1
            continue
        scanned += 1
        visitor = _ImportVisitor()
        visitor.visit(tree)
        relative = path.relative_to(root).as_posix()
        seen: set[tuple[str, int]] = set()
        for module, line in visitor.found:
            known = lookup(module)
            if known is None or (known.package, line) in seen:
                continue
            seen.add((known.package, line))
            component = detected.setdefault(
                known.package,
                DetectedComponent(name=known.package, category=known.category),
            )
            component.locations.append(Location(relative, line))
    versions = pinned_versions(root)
    for component in detected.values():
        component.version = versions.get(canonical(component.name))
    return ScanResult(
        root=root,
        components=sorted(detected.values(), key=lambda c: c.name),
        files_scanned=scanned,
        files_skipped=skipped,
    )
