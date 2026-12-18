from pathlib import Path

import pytest

from importy.graph import (
    InvalidInputError,
    architecture_map,
    build_graph,
    detect_cycles,
    detect_dead_imports,
    find_importers,
    graph_insights,
    suggest_lazy_imports,
)
from importy.resolver import iter_python_files


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_build_graph_directory_and_classification(tmp_path: Path) -> None:
    write(tmp_path / "app.py", "import os\nimport requests\nimport pkg.util\n")
    write(tmp_path / "pkg" / "__init__.py", "")
    write(tmp_path / "pkg" / "util.py", "import json\n")

    graph = build_graph(str(tmp_path))
    assert "app.py" in graph
    assert any(
        edge["module"] == "pkg.util" and edge["type"] == "local"
        for edge in graph["app.py"]
    )
    assert any(
        edge["module"] == "os" and edge["type"] == "stdlib"
        for edge in graph["app.py"]
    )


def test_build_graph_rejects_non_py_file(tmp_path: Path) -> None:
    target = tmp_path / "note.txt"
    target.write_text("hello", encoding="utf-8")
    with pytest.raises(InvalidInputError):
        build_graph(str(target))


def test_build_graph_rejects_path_outside_project_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    outside = tmp_path / "outside" / "main.py"
    write(root / "keep.py", "")
    write(outside, "import os\n")

    with pytest.raises(InvalidInputError):
        build_graph(str(outside), project_root=str(root))


def test_build_graph_single_file_reaches_local_imports(tmp_path: Path) -> None:
    write(tmp_path / "main.py", "import service\n")
    write(tmp_path / "service.py", "import helper\n")
    write(tmp_path / "helper.py", "")

    graph = build_graph(str(tmp_path / "main.py"))
    assert {"main.py", "service.py", "helper.py"} <= set(graph)


def test_build_graph_src_layout(tmp_path: Path) -> None:
    write(tmp_path / "src" / "pkg" / "__init__.py", "")
    write(tmp_path / "src" / "pkg" / "main.py", "import pkg.util\n")
    write(tmp_path / "src" / "pkg" / "util.py", "")

    graph = build_graph(str(tmp_path))
    key = next(name for name in graph if name.replace("\\", "/") == "src/pkg/main.py")
    edge = next(item for item in graph[key] if item["module"] == "pkg.util")
    assert edge["type"] == "local"
    assert edge["target"].replace("\\", "/") == "src/pkg/util.py"


def test_build_graph_relative_imports(tmp_path: Path) -> None:
    write(tmp_path / "pkg" / "__init__.py", "")
    write(tmp_path / "pkg" / "a.py", "from . import b\n")
    write(tmp_path / "pkg" / "b.py", "")

    graph = build_graph(str(tmp_path))
    key = next(name for name in graph if name.replace("\\", "/") == "pkg/a.py")
    edge = next(item for item in graph[key] if item["module"] == "pkg.b")
    assert edge["type"] == "local"
    assert edge["target"].replace("\\", "/") == "pkg/b.py"


def test_detect_cycles(tmp_path: Path) -> None:
    write(tmp_path / "a.py", "import b\n")
    write(tmp_path / "b.py", "import a\n")
    graph = build_graph(str(tmp_path))
    cycles = detect_cycles(graph)
    assert cycles


def test_detect_cycles_large_graph() -> None:
    size = 2000
    graph = {
        f"f{index}.py": [
            {
                "module": f"f{(index + 1) % size}.py",
                "type": "local",
                "target": f"f{(index + 1) % size}.py",
            }
        ]
        for index in range(size)
    }
    assert detect_cycles(graph)


def test_find_importers(tmp_path: Path) -> None:
    write(tmp_path / "main.py", "import service\n")
    write(tmp_path / "service.py", "")
    graph = build_graph(str(tmp_path))
    importers = find_importers(graph, "service")
    assert "main.py" in importers


def test_find_importers_matches_imported_name(tmp_path: Path) -> None:
    write(tmp_path / "pkg" / "__init__.py", "")
    write(tmp_path / "pkg" / "service.py", "")
    write(tmp_path / "main.py", "from pkg import service\n")
    graph = build_graph(str(tmp_path))

    assert "main.py" in find_importers(graph, "service")
    assert "main.py" in find_importers(graph, "pkg.service")


def test_find_importers_does_not_match_partial_names(tmp_path: Path) -> None:
    write(tmp_path / "myauth.py", "")
    write(tmp_path / "main.py", "import myauth\n")
    graph = build_graph(str(tmp_path))
    assert find_importers(graph, "auth") == []


def test_find_importers_qualified_name_does_not_match_other_package(
    tmp_path: Path,
) -> None:
    write(tmp_path / "pkg" / "__init__.py", "")
    write(tmp_path / "pkg" / "service.py", "")
    write(tmp_path / "other" / "__init__.py", "")
    write(tmp_path / "other" / "service.py", "")
    write(tmp_path / "from_pkg.py", "from pkg import service\n")
    write(tmp_path / "import_other.py", "import other.service\n")

    graph = build_graph(str(tmp_path))
    importers = find_importers(graph, "pkg.service")
    assert "from_pkg.py" in importers
    assert "import_other.py" not in importers

    by_path = find_importers(graph, "pkg/service")
    assert "from_pkg.py" in by_path
    assert "import_other.py" not in by_path


def test_graph_insights_contains_expected_sections(tmp_path: Path) -> None:
    write(tmp_path / "main.py", "import pandas\nimport internal\n")
    write(tmp_path / "internal.py", "")
    graph = build_graph(str(tmp_path))
    insights = graph_insights(graph)
    assert "top_fan_out" in insights
    assert "heavy_imports_by_file" in insights


def test_graph_insights_reports_parse_errors(tmp_path: Path) -> None:
    write(tmp_path / "bad.py", "def broken(:\n")
    graph = build_graph(str(tmp_path))
    insights = graph_insights(graph)
    assert insights["parse_errors"]
    assert insights["import_count"] == 0


def test_graph_insights_heavy_imports_require_top_level(tmp_path: Path) -> None:
    write(tmp_path / "eager.py", "import pandas\n")
    write(tmp_path / "lazy.py", "def load():\n    import pandas\n")
    graph = build_graph(str(tmp_path))
    insights = graph_insights(graph)
    assert "eager.py" in insights["heavy_imports_by_file"]
    assert "lazy.py" not in insights["heavy_imports_by_file"]


def test_lazy_and_dead_and_architecture(tmp_path: Path) -> None:
    write(tmp_path / "app.py", "from pkg import service\nimport pandas\n")
    write(tmp_path / "pkg" / "__init__.py", "")
    write(tmp_path / "pkg" / "service.py", "import os\n")

    graph = build_graph(str(tmp_path))
    lazy = suggest_lazy_imports(str(tmp_path))
    dead = detect_dead_imports(str(tmp_path))
    flow = architecture_map(graph)

    assert lazy
    assert dead
    assert flow


def test_lazy_single_file_scan(tmp_path: Path) -> None:
    write(tmp_path / "main.py", "import pandas\n")
    write(tmp_path / "other.py", "import pandas\n")

    suggestions = suggest_lazy_imports(str(tmp_path / "main.py"))
    assert suggestions
    assert all(item["file"] != "other.py" for item in suggestions)


def test_dead_all_reexport_is_not_dead(tmp_path: Path) -> None:
    write(tmp_path / "pkg.py", "thing = 1\n")
    write(tmp_path / "main.py", 'from pkg import thing\n__all__ = ["thing"]\n')

    dead = detect_dead_imports(str(tmp_path))
    assert dead == []


def test_dead_all_annotated_and_append_forms(tmp_path: Path) -> None:
    write(tmp_path / "pkg.py", "first = 1\nsecond = 2\n")
    write(
        tmp_path / "main.py",
        'from pkg import first, second\n'
        '__all__: list[str] = ["first"]\n'
        '__all__.append("second")\n',
    )

    dead = detect_dead_imports(str(tmp_path / "main.py"))
    assert dead == []


def test_architecture_map_ignores_same_layer(tmp_path: Path) -> None:
    write(tmp_path / "app" / "__init__.py", "")
    write(tmp_path / "app" / "main.py", "from app import service\n")
    write(tmp_path / "app" / "service.py", "")

    graph = build_graph(str(tmp_path))
    assert architecture_map(graph) == {}


def test_iter_python_files_skips_ignored_dirs(tmp_path: Path) -> None:
    write(tmp_path / "build" / "skip.py", "")
    write(tmp_path / "env" / "skip.py", "")
    write(tmp_path / ".hidden" / "skip.py", "")
    write(tmp_path / "pkg" / "keep.py", "")

    files = iter_python_files(tmp_path)
    assert [path.name for path in files] == ["keep.py"]
