import logging
from pathlib import Path
from typing import TYPE_CHECKING

from .enricher import DiagnosticEnricher
from .models import DiagnosticIssue
from .builtin_python import builtin_python_diagnostics
from .providers import PythonDiagnosticsProvider, TypeScriptDiagnosticsProvider, _dedupe_issues

if TYPE_CHECKING:
    from core.storage.repositories.symbol_repository import SymbolRepository

logger = logging.getLogger(__name__)

_PY = {".py"}
_TS = {".ts", ".tsx", ".js", ".jsx"}


class DiagnosticsEngine:
    def __init__(self, repo_path: Path, symbols: "SymbolRepository | None" = None):
        self.repo_path = Path(repo_path).resolve()
        self._symbols = symbols
        self._enricher = DiagnosticEnricher(symbols)
        self._python = PythonDiagnosticsProvider(self.repo_path)
        self._typescript = TypeScriptDiagnosticsProvider(self.repo_path)

    def get_file_issues(self, path: str | Path) -> dict:
        resolved = self._resolve_path(path)
        if resolved is None:
            return {"error": f"File not found: {path}", "issues": [], "scope": "file"}

        issues = self._collect_for_path(resolved)
        enriched = [self._enricher.enrich(i).to_dict() for i in issues]
        return {
            "scope": "file",
            "file": str(resolved),
            "path_relative": self._relative(resolved),
            "issue_count": len(enriched),
            "issues": enriched,
            "tools_available": self.available_tools(),
        }

    def get_project_issues(
        self,
        path: str | Path | None = None,
        limit: int = 500,
    ) -> dict:
        if path:
            return self.get_file_issues(path)

        limit = max(50, min(limit, 5000))
        scan_paths = self._indexed_scan_paths()

        issues: list[DiagnosticIssue] = []
        issues.extend(self._python.check_project(scan_paths))
        issues.extend(self._typescript.check_project())

        if len(issues) < limit:
            for fp in scan_paths:
                if len(issues) >= limit:
                    break
                if fp.suffix.lower() in _PY:
                    issues.extend(builtin_python_diagnostics(fp))

        issues = _dedupe_issues(issues)[:limit]
        enriched = [self._enricher.enrich(i).to_dict() for i in issues]
        files_with_issues = len({i["file"] for i in enriched if i.get("file")})

        return {
            "scope": "project",
            "repo": str(self.repo_path),
            "files_indexed": len(scan_paths),
            "files_with_issues": files_with_issues,
            "issue_count": len(enriched),
            "limit": limit,
            "truncated": len(enriched) >= limit,
            "issues": enriched,
            "tools_available": self.available_tools(),
        }

    def available_tools(self) -> dict:
        import shutil
        return {
            "pyright": bool(shutil.which("pyright") or shutil.which("basedpyright")),
            "ruff": bool(shutil.which("ruff")),
            "pylint": bool(shutil.which("pylint")),
            "tsc": bool(shutil.which("tsc")),
            "builtin_python": True,
        }

    def _indexed_scan_paths(self) -> list[Path]:
        paths: list[Path] = []
        if self._symbols:
            for p in self._symbols.all_file_paths():
                fp = Path(p)
                if not fp.is_absolute():
                    fp = (self.repo_path / fp).resolve()
                else:
                    fp = fp.resolve()
                if fp.exists() and fp.is_file() and not self._skip_path(fp):
                    if fp.suffix.lower() in _PY | _TS:
                        paths.append(fp)
            if paths:
                return sorted(paths)

        for pattern in ("*.py", "*.ts", "*.tsx"):
            for fp in self.repo_path.rglob(pattern):
                if not self._skip_path(fp):
                    paths.append(fp.resolve())
        return sorted(set(paths))

    def _collect_for_path(self, path: Path) -> list[DiagnosticIssue]:
        suf = path.suffix.lower()
        if suf in _PY:
            return self._python.check_file(path)
        if suf in _TS:
            return self._typescript.check_file(path)
        return []

    def _resolve_path(self, path: str | Path) -> Path | None:
        p = Path(path)
        if p.is_absolute() and p.exists():
            return p.resolve()
        candidate = (self.repo_path / p).resolve()
        if candidate.exists():
            return candidate
        if p.exists():
            return p.resolve()
        return None

    def _relative(self, path: Path) -> str:
        try:
            return str(path.relative_to(self.repo_path))
        except ValueError:
            return str(path)

    def _skip_path(self, path: Path) -> bool:
        parts = path.parts
        skip = {
            "node_modules", ".git", ".venv", "venv", "dist", "build",
            ".cortex", "__pycache__", ".mypy_cache",
        }
        return any(part in skip for part in parts)
