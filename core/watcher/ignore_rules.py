import fnmatch
from pathlib import Path


DEFAULT_IGNORE = [
    "node_modules",
    ".git",
    "__pycache__",
    "*.pyc",
    ".venv",
    "venv",
    "dist",
    "build",
    ".cortex",
    "*.egg-info",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
]

WATCHED_EXTENSIONS = {".py", ".js", ".ts", ".tsx", ".jsx"}


class IgnoreRules:
    def __init__(self, patterns: list[str], repo_path: Path):
        self._patterns = DEFAULT_IGNORE + patterns
        self._repo_path = repo_path
        self._extra = self._load_cortexignore()

    def _load_cortexignore(self) -> list[str]:
        ignore_file = self._repo_path / ".cortexignore"
        if not ignore_file.exists():
            return []
        return [
            line.strip()
            for line in ignore_file.read_text().splitlines()
            if line.strip() and not line.startswith("#")
        ]

    def should_ignore(self, path: Path) -> bool:
        if path.suffix not in WATCHED_EXTENSIONS:
            return True

        all_patterns = self._patterns + self._extra
        parts = path.parts

        for pattern in all_patterns:
            # match against any path component or the full relative path
            rel = str(path.relative_to(self._repo_path) if path.is_absolute() else path)
            if fnmatch.fnmatch(path.name, pattern):
                return True
            if any(fnmatch.fnmatch(part, pattern) for part in parts):
                return True
            if fnmatch.fnmatch(rel, pattern):
                return True
        return False
