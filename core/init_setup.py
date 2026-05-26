"""Interactive `cortex init` — collect settings and write .cortex/cortex.toml."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import click

from core.config_paths import CONFIG_IN_CORTEX


@dataclass
class InitSettings:
    project_name: str
    repo_path: str
    port: int
    log_level: str
    skills: list[str]


def discover_skill_names() -> list[str]:
    skills_dir = Path(__file__).resolve().parent.parent / "skills"
    if not skills_dir.is_dir():
        return []
    return sorted(
        p.name
        for p in skills_dir.iterdir()
        if p.is_dir() and not p.name.startswith(("_", "."))
    )


def render_cortex_toml(settings: InitSettings) -> str:
    if settings.skills:
        skills_line = "active = [" + ", ".join(f'"{s}"' for s in settings.skills) + "]"
    else:
        skills_line = "active = []"

    return f"""[project]
name = "{settings.project_name}"
repo_path = "{settings.repo_path}"

[daemon]
port = {settings.port}
log_level = "{settings.log_level}"
pid_file = ".cortex/cortex.pid"

[skills]
{skills_line}

[watcher]
debounce_ms = 300
ignore = [
  "node_modules",
  ".git",
  "__pycache__",
  "*.pyc",
  ".venv",
  "dist",
  "build",
  ".cortex",
  ".cortex/**",
]

[storage]
metadata_db = ".cortex/metadata.db"
graph_db    = ".cortex/graph/"
vector_db   = ".cortex/vectors/"

[retrieval]
default_token_budget = 8000
semantic_fallback    = true

[mcp]
transport = "stdio"
"""


def _parse_skills_input(raw: str, available: list[str]) -> list[str]:
    if not raw.strip():
        return []
    picked: list[str] = []
    for part in raw.replace(" ", "").split(","):
        if not part:
            continue
        if part.isdigit():
            idx = int(part) - 1
            if 0 <= idx < len(available):
                name = available[idx]
                if name not in picked:
                    picked.append(name)
            else:
                raise click.ClickException(f"Invalid skill number: {part}")
        elif part in available:
            if part not in picked:
                picked.append(part)
        else:
            raise click.ClickException(
                f"Unknown skill '{part}'. Choose: {', '.join(available)}"
            )
    return picked


def _validate_repo_path(project_root: Path, repo_path: str) -> str:
    repo_path = repo_path.strip() or "."
    target = (project_root / repo_path).resolve()
    if not target.exists():
        raise click.ClickException(f"repo_path does not exist: {target}")
    if not target.is_dir():
        raise click.ClickException(f"repo_path is not a directory: {target}")
    return repo_path


def collect_init_settings(
    project_root: Path,
    *,
    name: str | None = None,
    port: int | None = None,
    repo_path: str | None = None,
    skills: str | None = None,
    log_level: str | None = None,
    non_interactive: bool = False,
) -> InitSettings:
    project_root = project_root.resolve()
    folder_name = Path.cwd().resolve().name
    available = discover_skill_names()
    defaults = InitSettings(
        project_name=folder_name,
        repo_path=".",
        port=7070,
        log_level="info",
        skills=[],
    )

    if non_interactive:
        settings = InitSettings(
            project_name=name or defaults.project_name,
            repo_path=_validate_repo_path(project_root, repo_path or defaults.repo_path),
            port=port if port is not None else defaults.port,
            log_level=log_level or defaults.log_level,
            skills=_parse_skills_input(skills, available) if skills else [],
        )
        _validate_port(settings.port)
        return settings

    click.echo()
    click.echo(click.style("Cortex project setup", bold=True))
    click.echo(f"Project directory: {project_root}")
    click.echo(f"Folder name (default project name): {folder_name}")
    click.echo()

    project_name = name or click.prompt(
        "Project name",
        default=folder_name,
    )
    project_name = project_name.strip() or defaults.project_name

    repo = repo_path
    if repo is None:
        repo = click.prompt(
            "Path to index (relative to project root)",
            default=defaults.repo_path,
        )
    repo = _validate_repo_path(project_root, repo)

    if port is None:
        port = click.prompt(
            "Daemon HTTP port",
            default=defaults.port,
            type=click.IntRange(1024, 65535),
        )
    else:
        _validate_port(port)

    if log_level is None:
        log_level = click.prompt(
            "Log level",
            default=defaults.log_level,
            type=click.Choice(["debug", "info", "warning", "error"], case_sensitive=False),
        )
    log_level = log_level.lower()

    selected: list[str] = []
    if skills is not None:
        selected = _parse_skills_input(skills, available)
    elif available:
        click.echo()
        click.echo("Framework skills (MCP tools + agent prompt rules):")
        for i, skill in enumerate(available, start=1):
            click.echo(f"  {i}) {skill}")
        click.echo("  Enter numbers or names separated by commas (empty = none)")
        raw = click.prompt("Skills", default="", show_default=False)
        selected = _parse_skills_input(raw, available)

    return InitSettings(
        project_name=project_name,
        repo_path=repo,
        port=int(port),
        log_level=log_level,
        skills=selected,
    )


def _validate_port(port: int) -> None:
    if not 1024 <= port <= 65535:
        raise click.ClickException("Port must be between 1024 and 65535")


def write_init_config(project_root: Path, settings: InitSettings) -> Path:
    project_root = project_root.resolve()
    config_path = project_root / CONFIG_IN_CORTEX
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(render_cortex_toml(settings), encoding="utf-8")
    return config_path
