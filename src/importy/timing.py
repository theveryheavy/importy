from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from importy.models import TimingRow


class TimingError(Exception):
    """Raised when import profiling cannot start or finish."""


def profile_import_time(
    entry_file: str,
    limit: int = 20,
    timeout: int = 120,
) -> list[TimingRow]:
    path = Path(entry_file).resolve()
    if not path.exists():
        raise TimingError(f"Path not found: {entry_file}")
    if not path.is_file() or path.suffix.lower() != ".py":
        raise TimingError("The cost command expects a .py entry file.")

    command = [sys.executable, "-X", "importtime", str(path)]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=max(1, timeout),
        )
    except subprocess.TimeoutExpired as exc:
        seconds = max(1, timeout)
        unit = "second" if seconds == 1 else "seconds"
        raise TimingError(
            f"Import profiling timed out after {seconds} {unit}."
        ) from exc
    except OSError as exc:
        raise TimingError(f"Could not start the import profiler: {exc}") from exc

    if result.returncode != 0:
        error_lines = [
            line
            for line in result.stderr.splitlines()
            if not line.strip().startswith("import time:")
        ]
        stderr_tail = "\n".join(error_lines[-6:]).strip()
        detail = f"\n{stderr_tail}" if stderr_tail else ""
        raise TimingError(
            f"The entry file exited with status {result.returncode} "
            f"before import timing finished.{detail}"
        )

    rows: list[TimingRow] = []
    for line in result.stderr.splitlines():
        stripped = line.strip()
        if not stripped.startswith("import time:"):
            continue

        payload = stripped[len("import time:") :].strip()
        parts = [part.strip() for part in payload.split("|", 2)]
        if len(parts) != 3:
            continue

        try:
            self_us = int(parts[0])
            cumulative_us = int(parts[1])
        except ValueError:
            continue

        module = parts[2]
        if not module:
            continue

        rows.append(
            {
                "module": module,
                "self_ms": round(self_us / 1000, 3),
                "cumulative_ms": round(cumulative_us / 1000, 3),
            }
        )

    rows.sort(key=lambda row: row["cumulative_ms"], reverse=True)
    return rows[: max(1, limit)]
