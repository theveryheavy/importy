from __future__ import annotations

import ast
from pathlib import Path

from importy.models import FileImportAnalysis, ImportBinding
from importy.resolver import infer_project_root, resolve_relative_module


class ImportParseError(Exception):
    """Raised when a Python file cannot be read or parsed."""


class _UsageCollector(ast.NodeVisitor):
    def __init__(self) -> None:
        self.used: set[str] = set()

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self.used.add(node.id)

    def visit_Assign(self, node: ast.Assign) -> None:
        if any(
            isinstance(target, ast.Name) and target.id == "__all__"
            for target in node.targets
        ):
            self._collect_all_names(node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if (
            isinstance(node.target, ast.Name)
            and node.target.id == "__all__"
            and node.value is not None
        ):
            self._collect_all_names(node.value)
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if isinstance(node.target, ast.Name) and node.target.id == "__all__":
            self._collect_all_names(node.value)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "__all__"
            and func.attr in {"append", "extend"}
        ):
            for arg in node.args:
                self._collect_all_names(arg)
        self.generic_visit(node)

    def _collect_all_names(self, node: ast.AST) -> None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            self.used.add(node.value)
        elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            for element in node.elts:
                self._collect_all_names(element)
        elif isinstance(node, ast.Starred):
            self._collect_all_names(node.value)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            self._collect_all_names(node.left)
            self._collect_all_names(node.right)


def _parse_file(file_path: Path) -> ast.Module:
    try:
        source = file_path.read_bytes()
    except OSError as exc:
        raise ImportParseError(f"{file_path}: {exc.strerror or exc}") from exc

    try:
        return ast.parse(source, filename=str(file_path))
    except SyntaxError as exc:
        location = f"{file_path}:{exc.lineno}" if exc.lineno else str(file_path)
        raise ImportParseError(f"{location}: {exc.msg}") from exc
    except (ValueError, RecursionError) as exc:
        raise ImportParseError(f"{file_path}: {exc}") from exc


def _annotate_parents(tree: ast.AST) -> None:
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            setattr(child, "parent", parent)


def _collect_imports(
    tree: ast.Module,
    file_path: Path,
    project_root: Path,
) -> tuple[set[str], list[ImportBinding]]:
    modules: set[str] = set()
    bindings: list[ImportBinding] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            top_level = isinstance(getattr(node, "parent", None), ast.Module)
            for alias in node.names:
                modules.add(alias.name)
                bindings.append(
                    ImportBinding(
                        module=alias.name,
                        imported_name=None,
                        alias=alias.asname or alias.name.split(".")[0],
                        lineno=node.lineno,
                        top_level=top_level,
                        kind="import",
                    )
                )
            continue

        if not isinstance(node, ast.ImportFrom):
            continue

        top_level = isinstance(getattr(node, "parent", None), ast.Module)
        resolved = (
            resolve_relative_module(file_path, project_root, node.level, node.module)
            if node.level
            else node.module
        )

        if node.module is None:
            for alias in node.names:
                if alias.name == "*":
                    if resolved:
                        modules.add(resolved)
                    bindings.append(
                        ImportBinding(
                            module=resolved or "*",
                            imported_name="*",
                            alias="*",
                            lineno=node.lineno,
                            top_level=top_level,
                            kind="from",
                        )
                    )
                    continue

                module_name = f"{resolved}.{alias.name}" if resolved else alias.name
                modules.add(module_name)
                bindings.append(
                    ImportBinding(
                        module=module_name,
                        imported_name=alias.name,
                        alias=alias.asname or alias.name,
                        lineno=node.lineno,
                        top_level=top_level,
                        kind="from",
                    )
                )
            continue

        module_name = resolved or node.module
        modules.add(module_name)
        for alias in node.names:
            bindings.append(
                ImportBinding(
                    module=module_name,
                    imported_name=alias.name,
                    alias=alias.asname or alias.name,
                    lineno=node.lineno,
                    top_level=top_level,
                    kind="from",
                )
            )

    return modules, bindings


def analyze_file_imports(
    file_path: str,
    project_root: str | Path | None = None,
    collect_usage: bool = True,
) -> FileImportAnalysis:
    path = Path(file_path)
    tree = _parse_file(path)
    _annotate_parents(tree)

    root = Path(project_root).resolve() if project_root else infer_project_root(path)
    modules, bindings = _collect_imports(tree, path, root)

    used_names: set[str] = set()
    if collect_usage:
        collector = _UsageCollector()
        try:
            collector.visit(tree)
        except RecursionError as exc:
            raise ImportParseError(
                f"{path}: expression nesting is too deep to analyze usage"
            ) from exc
        used_names = collector.used

    return FileImportAnalysis(
        modules=sorted(modules),
        bindings=bindings,
        used_names=used_names,
    )


def extract_import_modules(
    file_path: str,
    project_root: str | Path | None = None,
) -> list[str]:
    return analyze_file_imports(
        file_path,
        project_root=project_root,
        collect_usage=False,
    ).modules


def extract_imports(file_path: str) -> list[str]:
    return extract_import_modules(file_path)
