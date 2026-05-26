"""Create .cortexignore in the project root when missing."""

from pathlib import Path

CORTEXIGNORE_TEMPLATE = """# Cortex ignore — same idea as .gitignore
# Edit this file to exclude paths from indexing and the dashboard file tree.
#
# Pattern types:
#   migrations/       directory (and everything under it)
#   **/tests/**       any path segment
#   *.generated.ts    file glob
#   re:^_private/     regex on project-relative path
#
# Merged with [watcher].ignore in cortex.toml. .cortex/ is always ignored.

# Cortex data (do not remove unless you know what you are doing)
.cortex/

# Common noise
node_modules/
.git/
.venv/
venv/
dist/
build/
**/__pycache__/
*.pyc
*.pyo
.mypy_cache/
.pytest_cache/
.ruff_cache/
.coverage
htmlcov/

# Add your project paths below:
# apps/legacy/
# **/migrations/**
# re:.*\\.min\\.js$
"""


def ensure_cortexignore(project_root: Path) -> bool:
    """
    Write .cortexignore if it does not exist.
    Returns True when the file was created, False if it already existed.
    """
    root = Path(project_root).resolve()
    path = root / ".cortexignore"
    if path.exists():
        return False
    path.write_text(CORTEXIGNORE_TEMPLATE, encoding="utf-8")
    return True
