from __future__ import annotations

from functools import lru_cache
import importlib.util
import os
from pathlib import Path
import sys
import sysconfig

from importy.models import ImportType


IGNORED_DIRS = {
    "__pycache__",
    ".git",
    ".hg",
    ".svn",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    "build",
    "dist",
    ".eggs",
    ".nox",
    ".venv",
    "venv",
    "env",
    "node_modules",
}

SOURCE_DIRS = {"src", "lib"}

HEAVY_MODULES = {
    "cv2",
    "matplotlib",
    "numpy",
    "pandas",
    "plotly",
    "PyQt5",
    "PySide6",
    "scipy",
    "seaborn",
    "sklearn",
    "spacy",
    "tensorflow",
    "torch",
    "transformers",
}


def iter_python_files(root: Path) -> list[Path]:
    """Return every Python file under root, skipping caches, builds, and hidden dirs."""
    root = root.resolve()
    files: list[Path] = []

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in IGNORED_DIRS and not name.startswith(".")
        )
        for filename in sorted(filenames):
            if filename.endswith(".py") and not filename.startswith("."):
                files.append(Path(dirpath) / filename)

    return sorted(files)


def infer_project_root(file_path: Path) -> Path:
    """Walk above the file's package chain to the directory that contains it."""
    current = file_path.resolve().parent
    while (current / "__init__.py").exists():
        parent = current.parent
        if parent == current:
            break
        current = parent
    return current


def is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def resolve_relative_module(
    file_path: Path,
    project_root: Path,
    level: int,
    module: str | None,
) -> str | None:
    """Resolve a relative import; non-package src/ and lib/ prefixes are roots."""
    try:
        relative = file_path.resolve().relative_to(project_root.resolve())
    except ValueError:
        return None

    package_parts = list(relative.parts[:-1])
    if (
        package_parts
        and package_parts[0] in SOURCE_DIRS
        and not (project_root / package_parts[0] / "__init__.py").exists()
    ):
        package_parts = package_parts[1:]

    if level < 1 or level > len(package_parts):
        return None

    base = package_parts[: len(package_parts) - (level - 1)]
    if module:
        base.extend(module.split("."))
    return ".".join(base) if base else None


def discover_local_modules(project_root: Path) -> dict[str, Path]:
    """Map import names to files, including aliases without a src/ or lib/ prefix."""
    project_root = project_root.resolve()
    modules: dict[str, Path] = {}
    package_prefix = (
        project_root.name if (project_root / "__init__.py").exists() else None
    )

    for path in iter_python_files(project_root):
        relative = path.relative_to(project_root)
        parts = list(relative.parts)
        module_parts = parts[:-1] if path.name == "__init__.py" else parts[:-1] + [path.stem]
        if not module_parts:
            continue

        module_name = ".".join(module_parts)
        modules[module_name] = path
        modules.setdefault(module_parts[0], path)

        # A src/ or lib/ source root is importable without the container directory.
        if (
            module_parts[0] in SOURCE_DIRS
            and len(module_parts) > 1
            and not (project_root / module_parts[0] / "__init__.py").exists()
        ):
            modules.setdefault(".".join(module_parts[1:]), path)
            modules.setdefault(module_parts[1], path)

        if package_prefix:
            modules[f"{package_prefix}.{module_name}"] = path
            modules.setdefault(package_prefix, project_root / "__init__.py")

    return modules


def classify_import(module_name: str, local_modules: dict[str, Path]) -> ImportType:
    top = module_name.split(".")[0]
    if module_name in local_modules or top in local_modules:
        return "local"
    if top in sys.stdlib_module_names:
        return "stdlib"
    return _classify_external(top)


@lru_cache(maxsize=4096)
def _classify_external(top: str) -> ImportType:
    try:
        spec = importlib.util.find_spec(top)
    except (ImportError, ValueError):
        return "unresolved"

    if spec is None:
        return "unresolved"

    origin = spec.origin or ""
    if origin in {"built-in", "frozen"}:
        return "stdlib"
    if not origin:
        return "third_party" if spec.submodule_search_locations is not None else "unresolved"
    if "site-packages" in origin or "dist-packages" in origin:
        return "third_party"

    stdlib_dir = sysconfig.get_paths().get("stdlib")
    if stdlib_dir and is_relative_to(Path(origin), Path(stdlib_dir)):
        return "stdlib"
    return "third_party"


def edge_target_path(
    module_name: str,
    local_modules: dict[str, Path],
    project_root: Path,
) -> str | None:
    """Resolve the longest importable prefix of module_name to a project file."""
    parts = module_name.split(".")
    for end in range(len(parts), 0, -1):
        target = local_modules.get(".".join(parts[:end]))
        if target:
            try:
                return str(target.relative_to(project_root))
            except ValueError:
                return None
    return None
