from enum import Enum

import typer

from importy import __version__
from importy.graph import (
    GraphBuildError,
    InvalidProjectRootError,
    architecture_map,
    build_graph,
    detect_cycles,
    detect_dead_imports,
    find_importers,
    graph_insights,
    parse_error_files,
    suggest_lazy_imports,
)
from importy.models import GraphData
from importy.render import (
    render_architecture,
    render_cycles,
    render_dead_imports,
    render_doctor_report,
    render_graph,
    render_graph_json,
    render_import_timing,
    render_importers,
    render_lazy_suggestions,
)
from importy.timing import TimingError, profile_import_time


class OutputFormat(str, Enum):
    tree = "tree"
    json = "json"


app = typer.Typer(
    add_completion=False,
    invoke_without_command=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)


@app.callback()
def main(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        is_eager=True,
        help="Show the installed version and exit.",
    ),
) -> None:
    """Analyze Python imports: dependency graph, cycles, startup cost, and unused imports."""
    if version:
        typer.echo(f"importy {__version__}")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit()


def _bad_parameter(exc: GraphBuildError) -> typer.BadParameter:
    hint = "'--project-root'" if isinstance(exc, InvalidProjectRootError) else "'PATH'"
    return typer.BadParameter(str(exc), param_hint=hint)


def _build_or_fail(path: str, project_root: str | None) -> GraphData:
    try:
        return build_graph(path, project_root=project_root)
    except GraphBuildError as exc:
        raise _bad_parameter(exc) from exc


@app.command("map")
def map_command(
    path: str = typer.Argument(".", help="Python file or directory to scan."),
    output_format: OutputFormat = typer.Option(
        OutputFormat.tree,
        "--format",
        "-f",
        help="Output format.",
    ),
    project_root: str | None = typer.Option(
        None,
        "--project-root",
        help=(
            "Directory used to resolve local imports "
            "(defaults to the scan root or the file's package root)."
        ),
    ),
) -> None:
    """Show each file's imports as a tree or JSON."""
    graph = _build_or_fail(path, project_root)
    if output_format == OutputFormat.json:
        render_graph_json(graph)
    else:
        render_graph(graph)


@app.command("loops")
def loops_command(
    path: str = typer.Argument(
        ".",
        help="Python file or directory to scan for local import cycles.",
    ),
    project_root: str | None = typer.Option(
        None,
        "--project-root",
        help=(
            "Directory used to resolve local imports "
            "(defaults to the scan root or the file's package root)."
        ),
    ),
) -> None:
    """List circular local import paths."""
    graph = _build_or_fail(path, project_root)
    render_cycles(
        detect_cycles(graph),
        skipped_files=len(parse_error_files(graph)),
    )


@app.command()
def doctor(
    path: str = typer.Argument(".", help="Python file or directory to analyze."),
    project_root: str | None = typer.Option(
        None,
        "--project-root",
        help=(
            "Directory used to resolve local imports "
            "(defaults to the scan root or the file's package root)."
        ),
    ),
) -> None:
    """Summarize cycles, unresolved imports, heavy imports, and directory counts."""
    graph = _build_or_fail(path, project_root)
    render_doctor_report(detect_cycles(graph), graph_insights(graph))


@app.command("trace")
def trace_command(
    target: str = typer.Argument(..., help="Module, imported name, or file stem to trace."),
    path: str = typer.Argument(".", help="Python file or directory to scan."),
    project_root: str | None = typer.Option(
        None,
        "--project-root",
        help=(
            "Directory used to resolve local imports "
            "(defaults to the scan root or the file's package root)."
        ),
    ),
) -> None:
    """List files that import a module, imported name, or file stem."""
    graph = _build_or_fail(path, project_root)
    render_importers(
        target,
        find_importers(graph, target),
        skipped_files=len(parse_error_files(graph)),
    )


@app.command("cost")
def cost_command(
    entry_file: str = typer.Argument(
        ...,
        help="Python entry file to profile. The file runs in a subprocess.",
    ),
    top: int = typer.Option(
        20,
        "--top",
        "-n",
        min=1,
        help="Show the N slowest imports.",
    ),
    timeout: int = typer.Option(
        120,
        "--timeout",
        min=1,
        help="Seconds before profiling stops.",
    ),
) -> None:
    """Profile import time for a Python entry file using -X importtime."""
    try:
        rows = profile_import_time(entry_file, limit=top, timeout=timeout)
        render_import_timing(rows)
    except TimingError as exc:
        raise typer.BadParameter(str(exc), param_hint="entry_file") from exc


@app.command("lazy")
def lazy_command(
    path: str = typer.Argument(".", help="Python file or directory to scan."),
    project_root: str | None = typer.Option(
        None,
        "--project-root",
        help=(
            "Directory used to resolve local imports "
            "(defaults to the scan root or the file's package root)."
        ),
    ),
) -> None:
    """Flag top-level imports of known heavy modules."""
    try:
        render_lazy_suggestions(suggest_lazy_imports(path, project_root=project_root))
    except GraphBuildError as exc:
        raise _bad_parameter(exc) from exc


@app.command("dead")
def dead_command(
    path: str = typer.Argument(".", help="Python file or directory to scan."),
    project_root: str | None = typer.Option(
        None,
        "--project-root",
        help=(
            "Directory used to resolve local imports "
            "(defaults to the scan root or the file's package root)."
        ),
    ),
) -> None:
    """List imported names that are never referenced in the same file."""
    try:
        render_dead_imports(detect_dead_imports(path, project_root=project_root))
    except GraphBuildError as exc:
        raise _bad_parameter(exc) from exc


@app.command("arch")
def architecture_command(
    path: str = typer.Argument(".", help="Python file or directory to scan."),
    project_root: str | None = typer.Option(
        None,
        "--project-root",
        help=(
            "Directory used to resolve local imports "
            "(defaults to the scan root or the file's package root)."
        ),
    ),
) -> None:
    """Show local import counts between top-level directories."""
    graph = _build_or_fail(path, project_root)
    render_architecture(
        architecture_map(graph),
        skipped_files=len(parse_error_files(graph)),
    )


# Backward-compatible aliases.
@app.command("graph", hidden=True)
def graph_alias(
    path: str = typer.Argument(".", help="Python file or directory to scan."),
    output_format: OutputFormat = typer.Option(OutputFormat.tree, "--format", "-f"),
    project_root: str | None = typer.Option(None, "--project-root"),
) -> None:
    map_command(path=path, output_format=output_format, project_root=project_root)


@app.command("cycles", hidden=True)
@app.command("cycle", hidden=True)
def cycles_alias(
    path: str = typer.Argument(".", help="Python file or directory to scan."),
    project_root: str | None = typer.Option(None, "--project-root"),
) -> None:
    loops_command(path=path, project_root=project_root)


@app.command("why", hidden=True)
def why_alias(
    target: str = typer.Argument(..., help="Module, imported name, or file stem to trace."),
    path: str = typer.Argument(".", help="Python file or directory to scan."),
    project_root: str | None = typer.Option(None, "--project-root"),
) -> None:
    trace_command(target=target, path=path, project_root=project_root)


@app.command("time", hidden=True)
def time_alias(
    entry_file: str = typer.Argument(..., help="Python entry file to profile."),
    top: int = typer.Option(20, "--top", "-n", min=1),
    timeout: int = typer.Option(120, "--timeout", min=1),
) -> None:
    cost_command(entry_file=entry_file, top=top, timeout=timeout)


if __name__ == "__main__":
    app()
