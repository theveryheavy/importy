import json
from pathlib import Path

from typer.testing import CliRunner

from importy.cli import app


runner = CliRunner()


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_help_has_minimal_options() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "--install-completion" not in result.output
    assert "--version" in result.output
    for command in ["map", "loops", "doctor", "trace", "cost", "lazy", "dead", "arch"]:
        assert command in result.output


def test_no_args_shows_help() -> None:
    result = runner.invoke(app, [])
    assert result.exit_code == 0
    assert "Usage" in result.output


def test_version_option() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert "importy 0.1.2" in result.output


def test_help_lists_command_descriptions() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "Show each file's imports as a tree or JSON." in result.output
    assert "List circular local import paths." in result.output
    assert "List imported names that are never referenced in the same file." in result.output


def test_map_json_output(tmp_path: Path) -> None:
    write(tmp_path / "main.py", "import os\n")
    result = runner.invoke(app, ["map", str(tmp_path), "--format", "json"])
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert "main.py" in payload
    assert payload["main.py"][0]["module"] == "os"
    assert payload["main.py"][0]["top_level"] is True


def test_map_invalid_project_root(tmp_path: Path) -> None:
    write(tmp_path / "main.py", "import os\n")
    missing_root = tmp_path / "missing"
    result = runner.invoke(
        app,
        ["map", str(tmp_path), "--project-root", str(missing_root)],
    )
    assert result.exit_code != 0
    assert "Invalid project root directory" in result.output


def test_parse_errors_noted_in_loops_arch_trace(tmp_path: Path) -> None:
    write(tmp_path / "bad.py", "def broken(:\n")
    write(tmp_path / "ok.py", "import os\n")
    for args in (
        ["loops", str(tmp_path)],
        ["arch", str(tmp_path)],
        ["trace", "os", str(tmp_path)],
    ):
        result = runner.invoke(app, args)
        assert result.exit_code == 0, result.output
        assert "skipped" in result.output.lower()


def test_map_rejects_invalid_format(tmp_path: Path) -> None:
    write(tmp_path / "main.py", "import os\n")
    result = runner.invoke(app, ["map", str(tmp_path), "--format", "yaml"])
    assert result.exit_code != 0
    assert "Invalid value" in result.output


def test_map_missing_path_error() -> None:
    result = runner.invoke(app, ["map", "missing/path.py"])
    assert result.exit_code != 0
    assert "Path not found" in result.output


def test_loops_alias_works(tmp_path: Path) -> None:
    write(tmp_path / "a.py", "import b\n")
    write(tmp_path / "b.py", "import a\n")
    result = runner.invoke(app, ["cycle", str(tmp_path)])
    assert result.exit_code == 0
    assert "Circular dependencies" in result.output


def test_dead_and_lazy_commands(tmp_path: Path) -> None:
    write(tmp_path / "main.py", "import pandas\nimport os\nx = 1\n")
    dead_result = runner.invoke(app, ["dead", str(tmp_path)])
    lazy_result = runner.invoke(app, ["lazy", str(tmp_path)])
    assert dead_result.exit_code == 0
    assert lazy_result.exit_code == 0


def test_dead_and_lazy_single_file_scan(tmp_path: Path) -> None:
    write(tmp_path / "main.py", "import pandas\nx = 1\n")
    write(tmp_path / "other.py", "import pandas\nimport os\n")

    lazy = runner.invoke(app, ["lazy", str(tmp_path / "main.py")])
    dead = runner.invoke(app, ["dead", str(tmp_path / "main.py")])

    assert lazy.exit_code == 0
    assert dead.exit_code == 0
    assert "main.py" in lazy.output
    assert "other.py" not in lazy.output
    assert "main.py" in dead.output
    assert "other.py" not in dead.output


def test_dead_all_reexport_is_not_dead(tmp_path: Path) -> None:
    write(tmp_path / "pkg.py", "thing = 1\n")
    write(tmp_path / "main.py", 'from pkg import thing\n__all__ = ["thing"]\n')
    result = runner.invoke(app, ["dead", str(tmp_path / "main.py")])
    assert result.exit_code == 0
    assert "No dead imports" in result.output


def test_parse_errors_are_reported(tmp_path: Path) -> None:
    write(tmp_path / "bad.py", "def broken(:\n")
    for command in ["map", "doctor", "lazy", "dead"]:
        result = runner.invoke(app, [command, str(tmp_path)])
        assert result.exit_code == 0, result.output
        assert "parse_error" in result.output or "syntax" in result.output.lower()


def test_cost_command(tmp_path: Path) -> None:
    write(tmp_path / "entry.py", "import json\nprint('ok')\n")
    result = runner.invoke(app, ["cost", str(tmp_path / "entry.py"), "--top", "5"])
    assert result.exit_code == 0, result.output
    assert "Startup import cost" in result.output
    assert "json" in result.output


def test_cost_missing_file() -> None:
    result = runner.invoke(app, ["cost", "missing.py"])
    assert result.exit_code != 0
    assert "Path not found" in result.output


def test_cost_reports_entry_failure(tmp_path: Path) -> None:
    write(tmp_path / "fail.py", "raise RuntimeError('boom')\n")
    result = runner.invoke(app, ["cost", str(tmp_path / "fail.py")])
    assert result.exit_code != 0
    assert "exited with status" in result.output
    assert "boom" in result.output


def test_cost_timeout(tmp_path: Path) -> None:
    write(tmp_path / "slow.py", "import time\ntime.sleep(5)\n")
    result = runner.invoke(
        app,
        ["cost", str(tmp_path / "slow.py"), "--timeout", "1"],
    )
    assert result.exit_code != 0
    assert "timed out after 1 second" in result.output


def test_cost_rejects_non_py_file(tmp_path: Path) -> None:
    write(tmp_path / "note.txt", "hello\n")
    result = runner.invoke(app, ["cost", str(tmp_path / "note.txt")])
    assert result.exit_code != 0
    assert "expects a .py" in result.output


def test_trace_command_matches_imported_name(tmp_path: Path) -> None:
    write(tmp_path / "pkg" / "__init__.py", "")
    write(tmp_path / "pkg" / "service.py", "")
    write(tmp_path / "main.py", "from pkg import service\n")

    result = runner.invoke(app, ["trace", "service", str(tmp_path)])
    assert result.exit_code == 0
    assert "main.py" in result.output

    dotted = runner.invoke(app, ["trace", "pkg.service", str(tmp_path)])
    assert dotted.exit_code == 0
    assert "main.py" in dotted.output


def test_arch_command(tmp_path: Path) -> None:
    write(tmp_path / "app" / "__init__.py", "")
    write(tmp_path / "app" / "main.py", "from lib import service\n")
    write(tmp_path / "lib" / "__init__.py", "")
    write(tmp_path / "lib" / "service.py", "")

    result = runner.invoke(app, ["arch", str(tmp_path)])
    assert result.exit_code == 0
    assert "app" in result.output
    assert "lib" in result.output


def test_project_root_resolution(tmp_path: Path) -> None:
    backend = tmp_path / "backend"
    write(backend / "app" / "__init__.py", "")
    write(backend / "app" / "main.py", "import app.util\n")
    write(backend / "app" / "util.py", "")

    result = runner.invoke(
        app,
        [
            "map",
            str(backend / "app"),
            "--project-root",
            str(backend),
            "--format",
            "json",
        ],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    key = next(name for name in payload if name.replace("\\", "/") == "app/main.py")
    edge = next(item for item in payload[key] if item["module"] == "app.util")
    assert edge["type"] == "local"
    assert edge["target"].replace("\\", "/") == "app/util.py"
