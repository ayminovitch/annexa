import ast
import json
import os
import re
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from annexa_scanner.catalog import lookup, lookup_npm, npm_package_name

SKIP_DIRS = frozenset(
    {
        "node_modules",
        "site-packages",
        "dist-packages",
        "venv",
        "env",
        "build",
        "dist",
        "out",
        "coverage",
        "__pycache__",
        "migrations",
        "vendor",
    }
)
JS_SUFFIXES = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"})
MAX_FILE_BYTES = 2_000_000
MAX_LOCATIONS = 50
_REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*==\s*([^\s;#]+)")
_JS_IMPORT = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(\s*|\brequire\s*\(\s*|^\s*import\s+)["'`]([^"'`\s]+)["'`]""",
    re.MULTILINE,
)
_JS_MODEL_FIELD = re.compile(
    r"""\b(?:model|modelId|modelName|model_name|deploymentName)\s*[:=]\s*["'`]([^"'`\n$]{2,120})["'`]"""
)
_JS_PROVIDER_CALL = re.compile(
    r"""\b(?:openai|anthropic|google|vertex|mistral|groq|openrouter|bedrock|azure|xai|cohere)"""
    r"""(?:\.(?:chat|languageModel|responses|textEmbeddingModel|embedding))?"""
    r"""\(\s*["'`]([^"'`\n$]{2,120})["'`]"""
)
_JS_PIPELINE = re.compile(r"""\bpipeline\(\s*["'][^"']+["']\s*,\s*["'`]([^"'`\n$]{2,120})["'`]""")
_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{1,119}$")
_NOT_MODELS = frozenset(
    {"default", "auto", "none", "null", "true", "false", "test", "string", "model", "custom"}
)
MODEL_KWARGS = frozenset(
    {
        "model",
        "model_name",
        "model_id",
        "repo_id",
        "pretrained_model_name_or_path",
        "deployment_name",
        "engine",
    }
)
MODEL_LOADERS = frozenset(
    {
        "from_pretrained",
        "SentenceTransformer",
        "CrossEncoder",
        "hf_hub_download",
        "snapshot_download",
        "load_model",
    }
)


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
    ecosystem: str = "pypi"
    version: str | None = None
    locations: list[Location] = field(default_factory=list)

    @property
    def is_model(self) -> bool:
        return self.ecosystem in {"huggingface", "hosted-model"}

    @property
    def component_type(self) -> str:
        return "machine-learning-model" if self.is_model else "library"

    @property
    def purl(self) -> str | None:
        if self.ecosystem == "pypi":
            base = f"pkg:pypi/{canonical(self.name)}"
        elif self.ecosystem == "npm":
            base = "pkg:npm/" + "/".join(quote(p, safe="") for p in self.name.split("/"))
        elif self.ecosystem == "huggingface":
            base = f"pkg:huggingface/{self.name}"
        else:
            return None
        return f"{base}@{self.version}" if self.version else base

    @property
    def ref(self) -> str:
        return self.purl or f"model:{self.name}"


@dataclass
class ScanResult:
    root: Path
    components: list[DetectedComponent]
    files_scanned: int
    files_skipped: int


def classify_model(value: str) -> str | None:
    cleaned = value.strip()
    if not _MODEL_ID.match(cleaned) or cleaned.lower() in _NOT_MODELS:
        return None
    if not any(ch.isalpha() for ch in cleaned) or cleaned.startswith(("http", "/", ".")):
        return None
    if cleaned.endswith((".py", ".json", ".yaml", ".yml", ".txt", ".csv")):
        return None
    if cleaned.count("/") == 1 and ":" not in cleaned:
        return "huggingface"
    if "/" in cleaned:
        return None
    if not any(ch.isdigit() for ch in cleaned) and "-" not in cleaned:
        return None
    return "hosted-model"


class _PythonVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.imports: list[tuple[str, int]] = []
        self.models: list[tuple[str, int]] = []

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.imports.append((alias.name, node.lineno))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module and node.level == 0:
            self.imports.append((node.module, node.lineno))
            for alias in node.names:
                self.imports.append((f"{node.module}.{alias.name}", node.lineno))

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        first = node.args[0] if node.args else None
        if (
            name in {"import_module", "__import__"}
            and isinstance(first, ast.Constant)
            and isinstance(first.value, str)
        ):
            self.imports.append((first.value, node.lineno))
        if (
            name in MODEL_LOADERS
            and isinstance(first, ast.Constant)
            and isinstance(first.value, str)
        ):
            self.models.append((first.value, node.lineno))
        for keyword in node.keywords:
            value = keyword.value
            if (
                keyword.arg in MODEL_KWARGS
                and isinstance(value, ast.Constant)
                and isinstance(value.value, str)
            ):
                self.models.append((value.value, node.lineno))
        self.generic_visit(node)


def iter_source_files(root: Path) -> Iterator[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS)
        for filename in sorted(filenames):
            suffix = Path(filename).suffix
            if suffix in {".py", ".ipynb"} or (suffix in JS_SUFFIXES and ".min." not in filename):
                yield Path(dirpath) / filename


def _notebook_cells(raw: bytes) -> list[tuple[int, str]]:
    data = json.loads(raw)
    cells = data.get("cells", []) if isinstance(data, dict) else []
    code: list[tuple[int, str]] = []
    for index, cell in enumerate(cells, start=1):
        if not isinstance(cell, dict) or cell.get("cell_type") != "code":
            continue
        source = cell.get("source", "")
        text = "".join(source) if isinstance(source, list) else str(source)
        lines = [
            "" if line.lstrip().startswith(("%", "!", "?")) else line for line in text.splitlines()
        ]
        code.append((index, "\n".join(lines)))
    return code


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


class _Collector:
    def __init__(self) -> None:
        self.detected: dict[tuple[str, str], DetectedComponent] = {}

    def add(self, ecosystem: str, name: str, category: str, location: Location) -> None:
        component = self.detected.setdefault(
            (ecosystem, name),
            DetectedComponent(name=name, category=category, ecosystem=ecosystem),
        )
        if location not in component.locations and len(component.locations) < MAX_LOCATIONS:
            component.locations.append(location)

    def add_model(self, value: str, location: Location) -> None:
        ecosystem = classify_model(value)
        if ecosystem is not None:
            self.add(ecosystem, value.strip(), "model", location)

    def python(self, source: str | bytes, path: str, *, cell: int | None = None) -> None:
        tree = ast.parse(source, filename=path)
        visitor = _PythonVisitor()
        visitor.visit(tree)
        label = f"{path}#cell{cell}" if cell is not None else path
        for module, line in visitor.imports:
            known = lookup(module)
            if known is not None:
                self.add("pypi", known.package, known.category, Location(label, line))
        for value, line in visitor.models:
            self.add_model(value, Location(label, line))

    def javascript(self, text: str, path: str) -> None:
        for match in _JS_IMPORT.finditer(text):
            known = lookup_npm(match.group(1))
            if known is not None:
                self.add(
                    "npm",
                    known.package,
                    known.category,
                    Location(path, _line_of(text, match.start())),
                )
        for pattern in (_JS_MODEL_FIELD, _JS_PROVIDER_CALL, _JS_PIPELINE):
            for match in pattern.finditer(text):
                self.add_model(match.group(1), Location(path, _line_of(text, match.start())))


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


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def npm_versions(root: Path) -> dict[str, str]:
    versions: dict[str, str] = {}
    manifest = _load_json(root / "package.json")
    if isinstance(manifest, dict):
        for section in ("dependencies", "devDependencies", "optionalDependencies"):
            deps = manifest.get(section)
            if isinstance(deps, dict):
                for name, spec in deps.items():
                    if isinstance(spec, str) and re.match(r"^[\^~]?\d", spec):
                        versions[name] = spec.lstrip("^~")
    lock = _load_json(root / "package-lock.json")
    if isinstance(lock, dict):
        packages = lock.get("packages")
        if isinstance(packages, dict):
            for key, meta in packages.items():
                if key.startswith("node_modules/") and isinstance(meta, dict):
                    name = key.rsplit("node_modules/", 1)[1]
                    if isinstance(meta.get("version"), str) and "node_modules/" not in key[13:]:
                        versions[name] = meta["version"]
        legacy = lock.get("dependencies")
        if isinstance(legacy, dict):
            for name, meta in legacy.items():
                if isinstance(meta, dict) and isinstance(meta.get("version"), str):
                    versions.setdefault(name, meta["version"])
    return versions


def scan_project(root: Path) -> ScanResult:
    root = root.resolve()
    collector = _Collector()
    scanned = skipped = 0
    for path in iter_source_files(root):
        relative = path.relative_to(root).as_posix()
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                skipped += 1
                continue
            raw = path.read_bytes()
            if path.suffix == ".py":
                collector.python(raw, relative)
            elif path.suffix == ".ipynb":
                for cell, source in _notebook_cells(raw):
                    try:
                        collector.python(source, relative, cell=cell)
                    except SyntaxError:
                        continue
            else:
                collector.javascript(raw.decode("utf-8", errors="ignore"), relative)
        except (SyntaxError, ValueError, OSError):
            skipped += 1
            continue
        scanned += 1
    python_versions = pinned_versions(root)
    js_versions = npm_versions(root)
    for component in collector.detected.values():
        if component.ecosystem == "pypi":
            component.version = python_versions.get(canonical(component.name))
        elif component.ecosystem == "npm":
            package = npm_package_name(component.name) or component.name
            component.version = js_versions.get(package)
    return ScanResult(
        root=root,
        components=sorted(
            collector.detected.values(), key=lambda c: (c.is_model, c.ecosystem, c.name)
        ),
        files_scanned=scanned,
        files_skipped=skipped,
    )
