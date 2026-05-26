"""Create .cortex/cortexignore when missing (per-project ignore list)."""

from pathlib import Path

from core.config_paths import CORTEXIGNORE_IN_CORTEX, legacy_cortexignore_path

CORTEXIGNORE_TEMPLATE = """# Cortex ignore — same idea as .gitignore
# Lives in .cortex/cortexignore — edit to exclude paths from indexing.
#
# Pattern types:
#   migrations/       directory (and everything under it)
#   **/tests/**       any path segment
#   *.generated.ts    file glob
#   re:^_private/     regex on project-relative path
#
# Merged with [watcher].ignore in .cortex/cortex.toml

# Common noise (also in Cortex built-in defaults)
node_modules/
.git/
.venv/
venv/
dist/
build/
.next/
.nuxt/
.svelte-kit/
.turbo/
.parcel-cache/
out/
.cache/
**/__pycache__/
*.pyc
*.pyo
.mypy_cache/
.pytest_cache/
.ruff_cache/
.coverage
htmlcov/
coverage/
target/
vendor/
*.min.js
*.min.css
*.map

# Add your project paths below:
# apps/legacy/
# **/migrations/**
# re:.*\\.min\\.js$
"""


def ensure_cortexignore(project_root: Path) -> bool:
    """
    Write .cortex/cortexignore if missing.
    Migrates from legacy ./.cortexignore when present.
    Returns True when the file was created, False if it already existed.
    """
    root = Path(project_root).resolve()
    path = root / CORTEXIGNORE_IN_CORTEX
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    legacy = legacy_cortexignore_path(root)
    if legacy.is_file():
        path.write_text(legacy.read_text(encoding="utf-8"), encoding="utf-8")
        return True
    path.write_text(CORTEXIGNORE_TEMPLATE, encoding="utf-8")
    return True
