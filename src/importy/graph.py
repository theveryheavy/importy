from __future__ import annotations

from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from importy.models import (
    DeadImport,
    FileImportAnalysis,
    GraphData,
    GraphEdge,
    Insights,
    LazySuggestion,
)
from importy.parser import ImportParseError, analyze_file_imports
from importy.resolver import (
    HEAVY_MODULES,
    SOURCE_DIRS,
    classify_import,
    discover_local_modules,
    edge_target_path,
    infer_project_root,
    is_relative_to,
    iter_python_files,
)


class GraphBuildError(Exception):
    """Raised when a scan cannot build a dependency graph."""


class PathNotFoundError(GraphBuildError):
    """Raised when the scan path does not exist."""


class InvalidInputError(GraphBuildError):
    """Raised when the scan path or project root is not supported."""


class InvalidProjectRootError(InvalidInputError):
    """Raised when the provided project root does not exist or is not a directory."""


def _resolve_entry_and_root(entry_path: str, project_root: str | None) -> tuple[Path, Path]:
    entry = Path(entry_path).resolve()
    if not entry.exists():
        raise PathNotFoundError(f"Path not found: {entry_path}")

    if project_root is not None:
        root = Path(project_root).resolve()
        if not root.exists() or not root.is_dir():
            raise InvalidProjectRootError(
                f"Invalid project root directory: {project_root}"
            )
    elif entry.is_dir():
        root = entry
    else:
        root = infer_project_root(entry)

    if not is_relative_to(entry, root):
        raise InvalidInputError("Provided path is not inside the project root.")
    if entry.is_file() and entry.suffix.lower() != ".py":
        raise InvalidInputError("Only .py files are supported when passing a single file path.")
    return entry, root


def _scan_files(entry: Path, entry_path: str) -> list[Path]:
    if entry.is_file():
        return [entry]
    files = iter_python_files(entry)
    if not files:
        raise InvalidInputError(f"No Python files found in directory: {entry_path}")
    return files


def _analysis_details(
    analysis: FileImportAnalysis,
) -> list[tuple[str, list[str], bool]]:
    names_by_module: dict[str, set[str]] = defaultdict(set)
    top_level_by_module: dict[str, bool] = defaultdict(bool)
    for binding in analysis.bindings:
        if binding.imported_name and binding.imported_name != "*":
            names_by_module[binding.module].add(binding.imported_name)
        if binding.top_level:
            top_level_by_module[binding.module] = True
    return [
        (
            module,
            sorted(names_by_module.get(module, set())),
            top_level_by_module[module],
        )
        for module in analysis.modules
    ]


def _edges_from_modules(
    details: list[tuple[str, list[str], bool]],
    local_modules: dict[str, Path],
    project_root: Path,
) -> list[GraphEdge]:
    edges: list[GraphEdge] = []
    for module_name, names, top_level in details:
        import_type = classify_import(module_name, local_modules)
        edge: GraphEdge = {
            "module": module_name,
            "type": import_type,
            "top_level": top_level,
        }
        if names:
            edge["names"] = names
        if import_type == "local":
            target = edge_target_path(module_name, local_modules, project_root)
            if target:
                edge["target"] = target
        edges.append(edge)
    return edges


def _parse_for_graph(
    current: Path,
    project_root: Path,
) -> tuple[str, list[tuple[str, list[str], bool]] | None, str | None]:
    relative = str(current.relative_to(project_root))
    try:
        analysis = analyze_file_imports(
            str(current),
            project_root=project_root,
            collect_usage=False,
        )
    except ImportParseError as exc:
        message = str(exc)
        prefix = str(current)
        if message.startswith(prefix):
            message = f"{relative}{message[len(prefix):]}"
        return relative, None, message
    return relative, _analysis_details(analysis), None


def build_graph(entry_path: str, project_root: str | None = None) -> GraphData:
    entry, root = _resolve_entry_and_root(entry_path, project_root)
    files = _scan_files(entry, entry_path)
    local_modules = discover_local_modules(root)
    graph: GraphData = {}

    if entry.is_dir():
        workers = min(32, len(files))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            parsed = list(pool.map(lambda path: _parse_for_graph(path, root), files))
        for relative, details, error in parsed:
            if error is not None:
                graph[relative] = [{"module": error, "type": "parse_error"}]
            else:
                graph[relative] = _edges_from_modules(details or [], local_modules, root)
        return graph

    visited: set[Path] = set()
    queue: deque[Path] = deque([entry])
    while queue:
        current = queue.popleft()
        if current in visited or not current.exists() or current.suffix.lower() != ".py":
            continue
        visited.add(current)
        relative, details, error = _parse_for_graph(current, root)
        if error is not None:
            graph[relative] = [{"module": error, "type": "parse_error"}]
            continue

        edges = _edges_from_modules(details or [], local_modules, root)
        graph[relative] = edges
        for edge in edges:
            if edge.get("type") == "local" and edge.get("target"):
                target_path = root / edge["target"]
                if target_path not in visited:
                    queue.append(target_path)

    return graph


def parse_error_files(graph: GraphData) -> list[str]:
    return sorted(
        source
        for source, imports in graph.items()
        if any(imp.get("type") == "parse_error" for imp in imports)
    )


def detect_cycles(graph: GraphData) -> list[list[str]]:
    adjacency: dict[str, list[str]] = defaultdict(list)
    for source, imports in graph.items():
        for imp in imports:
            if imp.get("type") == "local" and imp.get("target"):
                adjacency[source].append(imp["target"])

    cycles: list[list[str]] = []
    seen_cycle_keys: set[tuple[str, ...]] = set()
    visited: set[str] = set()

    for start in graph:
        if start in visited:
            continue

        stack: list[tuple[str, object]] = [(start, iter(adjacency.get(start, [])))]
        path: list[str] = [start]
        on_path: set[str] = {start}

        while stack:
            node, neighbors = stack[-1]
            try:
                neighbor = next(neighbors)  # type: ignore[arg-type]
            except StopIteration:
                stack.pop()
                path.pop()
                on_path.remove(node)
                visited.add(node)
                continue

            if neighbor in on_path:
                start_index = path.index(neighbor)
                cycle = path[start_index:] + [neighbor]
                cycle_key = tuple(sorted(set(cycle)))
                if cycle_key not in seen_cycle_keys:
                    seen_cycle_keys.add(cycle_key)
                    cycles.append(cycle)
            elif neighbor not in visited:
                stack.append((neighbor, iter(adjacency.get(neighbor, []))))
                path.append(neighbor)
                on_path.add(neighbor)

    return cycles


def _layer_name(path: str) -> str:
    parts = path.replace("\\", "/").split("/")
    if len(parts) > 2 and parts[0] in SOURCE_DIRS:
        parts = parts[1:]
    return parts[0] if len(parts) > 1 else "."


def graph_insights(graph: GraphData, limit: int = 5) -> Insights:
    unresolved_by_file: dict[str, list[str]] = {}
    fan_out: list[tuple[str, int]] = []
    third_party_modules: dict[str, int] = defaultdict(int)
    local_in_degree: dict[str, int] = defaultdict(int)
    heavy_hits: dict[str, list[str]] = defaultdict(list)
    layer_counts: dict[str, int] = defaultdict(int)
    import_count = 0
    parse_errors = set(parse_error_files(graph))

    for source, imports in graph.items():
        layer_counts[_layer_name(source)] += 1
        if source in parse_errors:
            continue

        import_count += len(imports)
        unresolved = sorted(
            {imp["module"] for imp in imports if imp.get("type") == "unresolved"}
        )
        if unresolved:
            unresolved_by_file[source] = unresolved

        fan_out.append((source, len(imports)))

        seen_targets: set[str] = set()
        seen_third_party: set[str] = set()
        for imp in imports:
            module_name = imp["module"]
            top = module_name.split(".")[0]
            if imp.get("type") == "third_party":
                seen_third_party.add(top)
            if top in HEAVY_MODULES and imp.get("top_level", True):
                heavy_hits[source].append(module_name)
            if imp.get("type") == "local" and imp.get("target"):
                target = imp["target"]
                if target not in seen_targets:
                    seen_targets.add(target)
                    local_in_degree[target] += 1

        for top in seen_third_party:
            third_party_modules[top] += 1

    return {
        "file_count": len(graph),
        "import_count": import_count,
        "parse_errors": sorted(parse_errors),
        "top_fan_out": sorted(fan_out, key=lambda item: (-item[1], item[0]))[:limit],
        "top_local_in_degree": sorted(
            local_in_degree.items(), key=lambda item: (-item[1], item[0])
        )[:limit],
        "top_third_party": sorted(
            third_party_modules.items(), key=lambda item: (-item[1], item[0])
        )[:limit],
        "unresolved_by_file": unresolved_by_file,
        "heavy_imports_by_file": dict(heavy_hits),
        "layers": sorted(layer_counts.items(), key=lambda item: (-item[1], item[0])),
    }


def find_importers(graph: GraphData, target: str) -> list[str]:
    normalized = target.strip().replace("\\", "/").removesuffix(".py").rstrip("/")
    if normalized.startswith("./"):
        normalized = normalized[2:]
    if not normalized:
        return []

    is_bare = "/" not in normalized and "." not in normalized
    dotted = normalized.replace("/", ".")
    target_paths = {normalized, f"{normalized}.py"}

    importers: set[str] = set()
    for source, imports in graph.items():
        for imp in imports:
            if imp.get("type") == "parse_error":
                continue

            module = imp.get("module", "")
            target_path = (imp.get("target") or "").replace("\\", "/")
            names = imp.get("names", [])
            full_names = {f"{module}.{name}" for name in names}

            module_matches = (
                module == normalized
                or module == dotted
                or (is_bare and module.endswith("." + normalized))
            )
            name_matches = (
                normalized in full_names
                or dotted in full_names
                or (is_bare and normalized in names)
                or (
                    is_bare
                    and any(full_name.endswith("." + normalized) for full_name in full_names)
                )
            )
            path_matches = target_path in target_paths or any(
                target_path.endswith("/" + path) for path in target_paths
            )

            if module_matches or name_matches or path_matches:
                importers.add(source)
                break

    return sorted(importers)


def suggest_lazy_imports(
    entry_path: str,
    project_root: str | None = None,
) -> list[LazySuggestion]:
    entry, root = _resolve_entry_and_root(entry_path, project_root)
    files = _scan_files(entry, entry_path)
    suggestions: list[LazySuggestion] = []
    parse_errors: list[str] = []

    for file_path in files:
        try:
            analysis = analyze_file_imports(
                str(file_path),
                project_root=root,
                collect_usage=False,
            )
        except ImportParseError as exc:
            parse_errors.append(str(exc))
            continue

        relative = str(file_path.relative_to(root))
        for binding in analysis.bindings:
            if not binding.top_level:
                continue
            if binding.module.split(".")[0] not in HEAVY_MODULES:
                continue
            suggestions.append(
                {
                    "file": relative,
                    "line": binding.lineno,
                    "module": binding.module,
                    "alias": binding.alias,
                    "reason": (
                        "Top-level import of a heavy module. "
                        "Move it inside the function that needs it."
                    ),
                    "kind": "suggestion",
                }
            )

    if parse_errors:
        if len(parse_errors) == 1:
            skipped_reason = (
                "Skipped 1 file with a syntax error during lazy analysis."
            )
        else:
            skipped_reason = (
                f"Skipped {len(parse_errors)} files with syntax errors "
                "during lazy analysis."
            )
        suggestions.append(
            {
                "file": "<parse-errors>",
                "line": 0,
                "module": "parse_error",
                "alias": "",
                "reason": skipped_reason,
                "kind": "parse_error",
            }
        )
    return suggestions


def detect_dead_imports(
    entry_path: str,
    project_root: str | None = None,
) -> list[DeadImport]:
    entry, root = _resolve_entry_and_root(entry_path, project_root)
    files = _scan_files(entry, entry_path)
    dead: list[DeadImport] = []
    parse_errors: list[str] = []

    for file_path in files:
        try:
            analysis = analyze_file_imports(str(file_path), project_root=root)
        except ImportParseError as exc:
            parse_errors.append(str(exc))
            continue

        relative = str(file_path.relative_to(root))
        for binding in analysis.bindings:
            if binding.module == "__future__":
                continue
            if binding.alias == "*":
                continue
            if binding.alias in analysis.used_names:
                continue
            dead.append(
                {
                    "file": relative,
                    "line": binding.lineno,
                    "module": binding.module,
                    "alias": binding.alias,
                    "kind": binding.kind,
                }
            )

    if parse_errors:
        dead.append(
            {
                "file": "<parse-errors>",
                "line": 0,
                "module": "parse_error",
                "alias": "-",
                "kind": "info",
            }
        )
    return dead


def architecture_map(graph: GraphData) -> dict[str, dict[str, int]]:
    flow: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    for source, imports in graph.items():
        source_layer = _layer_name(source)
        for edge in imports:
            if edge.get("type") != "local":
                continue
            target = edge.get("target")
            if not target:
                continue
            target_layer = _layer_name(target)
            if source_layer == target_layer:
                continue
            flow[source_layer][target_layer] += 1

    return {
        source: dict(targets)
        for source, targets in sorted(flow.items())
    }
