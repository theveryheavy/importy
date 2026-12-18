# Changelog

## 0.1.2

- Added static import analysis commands: `map`, `loops`, `doctor`, `trace`, `cost`, `lazy`, `dead`, and `arch`, with hidden aliases for older scripts (`graph`, `cycle`, `cycles`, `why`, `time`).
- Added dependency graph output as a tree or JSON, including `module`, `type`, `top_level`, `target`, and `names` fields.
- Added circular import detection with an iterative depth-first search.
- Added `doctor` summary with cycles, unresolved imports, local in-degree, third-party top-level modules, fan-out, heavy top-level imports, and file counts per top-level directory.
- Added import timing with `python -X importtime`, timeout handling, UTF-8 decoding with replacement, filtered stderr tails, and exit-status reporting.
- Added lazy import hints, dead import detection, import tracing, and architecture flow output.
- Fixed the `importy` console script entry point and added `python -m importy`; `--version`/`-V` prints the installed version, and running with no command prints help and exits 0.
- Fixed relative import resolution against the importing file's package path, including `src/` and `lib/` source roots.
- Fixed single-file `lazy` and `dead` scans to inspect only the given file.
- Changed `map --format json` to write plain JSON without Rich markup parsing or line wrapping.
- Added parse-error reporting across commands so files with syntax errors or unreadable source no longer stop a scan.
- Reported an invalid `--project-root` as a parameter error.
- Updated CLI help, output labels, README, issue templates, and release copy.
- Added `MANIFEST.in` so source distributions include `README.md`, `LICENSE`, and `CHANGELOG.md`.
- Added regression tests for CLI behavior, graph building, JSON output, parser behavior, relative imports, cycle detection, trace lookups, timing failures, and `--project-root` handling.
