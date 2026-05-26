from pathlib import Path


_EXT_TO_LANG: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
}


def language_for(path: Path) -> str | None:
    return _EXT_TO_LANG.get(path.suffix.lower())
