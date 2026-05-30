"""
Ignore rules for watcher and reindex.

Sources (merged, in order):
  1. Built-in defaults (includes .cortex)
  2. cortex.toml [watcher] ignore = [...]
  3. .cortex/cortexignore (preferred), then legacy ./.cortexignore

Pattern forms:
  - Glob: node_modules, *.pyc, **/migrations/**
  - Directory: migrations/  (folder and all contents)
  - Regex: re:pattern or regex:pattern (matched against relative path)
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


# Directory names skipped anywhere in the tree (fast prune during os.walk).
SKIP_DIR_NAMES = frozenset({
    ".cortex", ".git", ".github", "node_modules", "__pycache__", ".venv", "venv", ".venv",
    "dist", "build", ".next", ".nuxt", ".svelte-kit", ".turbo", ".parcel-cache",
    "out", ".output", ".cache", "coverage", "htmlcov", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", ".tox", ".eggs", ".yarn", ".pnpm-store", ".npm", "bower_components",
    "target", "Pods", "DerivedData", "vendor", ".gradle", ".idea", ".vscode",
    "storybook-static", ".docusaurus", ".vercel", ".netlify", "tmp", "temp",
    ".claude", ".cursor", "cortex.egg-info",
})

DEFAULT_IGNORE = [
    ".cortex",
    ".cortex/**",
    "node_modules",
    "node_modules/**",
    ".git",
    ".git/**",
    ".github",
    ".github/**",
    "__pycache__",
    "__pycache__/**",
    "*.pyc",
    "*.pyo",
    ".venv",
    ".venv/**",
    "venv",
    "venv/**",
    "dist",
    "dist/**",
    "build",
    "build/**",
    "*.egg-info",
    "*.egg-info/**",
    "cortex.egg-info",
    "cortex.egg-info/**",
    ".mypy_cache",
    ".mypy_cache/**",
    ".pytest_cache",
    ".pytest_cache/**",
    ".ruff_cache",
    ".ruff_cache/**",
    ".tox",
    ".tox/**",
    "htmlcov",
    "htmlcov/**",
    "coverage",
    "coverage/**",
    ".coverage",
    ".nyc_output",
    ".nyc_output/**",
    ".next",
    ".next/**",
    ".nuxt",
    ".nuxt/**",
    ".svelte-kit",
    ".svelte-kit/**",
    ".turbo",
    ".turbo/**",
    ".parcel-cache",
    ".parcel-cache/**",
    "out",
    "out/**",
    ".output",
    ".output/**",
    ".cache",
    ".cache/**",
    ".yarn",
    ".yarn/**",
    ".pnpm-store",
    ".pnpm-store/**",
    ".npm",
    ".npm/**",
    "bower_components",
    "bower_components/**",
    "storybook-static",
    "storybook-static/**",
    ".docusaurus",
    ".docusaurus/**",
    ".vercel",
    ".vercel/**",
    ".netlify",
    ".netlify/**",
    "target",
    "target/**",
    "Pods",
    "Pods/**",
    "DerivedData",
    "DerivedData/**",
    "vendor",
    "vendor/**",
    ".gradle",
    ".gradle/**",
    ".idea",
    ".idea/**",
    ".vscode",
    ".vscode/**",
    "tmp",
    "tmp/**",
    "temp",
    "temp/**",
    ".claude",
    ".claude/**",
    ".cursor",
    ".cursor/**",
    ".cursorignore",
    ".cursorignore/**",
    "*.min.js",
    "*.min.css",
    "*.map",
    "*.bundle.js",
]

WATCHED_EXTENSIONS = {".py", ".js", ".ts", ".tsx", ".jsx"}

# Extensions claimed by active skills get unioned into the per-instance
# `_watched_exts` at construction time (see IgnoreRules.__init__). Without
# this, framework-only files like *.dart / *.go / *.cs are dropped at the
# walk filter — even though the corresponding skill is enabled.
_SKILL_EXTENSIONS_BY_NAME: dict[str, set[str]] = {
    "flutter": {".dart"},
    "golang": {".go"},
    "csharp": {".cs", ".csproj"},
    # Python/JS/TS skills already covered by WATCHED_EXTENSIONS.
}

# Non-extension filenames (like pubspec.yaml, go.mod) claimed by skills.
_SKILL_FILENAMES_BY_NAME: dict[str, set[str]] = {
    "flutter": {"pubspec.yaml"},
    "golang": {"go.mod", "go.sum"},
}

# Hard guardrails — always ignored regardless of cortexignore contents.
# Without these, a user emptying the file could index `.git` or `.cortex`
# itself, both of which would corrupt the index or burn disk.
HARDCODED_IGNORE = [
    ".cortex",
    ".cortex/**",
    ".git",
    ".git/**",
]


@dataclass
class _Pattern:
    raw: str
    kind: str  # glob | dir | regex
    value: str
    regex: re.Pattern[str] | None = None


class IgnoreRules:
    def __init__(
        self,
        patterns: list[str],
        repo_path: Path,
        active_skills: list[str] | None = None,
    ):
        self._repo_path = Path(repo_path).resolve()
        self._toml_patterns = list(patterns)
        self._patterns = self._compile(self._merge_sources())
        # Extend the watched-extension and watched-filename sets with
        # whatever the active skills declare. Without this, framework-only
        # languages (Dart, Go, C#) get dropped by `should_ignore` even
        # though the skill is enabled and the watcher dispatcher would
        # happily route them.
        exts: set[str] = set(WATCHED_EXTENSIONS)
        names: set[str] = set()
        for name in (active_skills or []):
            exts.update(_SKILL_EXTENSIONS_BY_NAME.get(name, set()))
            names.update(_SKILL_FILENAMES_BY_NAME.get(name, set()))
        self._watched_exts = exts
        self._watched_names = names

    def _merge_sources(self) -> list[str]:
        """
        Resolve the active rule set.

        Precedence:
          - If .cortex/cortexignore exists AND has any non-comment line:
              HARDCODED_IGNORE + cortexignore lines
              (file is the policy — DEFAULT_IGNORE and TOML patterns ignored)
          - Otherwise (file missing or only comments / whitespace):
              HARDCODED_IGNORE + DEFAULT_IGNORE + TOML patterns
        """
        user_lines = self._load_cortexignore()
        if user_lines:
            return list(HARDCODED_IGNORE) + user_lines
        return list(HARDCODED_IGNORE) + list(DEFAULT_IGNORE) + self._toml_patterns

    def _load_cortexignore(self) -> list[str]:
        from core.config_paths import cortexignore_path, legacy_cortexignore_path

        lines: list[str] = []
        for ignore_file in (
            cortexignore_path(self._repo_path),
            legacy_cortexignore_path(self._repo_path),
        ):
            if not ignore_file.is_file():
                continue
            for line in ignore_file.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line not in lines:
                    lines.append(line)
        return lines

    def _compile(self, raw_patterns: list[str]) -> list[_Pattern]:
        out: list[_Pattern] = []
        seen: set[str] = set()
        for raw in raw_patterns:
            raw = raw.strip()
            if not raw or raw in seen or raw.startswith("!"):
                continue
            seen.add(raw)
            if raw.startswith(("re:", "regex:")):
                expr = raw.split(":", 1)[1].strip()
                try:
                    out.append(_Pattern(raw=raw, kind="regex", value=expr, regex=re.compile(expr)))
                except re.error:
                    pass
                continue
            if raw.endswith("/"):
                out.append(_Pattern(raw=raw, kind="dir", value=raw.rstrip("/")))
                continue
            out.append(_Pattern(raw=raw, kind="glob", value=raw))
        return out

    def reload(self) -> None:
        """Re-read .cortexignore (e.g. after file change) and recompile."""
        self._patterns = self._compile(self._merge_sources())

    def set_toml_patterns(self, patterns: list[str]) -> None:
        self._toml_patterns = list(patterns)

    def _relative(self, path: Path) -> str:
        p = path.resolve()
        try:
            return p.relative_to(self._repo_path).as_posix()
        except ValueError:
            return p.name

    def _in_cortex_dir(self, path: Path) -> bool:
        p = path.resolve()
        cortex = self._repo_path / ".cortex"
        try:
            p.relative_to(cortex)
            return True
        except ValueError:
            pass
        return ".cortex" in p.parts

    def _match_glob(self, pattern: str, rel: str, name: str, parts: tuple[str, ...]) -> bool:
        if fnmatch.fnmatch(name, pattern):
            return True
        if fnmatch.fnmatch(rel, pattern):
            return True
        if any(fnmatch.fnmatch(part, pattern) for part in parts):
            return True
        if "**" in pattern:
            norm = pattern.replace("**/", "").replace("/**", "").strip("/")
            if norm and norm in parts:
                return True
            if norm and (rel == norm or rel.startswith(norm + "/")):
                return True
        return False

    def _match_dir(self, dir_name: str, rel: str, parts: tuple[str, ...]) -> bool:
        if not dir_name:
            return False
        if dir_name in parts:
            return True
        if rel == dir_name or rel.startswith(dir_name + "/"):
            return True
        return False

    def path_is_ignored(self, path: Path, *, is_dir: bool | None = None) -> bool:
        """True if this path should be skipped (file or directory)."""
        p = path.resolve()
        if self._in_cortex_dir(p):
            return True

        rel = self._relative(p)
        parts = Path(rel).parts
        name = p.name

        for pat in self._patterns:
            if pat.kind == "regex" and pat.regex:
                if pat.regex.search(rel) or pat.regex.search(name):
                    return True
                continue
            if pat.kind == "dir":
                if self._match_dir(pat.value, rel, parts):
                    return True
                continue
            if pat.kind == "glob" and self._match_glob(pat.value, rel, name, parts):
                return True

        if is_dir is False or (is_dir is None and not p.is_dir()):
            for parent in Path(rel).parents:
                if parent == Path("."):
                    continue
                parent_rel = parent.as_posix()
                for pat in self._patterns:
                    if pat.kind == "dir" and self._match_dir(pat.value, parent_rel, parent.parts):
                        return True
        return False

    def should_ignore_dir(self, path: Path) -> bool:
        return self.path_is_ignored(path, is_dir=True)

    def should_ignore(self, path: Path) -> bool:
        """Ignore non-indexable or excluded files."""
        p = path.resolve()
        if p.is_dir():
            return self.should_ignore_dir(p)
        if self.path_is_ignored(p, is_dir=False):
            return True
        if p.suffix.lower() in self._watched_exts:
            return False
        if p.name in self._watched_names:
            return False
        return True

    def iter_indexable_files(self) -> Iterator[Path]:
        """Walk repo, pruning ignored directories (faster than rglob + filter)."""
        for dirpath, dirnames, filenames in os.walk(self._repo_path, topdown=True):
            root = Path(dirpath)
            if self.should_ignore_dir(root):
                dirnames.clear()
                continue

            kept_dirs: list[str] = []
            for d in dirnames:
                if d in SKIP_DIR_NAMES:
                    continue
                child = root / d
                if self.should_ignore_dir(child):
                    continue
                kept_dirs.append(d)
            dirnames[:] = kept_dirs

            for fn in filenames:
                fp = root / fn
                if not self.should_ignore(fp):
                    yield fp

    def explain(self, path: Path) -> dict:
        """Debug why a path is ignored or indexed."""
        p = path.resolve()
        rel = self._relative(p)
        return {
            "path": str(p),
            "relative": rel,
            "in_cortex_dir": self._in_cortex_dir(p),
            "ignored": self.should_ignore(p) if p.is_file() else self.should_ignore_dir(p),
            "extension_watched": p.suffix.lower() in WATCHED_EXTENSIONS if p.is_file() else None,
            "pattern_count": len(self._patterns),
        }
