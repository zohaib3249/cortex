"""Run a subset of cortex CLI commands from the dashboard (safe whitelist)."""

from __future__ import annotations

import shlex
from pathlib import Path

_ALLOWED_TOP = frozenset(
    {
        "reindex",
        "find-symbol",
        "find-usages",
        "trace-calls",
        "get-metadata",
        "issues",
        "check-ignore",
        "project-context",
        "find-dependencies",
        "skills",
    }
)

_SKILLS_SUB = frozenset({"list", "reload"})


def parse_cli_line(line: str) -> list[str]:
    line = (line or "").strip()
    if not line:
        raise ValueError("Empty command")
    if line.startswith("cortex "):
        line = line[7:].strip()
    return shlex.split(line)


def assert_allowed(argv: list[str]) -> None:
    if not argv:
        raise ValueError("Empty command")
    top = argv[0]
    if top not in _ALLOWED_TOP:
        raise ValueError(
            f"Command '{top}' is not allowed from the web UI. "
            f"Allowed: {', '.join(sorted(_ALLOWED_TOP))}"
        )
    if top == "skills":
        if len(argv) < 2 or argv[1] not in _SKILLS_SUB:
            raise ValueError("skills commands: skills list | skills reload [name]")


def run_cli(argv: list[str], config_path: Path | None = None) -> dict:
    assert_allowed(argv)
    from click.testing import CliRunner

    from cortex.cli import main

    runner = CliRunner()
    args = list(argv)
    if config_path is not None:
        args.extend(["--config", str(config_path)])

    result = runner.invoke(main, args, catch_exceptions=False)
    return {
        "argv": argv,
        "exit_code": result.exit_code,
        "ok": result.exit_code == 0,
        "output": result.output,
        "stderr": getattr(result, "stderr", "") or "",
    }
