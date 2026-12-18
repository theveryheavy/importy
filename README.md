<div align="center">

  <h1>importy</h1>

  <p>Static import analysis for Python projects.</p>

  <div>
    <a href="https://pypi.org/project/importy/"><img src="https://img.shields.io/pypi/v/importy.svg" alt="PyPI version"></a>
    <a href="https://pypi.org/project/importy/"><img src="https://img.shields.io/pypi/pyversions/importy.svg" alt="Python versions"></a>
    <a href="https://github.com/theveryheavy/importy/blob/main/LICENSE"><img src="https://img.shields.io/pypi/l/importy.svg" alt="MIT license"></a>
    <a href="https://pepy.tech/project/importy"><img src="https://img.shields.io/pepy/dt/importy.svg" alt="PyPI downloads"></a>
  </div>

  <a href="https://pypi.org/project/importy/">PyPI</a>
  ·
  <a href="https://github.com/theveryheavy/importy/issues">Report a problem</a>
  ·
  <a href="https://github.com/theveryheavy/importy/blob/main/CHANGELOG.md">Changelog</a>

</div>

## What it reports

`importy` parses Python files with `ast` and reports their import structure without running the source. It shows local dependency edges, circular imports, unused imports, heavy top-level imports, directory flow, and startup import time.

Use it to answer:

- What does each file import, and where does each local import resolve?
- Which local modules form an import cycle?
- Which imported names are never used?
- Which imports run at startup, and how long do they take?

Most commands parse source only. `cost` runs an entry file with `python -X importtime` to measure startup imports.

Command names, output, and JSON fields may change between releases.

Requires Python 3.10 or newer.

## Install

```bash
pip install importy
```

## Quick start

```bash
importy map .
importy loops .
importy doctor .
importy trace helpers .
importy cost app.py --top 20
```

`PATH` defaults to `.` for commands that accept it. Run `importy <command> --help` for options.

## Commands

| Command | Output |
| --- | --- |
| `importy map [PATH]` | Imports for each file, classified as `local`, `stdlib`, `third_party`, `unresolved`, or `parse_error`, with local target paths. Use `--format tree` (default) or `--format json`. |
| `importy loops [PATH]` | Circular import paths between local files. |
| `importy doctor [PATH]` | Summary of cycles, unresolved imports, local in-degree, third-party top-level modules, fan-out, heavy top-level imports, and file counts per top-level directory. |
| `importy trace TARGET [PATH]` | Files that import `TARGET`, where `TARGET` is a module name, imported name, or file stem/path. |
| `importy cost ENTRY_FILE` | Imports sorted by cumulative time from `python -X importtime`. Supports `--top N` and `--timeout SECONDS`. |
| `importy lazy [PATH]` | Direct module-level imports whose top-level module is in the heavy-module list. |
| `importy dead [PATH]` | Imported aliases that are not referenced in the same file. |
| `importy arch [PATH]` | Local import counts between top-level directories. It omits same-directory edges. |

Hidden aliases for older scripts: `graph` (`map`), `cycle` and `cycles` (`loops`), `why` (`trace`), and `time` (`cost`).

## Demo

For a project with this layout:

```text
demo/
  app/
    __init__.py
    helper.py
    main.py
    service.py
```

where `app/main.py` contains:

```python
import json
from app import service

def run():
    import os
    return json.dumps(os.name)
```

and `app/service.py` contains `from . import helper`, `importy map demo` prints:

```text
┌── importy map ──┐
│ Files         4 │
│ Imports       4 │
│ Local         2 │
│ Stdlib        2 │
│ Third-party   0 │
│ Unresolved    0 │
│ Parse errors  0 │
└─────────────────┘
app\__init__.py
app\helper.py
app\main.py
├── app (local)
│   └── -> app\__init__.py
├── json (stdlib)
└── os (stdlib)
app\service.py
└── app.helper (local)
    └── -> app\helper.py
```

The output above came from a local Windows run on Python 3.14. Path separators follow the platform, and import classification depends on the packages installed in the interpreter running `importy`.

`importy map demo --format json` writes JSON instead of the tree. Each edge object contains `module`, `type`, and `top_level`, plus `target` for local imports and `names` for `from` imports.

## Project root for nested scans

Pass `--project-root ROOT` when the scan path is inside a larger repository and local imports resolve from that root. The scan path must be inside `ROOT`, and `ROOT` must be an existing directory.

```bash
importy map backend/app --project-root backend
importy doctor backend/app --project-root backend
```

Without `--project-root`, a single-file scan uses the file's import root (walking up through packages that contain `__init__.py`), and a directory scan uses that directory as the root.

## How it works

- `map`, `loops`, `doctor`, `trace`, and `arch` parse Python source without executing it. Directory scans parse files in a thread pool of up to 32 workers. A single-file scan for these commands also follows reachable local imports.
- `importy` resolves relative imports against the importing file's package path. It discovers local modules from `.py` files under the project root and treats `src/` and `lib/` directories as source roots unless they contain `__init__.py`.
- `lazy` and `dead` inspect only the path passed: one file for a file path, or every discovered `.py` file under a directory. The ignore list skips `.venv`, `venv`, `env`, `build`, `dist`, `node_modules`, cache directories, and hidden directories.
- `importy` reports files with syntax errors or unreadable source as `parse_error` instead of stopping the scan. Commands that summarize parsed files print a note when they skipped files.

## Limits

- Import classification uses `sys.stdlib_module_names` and `importlib.util.find_spec` for the interpreter running `importy`. It reports a package not installed for that interpreter as `unresolved`.
- `dead` counts `ast.Name` loads and names listed in literal `__all__` forms (`=` with a list, tuple, set, concatenation, or literal names; annotated assignment; `+=`; `.append()`; `.extend()`). It does not count names used only inside string literals such as quoted type annotations, dynamic lookups, or non-literal `__all__` values. `dead` skips star imports and `__future__` imports.
- `lazy` uses a fixed list of heavy top-level modules in `src/importy/resolver.py` and only flags imports that are direct children of the module body. It does not flag imports inside functions, `if` blocks, or `try` blocks. The suggestion text is a hint; an import used during module initialization may not be movable safely.
- `trace` matches qualified targets against exact module names, full imported names, and relative paths. Bare targets also match the last dotted segment and imported names, so a common bare name can match several modules or packages.
- `cost` runs the entry file with `sys.executable -X importtime`, so the file executes and may have side effects. That interpreter must have its dependencies installed. Values come from that run and vary between runs and machines. On timeout or a non-zero exit, the command reports the failure and the last stderr lines.
- `doctor` counts top-level imports that are direct children of the module body for its heavy-import hint. Imports under `try`, `if`, or inside functions are not counted there.

## Development

From the directory containing `pyproject.toml`:

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

## Contributing

Use [GitHub Issues](https://github.com/theveryheavy/importy/issues) for bug reports and incorrect analysis results. Include:

- Python version and operating system
- `importy` version (`importy --version`)
- minimal project or code sample
- command used
- expected result and actual result

For vulnerabilities, use [GitHub Security Advisories](https://github.com/theveryheavy/importy/security).

## Changelog

See [CHANGELOG.md](https://github.com/theveryheavy/importy/blob/main/CHANGELOG.md) for release history.

## License

MIT. See [LICENSE](https://github.com/theveryheavy/importy/blob/main/LICENSE).
