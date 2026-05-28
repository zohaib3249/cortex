"""Locate cortex.toml and project root (.cortex/ holds per-project config)."""

from __future__ import annotations

from pathlib import Path

CORTEX_DIR = ".cortex"
CONFIG_NAME = "cortex.toml"
CONFIG_IN_CORTEX = Path(CORTEX_DIR) / CONFIG_NAME
LEGACY_CONFIG = Path(CONFIG_NAME)
CORTEXIGNORE_NAME = "cortexignore"
CORTEXIGNORE_IN_CORTEX = Path(CORTEX_DIR) / CORTEXIGNORE_NAME
LEGACY_CORTEXIGNORE = Path(".cortexignore")


def project_root_from_config(config_path: Path) -> Path:
    config_path = config_path.resolve()
    if config_path.parent.name == CORTEX_DIR:
        return config_path.parent.parent
    return config_path.parent


def resolve_config(
    config_path: Path | None = None,
    *,
    cwd: Path | None = None,
) -> tuple[Path, Path]:
    """
    Return (config_path, project_root).

    Preferred: <project>/.cortex/cortex.toml
    Legacy:     <project>/cortex.toml
    """
    if config_path is not None:
        path = config_path.resolve()
        if not path.exists():
            raise FileNotFoundError(f"Config not found: {path}")
        return path, project_root_from_config(path)

    start = (cwd or Path.cwd()).resolve()

    for directory in (start, *start.parents):
        modern = directory / CONFIG_IN_CORTEX
        if modern.is_file():
            return modern.resolve(), directory.resolve()

        legacy = directory / LEGACY_CONFIG
        if legacy.is_file():
            return legacy.resolve(), directory.resolve()

    raise FileNotFoundError(
        f"No {CONFIG_IN_CORTEX} or {LEGACY_CONFIG} under {start}. Run `cortex init`."
    )


def cortexignore_path(project_root: Path) -> Path:
    return project_root.resolve() / CORTEXIGNORE_IN_CORTEX


def legacy_cortexignore_path(project_root: Path) -> Path:
    return project_root.resolve() / LEGACY_CORTEXIGNORE


def read_active_skills(project_root: Path) -> list[str]:
    import tomllib

    try:
        config_path, _ = resolve_config(cwd=project_root)
    except FileNotFoundError:
        return []
    with open(config_path, "rb") as f:
        return list(tomllib.load(f).get("skills", {}).get("active", []))


def has_cortex_config(cwd: Path | None = None) -> bool:
    try:
        resolve_config(cwd=cwd or Path.cwd())
        return True
    except FileNotFoundError:
        return False


def ensure_cortex_config_in_dot_cortex(project_root: Path) -> Path:
    """Create .cortex/cortex.toml from legacy root file or template if missing."""
    project_root = project_root.resolve()
    modern = project_root / CONFIG_IN_CORTEX
    if modern.is_file():
        return modern

    legacy = project_root / LEGACY_CONFIG
    modern.parent.mkdir(parents=True, exist_ok=True)

    if legacy.is_file():
        modern.write_text(legacy.read_text(encoding="utf-8"), encoding="utf-8")
        return modern

    template = _default_template_text(project_root.name)
    modern.write_text(template, encoding="utf-8")
    return modern


def _default_template_text(project_name: str) -> str:
    template_path = Path(__file__).resolve().parent / "templates" / CONFIG_NAME
    if template_path.is_file():
        text = template_path.read_text(encoding="utf-8")
        return text.replace('name = "my-project"', f'name = "{project_name}"', 1)
    return f'''[project]
name = "{project_name}"
repo_path = "."

[daemon]
port = 7070
log_level = "info"
pid_file = ".cortex/cortex.pid"

[skills]
active = []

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

[clusters]
enabled = true
execution = true
pattern = false
change = false
git_history_days = 90

[redundancy]
enabled = true
'''
