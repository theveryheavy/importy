from __future__ import annotations

from collections import Counter
import json

from rich import print as rprint
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.tree import Tree

from importy.models import DeadImport, GraphData, Insights, LazySuggestion, TimingRow


TYPE_STYLE = {
    "local": "bold cyan",
    "stdlib": "green",
    "third_party": "magenta",
    "unresolved": "bold red",
    "parse_error": "bold yellow",
}


def _type_label(import_type: str) -> str:
    style = TYPE_STYLE.get(import_type, "white")
    return f"[{style}]{import_type}[/{style}]"


def _print_skipped_note(skipped_files: int) -> None:
    if skipped_files <= 0:
        return
    rprint(
        f"[yellow]Note:[/yellow] {skipped_files} {_plural(skipped_files, 'file')} "
        "skipped due to syntax errors; results cover parsed files only."
    )


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    if count == 1:
        return singular
    return plural if plural is not None else f"{singular}s"


def render_graph(graph: GraphData) -> None:
    total_imports = 0
    parse_errors = 0
    counts: Counter[str] = Counter()

    for imports in graph.values():
        for imp in imports:
            if imp.get("type") == "parse_error":
                parse_errors += 1
                continue
            total_imports += 1
            counts[imp["type"]] += 1

    summary = Table.grid(padding=(0, 2))
    summary.add_column(style="bold")
    summary.add_column()
    summary.add_row("Files", str(len(graph)))
    summary.add_row("Imports", str(total_imports))
    summary.add_row("Local", str(counts["local"]))
    summary.add_row("Stdlib", str(counts["stdlib"]))
    summary.add_row("Third-party", str(counts["third_party"]))
    summary.add_row("Unresolved", str(counts["unresolved"]))
    summary.add_row("Parse errors", str(parse_errors))
    rprint(Panel(summary, title="importy map", expand=False))

    for root, imports in sorted(graph.items()):
        tree = Tree(f"[bold]{escape(root)}[/bold]")
        for imp in imports:
            module = imp["module"]
            import_type = imp["type"]
            label = f"{escape(module)} ({_type_label(import_type)})"
            branch = tree.add(label)
            if import_type == "local" and imp.get("target"):
                branch.add(f"[dim]-> {escape(imp['target'])}[/dim]")
        rprint(tree)


def render_graph_json(graph: GraphData) -> None:
    print(json.dumps(graph, indent=2, sort_keys=True))


def render_cycles(cycles: list[list[str]], skipped_files: int = 0) -> None:
    if not cycles:
        if skipped_files:
            rprint(
                "[green]No circular local dependencies detected in parsed files.[/green]"
            )
        else:
            rprint("[green]No circular local dependencies detected.[/green]")
        _print_skipped_note(skipped_files)
        return

    table = Table(title="Circular dependencies", show_header=True, header_style="bold red")
    table.add_column("#", style="bold")
    table.add_column("Cycle path")
    for index, cycle in enumerate(cycles, start=1):
        cycle_path = " -> ".join(escape(node) for node in cycle)
        table.add_row(str(index), cycle_path)
    rprint(table)
    _print_skipped_note(skipped_files)


def render_doctor_report(cycles: list[list[str]], insights: Insights) -> None:
    rprint(Panel("Project dependency health", title="importy doctor", expand=False))
    file_count = insights["file_count"]
    import_count = insights["import_count"]
    rprint(
        f"[bold]{file_count}[/bold] {_plural(file_count, 'file')}, "
        f"[bold]{import_count}[/bold] {_plural(import_count, 'import')}"
    )

    parse_errors = insights.get("parse_errors", [])

    if cycles:
        rprint("[bold red]High:[/bold red] Circular dependencies detected")
        for cycle in cycles[:5]:
            cycle_path = " -> ".join(escape(node) for node in cycle)
            rprint(f"  - {cycle_path}")
    elif parse_errors:
        rprint(
            "[green]High:[/green] No local circular dependencies detected "
            "in parsed files"
        )
    else:
        rprint("[green]High:[/green] No local circular dependencies detected")

    unresolved_by_file = insights.get("unresolved_by_file", {})
    unresolved_count = sum(len(modules) for modules in unresolved_by_file.values())
    if unresolved_count:
        rprint(
            f"[bold yellow]Medium:[/bold yellow] {unresolved_count} unresolved "
            f"{_plural(unresolved_count, 'import')} across "
            f"{len(unresolved_by_file)} "
            f"{_plural(len(unresolved_by_file), 'file')}"
        )
        for file_name, modules in sorted(
            unresolved_by_file.items(),
            key=lambda item: (-len(item[1]), item[0]),
        )[:5]:
            module_list = ", ".join(escape(module) for module in modules[:4])
            rprint(f"  - {escape(file_name)}: {module_list}")
    elif parse_errors:
        parsed_count = insights["file_count"] - len(parse_errors)
        rprint(
            f"[green]Medium:[/green] No unresolved imports in {parsed_count} "
            f"parsed {_plural(parsed_count, 'file')}"
        )
    else:
        rprint("[green]Medium:[/green] No unresolved imports")

    if parse_errors:
        rprint(
            f"[bold yellow]Warning:[/bold yellow] {len(parse_errors)} "
            f"{_plural(len(parse_errors), 'file')} skipped due to syntax errors"
        )
        for file_name in parse_errors[:5]:
            rprint(f"  - {escape(file_name)}")

    for label, key, suffix in [
        ("Most depended-on local modules", "top_local_in_degree", "incoming local import"),
        ("Most used third-party imports", "top_third_party", "file"),
        ("Files with high dependency fan-out", "top_fan_out", "import"),
    ]:
        rows = insights.get(key, [])
        if rows:
            rprint(f"[bold]Info:[/bold] {label}")
            for name, value in rows:
                rprint(
                    f"  - {escape(name)} ({value} {_plural(value, suffix)})"
                )

    heavy_imports = insights.get("heavy_imports_by_file", {})
    if heavy_imports:
        rprint("[bold yellow]Performance hint:[/bold yellow] Heavy top-level imports detected")
        for file_name, modules in list(heavy_imports.items())[:5]:
            module_list = ", ".join(escape(module) for module in sorted(set(modules)))
            rprint(f"  - {escape(file_name)}: {module_list}")

    layers = insights.get("layers", [])
    if layers:
        rprint("[bold]Architecture:[/bold] Files per top-level directory")
        for layer_name, file_count in layers[:8]:
            rprint(
                f"  - {escape(layer_name)}: {file_count} "
                f"{_plural(file_count, 'file')}"
            )


def render_importers(
    target: str,
    importers: list[str],
    skipped_files: int = 0,
) -> None:
    if not importers:
        if skipped_files:
            rprint(
                f"[yellow]No importers found in parsed files for "
                f"'{escape(target)}'.[/yellow]"
            )
        else:
            rprint(f"[yellow]No importers found for '{escape(target)}'.[/yellow]")
        _print_skipped_note(skipped_files)
        return
    rprint(f"[bold]Why is {escape(target)} imported?[/bold]")
    for item in importers:
        rprint(f"  - {escape(item)}")
    _print_skipped_note(skipped_files)


def render_import_timing(rows: list[TimingRow]) -> None:
    if not rows:
        rprint("[yellow]No imports were recorded for this entry file.[/yellow]")
        return

    table = Table(title="Startup import cost", show_header=True, header_style="bold")
    table.add_column("#", style="bold")
    table.add_column("Module")
    table.add_column("Self (ms)", justify="right")
    table.add_column("Cumulative (ms)", justify="right")

    for index, row in enumerate(rows, start=1):
        table.add_row(
            str(index),
            escape(str(row["module"])),
            f"{row['self_ms']:.3f}",
            f"{row['cumulative_ms']:.3f}",
        )
    rprint(table)


def render_lazy_suggestions(suggestions: list[LazySuggestion]) -> None:
    if not suggestions:
        rprint("[green]No top-level imports of heavy modules found.[/green]")
        return

    table = Table(title="Lazy import suggestions", show_header=True, header_style="bold")
    table.add_column("File")
    table.add_column("Line", justify="right")
    table.add_column("Module")
    table.add_column("Reason")

    for row in suggestions:
        table.add_row(
            escape(str(row["file"])),
            str(row["line"]),
            escape(str(row["module"])),
            escape(str(row["reason"])),
        )
    rprint(table)


def render_dead_imports(dead: list[DeadImport]) -> None:
    if not dead:
        rprint("[green]No dead imports detected by static analysis.[/green]")
        return

    table = Table(title="Dead imports", show_header=True, header_style="bold")
    table.add_column("File", overflow="fold")
    table.add_column("Line", justify="right")
    table.add_column("Import", overflow="fold")
    table.add_column("Alias", overflow="fold")
    table.add_column("Kind")

    for row in dead:
        table.add_row(
            escape(str(row["file"])),
            str(row["line"]),
            escape(str(row["module"])),
            escape(str(row["alias"])),
            escape(str(row["kind"])),
        )
    rprint(table)
    if any(
        row.get("kind") == "info" and row.get("module") == "parse_error"
        for row in dead
    ):
        rprint(
            "[yellow]Note:[/yellow] Files with syntax errors were skipped; "
            "results cover parsed files only."
        )


def render_architecture(
    flow: dict[str, dict[str, int]],
    skipped_files: int = 0,
) -> None:
    if not flow:
        if skipped_files:
            rprint(
                "[yellow]No cross-directory local import edges detected "
                "in parsed files.[/yellow]"
            )
        else:
            rprint("[yellow]No cross-directory local import edges detected.[/yellow]")
        _print_skipped_note(skipped_files)
        return

    table = Table(
        title="Architecture flow (layer -> layer)",
        show_header=True,
        header_style="bold",
    )
    table.add_column("From")
    table.add_column("To")
    table.add_column("Edges", justify="right")

    for source, targets in flow.items():
        for target, count in sorted(
            targets.items(),
            key=lambda item: (-item[1], item[0]),
        ):
            table.add_row(escape(source), escape(target), str(count))
    rprint(table)
    _print_skipped_note(skipped_files)
