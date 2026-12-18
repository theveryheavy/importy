from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TypedDict


ImportKind = Literal["import", "from"]
ImportType = Literal["local", "stdlib", "third_party", "unresolved", "parse_error"]


@dataclass(frozen=True)
class ImportBinding:
    module: str
    imported_name: str | None
    alias: str
    lineno: int
    top_level: bool
    kind: ImportKind


@dataclass(frozen=True)
class FileImportAnalysis:
    modules: list[str]
    bindings: list[ImportBinding]
    used_names: set[str]


class GraphEdge(TypedDict, total=False):
    module: str
    type: ImportType
    target: str
    names: list[str]
    top_level: bool


GraphData = dict[str, list[GraphEdge]]


class TimingRow(TypedDict):
    module: str
    self_ms: float
    cumulative_ms: float


class LazySuggestion(TypedDict):
    file: str
    line: int
    module: str
    alias: str
    reason: str
    kind: Literal["suggestion", "parse_error"]


class DeadImport(TypedDict):
    file: str
    line: int
    module: str
    alias: str
    kind: Literal["import", "from", "info"]


class Insights(TypedDict):
    file_count: int
    import_count: int
    parse_errors: list[str]
    top_fan_out: list[tuple[str, int]]
    top_local_in_degree: list[tuple[str, int]]
    top_third_party: list[tuple[str, int]]
    unresolved_by_file: dict[str, list[str]]
    heavy_imports_by_file: dict[str, list[str]]
    layers: list[tuple[str, int]]
