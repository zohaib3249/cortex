"""Interactive `cortex init` — collect settings and write .cortex/cortex.toml."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import click

# curses is Unix-only — `import curses` itself raises ModuleNotFoundError
# on Windows (`No module named '_curses'`). Guard so the rest of cortex
# can still be imported on Windows; _checkbox_picker falls back to a
# plain numbered prompt when curses is missing.
try:
    import curses  # type: ignore[import-not-found]
    _HAS_CURSES = True
except Exception:
    curses = None  # type: ignore[assignment]
    _HAS_CURSES = False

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
# Default ignore patterns live in .cortex/cortexignore (consolidated from
# Cortex defaults + active skills). Add extras here only if you want them
# applied even when cortexignore is empty.
ignore = []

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


def _plain_picker(items: list[str], title: str = "") -> list[str]:
    """Fallback for environments without curses (Windows) or non-tty
    stdin/stdout (piped, CI). Lists items and prompts for either:
      - ENTER / 'all' → keep all
      - 'none'        → keep nothing
      - '1,3,5'       → keep only those indices (1-based)
    """
    if title:
        click.echo(title)
    for i, name in enumerate(items, 1):
        click.echo(f"  {i}. {name}")
    raw = click.prompt(
        "Skills to enable (ENTER=all, 'none', or comma-separated numbers)",
        default="",
        show_default=False,
    ).strip().lower()
    if not raw or raw == "all":
        return list(items)
    if raw == "none":
        return []
    picked: list[str] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            idx = int(part)
        except ValueError:
            continue
        if 1 <= idx <= len(items):
            name = items[idx - 1]
            if name not in picked:
                picked.append(name)
    return picked


def _checkbox_picker(items: list[str], title: str = "") -> list[str]:
    """Arrow-key + space checkbox picker. All items pre-selected ([*]).

    Controls:
      ↑ / k    move up
      ↓ / j    move down
      space    toggle selection
      a        select all
      n        deselect all
      enter    confirm
      q / esc  confirm with current selection

    Falls back to plain text prompt when stdout is not a tty
    (e.g. piped / non-interactive).
    """
    if not items:
        return []

    # Non-interactive fallback (piped stdin / CI) OR no curses module
    # (Windows). Either way, drop into the plain-text picker.
    if not _HAS_CURSES or not sys.stdout.isatty() or not sys.stdin.isatty():
        return _plain_picker(items, title=title)

    selected = [True] * len(items)
    cursor = 0

    def _draw(stdscr: "curses.window") -> None:
        stdscr.clear()
        h, w = stdscr.getmaxyx()

        if title:
            stdscr.addstr(0, 0, title, curses.A_BOLD)

        help_line = "↑↓ move  space toggle  a all  n none  enter confirm"
        stdscr.addstr(1, 0, help_line, curses.A_DIM)

        start_row = 3
        for i, name in enumerate(items):
            row = start_row + i
            if row >= h - 1:
                break
            marker = "[*]" if selected[i] else "[ ]"
            line = f"  {marker} {name}"
            attr = curses.A_REVERSE if i == cursor else curses.A_NORMAL
            # green [*], dim [ ]
            if selected[i]:
                color = curses.color_pair(1) | attr
            else:
                color = curses.color_pair(2) | attr
            stdscr.addstr(row, 0, line[:w - 1], color)

        # status bar
        n_sel = sum(selected)
        status = f"  {n_sel}/{len(items)} selected"
        try:
            stdscr.addstr(h - 1, 0, status[:w - 1], curses.A_DIM)
        except curses.error:
            pass
        stdscr.refresh()

    def _run(stdscr: "curses.window") -> list[str]:
        nonlocal cursor
        curses.curs_set(0)
        curses.start_color()
        curses.use_default_colors()
        # pair 1 = green (selected), pair 2 = dim (unselected)
        curses.init_pair(1, curses.COLOR_GREEN, -1)
        curses.init_pair(2, -1, -1)

        while True:
            _draw(stdscr)
            key = stdscr.getch()

            if key in (curses.KEY_UP, ord("k")):
                cursor = (cursor - 1) % len(items)
            elif key in (curses.KEY_DOWN, ord("j")):
                cursor = (cursor + 1) % len(items)
            elif key == ord(" "):
                selected[cursor] = not selected[cursor]
            elif key == ord("a"):
                for i in range(len(selected)):
                    selected[i] = True
            elif key == ord("n"):
                for i in range(len(selected)):
                    selected[i] = False
            elif key in (curses.KEY_ENTER, ord("\n"), ord("\r")):
                break
            elif key in (ord("q"), 27):  # q or ESC
                break

        return [name for name, on in zip(items, selected) if on]

    return curses.wrapper(_run)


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
        click.echo(click.style("Select skills", bold=True) + click.style(
            "  (↑↓ move  space toggle  a all  n none  enter confirm)",
            dim=True,
        ))
        selected = _checkbox_picker(
            available,
            title="Framework skills — MCP tools + agent prompt rules",
        )
        # Print what was chosen (curses clears screen, restore context)
        click.echo()
        if selected:
            click.echo("Skills: " + click.style(", ".join(selected), fg="green"))
        else:
            click.echo(click.style("No skills selected", dim=True))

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
