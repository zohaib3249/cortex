import json
import logging
import re
import shutil
import subprocess
from pathlib import Path

from .builtin_python import builtin_python_diagnostics
from .models import DiagnosticIssue
from .symbol_from_message import infer_category_and_symbol

logger = logging.getLogger(__name__)


def _run(cmd: list[str], cwd: Path, timeout: int = 120) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as e:
        logger.debug("diagnostics cmd failed %s: %s", cmd[0], e)
        return None


def _which(name: str) -> str | None:
    return shutil.which(name)


class PythonDiagnosticsProvider:
    def __init__(self, repo_path: Path):
        self.repo_path = repo_path.resolve()

    def check_file(self, path: Path) -> list[DiagnosticIssue]:
        path = path.resolve()
        issues: list[DiagnosticIssue] = []
        issues.extend(self._pyright([str(path)]))
        issues.extend(self._ruff([str(path)]))
        issues.extend(self._pylint(path))
        issues.extend(builtin_python_diagnostics(path))
        return _dedupe_issues(issues)

    def check_project(self, paths: list[Path] | None = None) -> list[DiagnosticIssue]:
        """Run repo-wide analyzers, then builtin checks on indexed paths."""
        issues: list[DiagnosticIssue] = []
        issues.extend(self._pyright([str(self.repo_path)]))
        issues.extend(self._ruff_project())
        if paths:
            for p in paths:
                if p.suffix.lower() == ".py":
                    issues.extend(builtin_python_diagnostics(p))
        return _dedupe_issues(issues)

    def _ruff_project(self) -> list[DiagnosticIssue]:
        exe = _which("ruff")
        if not exe:
            return []
        proc = _run([exe, "check", "--output-format", "json", "."], self.repo_path, timeout=180)
        if not proc or not proc.stdout.strip():
            return []
        try:
            items = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return []
        if not isinstance(items, list):
            return []
        out: list[DiagnosticIssue] = []
        for d in items:
            loc = d.get("location") or {}
            end = d.get("end_location") or {}
            msg = d.get("message", "")
            code = d.get("code")
            cat, sym = infer_category_and_symbol(msg, code)
            out.append(
                DiagnosticIssue(
                    file=d.get("filename", ""),
                    line=int(loc.get("row") or 1),
                    column=int(loc.get("column") or 1),
                    end_line=int(end.get("row")) if end.get("row") else None,
                    end_column=int(end.get("column")) if end.get("column") else None,
                    message=msg,
                    severity="error" if str(code or "").startswith("E") else "warning",
                    code=code,
                    rule=code,
                    category=cat,
                    symbol=sym,
                    source="ruff",
                )
            )
        return out

    def _pyright(self, paths: list[str]) -> list[DiagnosticIssue]:
        exe = _which("pyright") or _which("basedpyright")
        if not exe:
            return []
        proc = _run([exe, "--outputjson", *paths], self.repo_path)
        if not proc or proc.returncode not in (0, 1) or not proc.stdout.strip():
            return []
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return []
        out: list[DiagnosticIssue] = []
        for d in data.get("generalDiagnostics", []):
            rng = d.get("range") or {}
            start = rng.get("start") or {}
            end = rng.get("end") or {}
            msg = d.get("message", "")
            rule = d.get("rule")
            cat, sym = infer_category_and_symbol(msg, rule)
            out.append(
                DiagnosticIssue(
                    file=d.get("file", paths[0] if paths else ""),
                    line=int(start.get("line", 0)) + 1,
                    column=int(start.get("character", 0)) + 1,
                    end_line=int(end.get("line", 0)) + 1 if end.get("line") is not None else None,
                    end_column=int(end.get("character", 0)) + 1 if end.get("character") is not None else None,
                    message=msg,
                    severity=_map_severity(d.get("severity", "error")),
                    code=rule,
                    rule=rule,
                    category=cat,
                    symbol=sym,
                    source="pyright",
                )
            )
        return out

    def _ruff(self, paths: list[str]) -> list[DiagnosticIssue]:
        exe = _which("ruff")
        if not exe:
            return []
        proc = _run([exe, "check", "--output-format", "json", *paths], self.repo_path)
        if not proc or not proc.stdout.strip():
            return []
        try:
            items = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return []
        if not isinstance(items, list):
            return []
        out: list[DiagnosticIssue] = []
        for d in items:
            loc = d.get("location") or {}
            end = d.get("end_location") or {}
            msg = d.get("message", "")
            code = d.get("code")
            cat, sym = infer_category_and_symbol(msg, code)
            out.append(
                DiagnosticIssue(
                    file=d.get("filename", ""),
                    line=int(loc.get("row") or 1),
                    column=int(loc.get("column") or 1),
                    end_line=int(end.get("row")) if end.get("row") else None,
                    end_column=int(end.get("column")) if end.get("column") else None,
                    message=msg,
                    severity="error" if str(code or "").startswith("E") else "warning",
                    code=code,
                    rule=code,
                    category=cat,
                    symbol=sym,
                    source="ruff",
                )
            )
        return out

    def _pylint(self, path: Path) -> list[DiagnosticIssue]:
        exe = _which("pylint")
        if not exe:
            return []
        proc = _run(
            [exe, str(path), "--output-format=json", "--score=no", "--reports=no"],
            self.repo_path,
            timeout=90,
        )
        if not proc or not proc.stdout.strip():
            return []
        try:
            items = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return []
        out: list[DiagnosticIssue] = []
        for d in items:
            msg = d.get("message", "")
            code = d.get("message-id") or d.get("symbol")
            cat, sym = infer_category_and_symbol(msg, code)
            out.append(
                DiagnosticIssue(
                    file=d.get("path", str(path)),
                    line=int(d.get("line") or 1),
                    column=int(d.get("column") or 1),
                    message=msg,
                    severity=_map_severity(d.get("type", "error")),
                    code=code,
                    rule=code,
                    category=cat,
                    symbol=sym,
                    source="pylint",
                )
            )
        return out


class TypeScriptDiagnosticsProvider:
    def __init__(self, repo_path: Path):
        self.repo_path = repo_path.resolve()

    def check_file(self, path: Path) -> list[DiagnosticIssue]:
        path = path.resolve()
        issues = self._pyright([str(path)])
        if not issues:
            issues = self._tsc_file(path)
        return _dedupe_issues(issues)

    def check_project(self, paths: list[Path] | None = None) -> list[DiagnosticIssue]:
        if paths:
            out: list[DiagnosticIssue] = []
            for p in paths:
                if p.suffix in (".ts", ".tsx", ".js", ".jsx"):
                    out.extend(self.check_file(p))
            return _dedupe_issues(out)
        issues = self._pyright_project()
        if not issues:
            issues = self._tsc_project()
        return _dedupe_issues(issues)

    def _pyright(self, paths: list[str]) -> list[DiagnosticIssue]:
        exe = _which("pyright") or _which("basedpyright")
        if not exe:
            return []
        proc = _run([exe, "--outputjson", *paths], self.repo_path)
        if not proc or not proc.stdout.strip():
            return []
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return []
        return _parse_pyright_json(data)

    def _pyright_project(self) -> list[DiagnosticIssue]:
        exe = _which("pyright") or _which("basedpyright")
        if not exe:
            return []
        proc = _run([exe, "--outputjson"], self.repo_path)
        if not proc or not proc.stdout.strip():
            return []
        try:
            return _parse_pyright_json(json.loads(proc.stdout))
        except json.JSONDecodeError:
            return []

    def _tsc_project(self) -> list[DiagnosticIssue]:
        tsconfig = self.repo_path / "tsconfig.json"
        if not tsconfig.exists():
            return []
        tsc = _which("tsc") or str(self.repo_path / "node_modules" / ".bin" / "tsc")
        if not Path(tsc).exists() and not shutil.which("tsc"):
            return []
        proc = _run([tsc, "--noEmit", "-p", str(tsconfig)], self.repo_path)
        if not proc:
            return []
        return _parse_tsc_output(proc.stdout + proc.stderr)

    def _tsc_file(self, path: Path) -> list[DiagnosticIssue]:
        tsc = _which("tsc")
        if not tsc:
            return []
        proc = _run([tsc, "--noEmit", str(path)], self.repo_path)
        if not proc:
            return []
        return _parse_tsc_output(proc.stdout + proc.stderr)


def _parse_pyright_json(data: dict) -> list[DiagnosticIssue]:
    out: list[DiagnosticIssue] = []
    for d in data.get("generalDiagnostics", []):
        rng = d.get("range") or {}
        start = rng.get("start") or {}
        end = rng.get("end") or {}
        msg = d.get("message", "")
        rule = d.get("rule")
        cat, sym = infer_category_and_symbol(msg, rule)
        out.append(
            DiagnosticIssue(
                file=d.get("file", ""),
                line=int(start.get("line", 0)) + 1,
                column=int(start.get("character", 0)) + 1,
                end_line=int(end.get("line", 0)) + 1 if end.get("line") is not None else None,
                end_column=int(end.get("character", 0)) + 1 if end.get("character") is not None else None,
                message=msg,
                severity=_map_severity(d.get("severity", "error")),
                code=rule,
                rule=rule,
                category=cat,
                symbol=sym,
                source="pyright",
            )
        )
    return out


_TSC_LINE = re.compile(
    r"^(?P<file>[^(\s]+)\((?P<line>\d+),(?P<col>\d+)\): error TS(?P<code>\d+): (?P<msg>.+)$"
)


def _parse_tsc_output(text: str) -> list[DiagnosticIssue]:
    out: list[DiagnosticIssue] = []
    for line in text.splitlines():
        m = _TSC_LINE.match(line.strip())
        if not m:
            continue
        msg = m.group("msg")
        code = f"TS{m.group('code')}"
        cat, sym = infer_category_and_symbol(msg, code)
        out.append(
            DiagnosticIssue(
                file=m.group("file"),
                line=int(m.group("line")),
                column=int(m.group("col")),
                message=msg,
                severity="error",
                code=code,
                category=cat,
                symbol=sym,
                source="tsc",
            )
        )
    return out


def _map_severity(raw: str) -> str:
    s = (raw or "error").lower()
    if s in ("warning", "warn"):
        return "warning"
    if s in ("information", "info"):
        return "info"
    if s == "hint":
        return "hint"
    return "error"


def _dedupe_issues(issues: list[DiagnosticIssue]) -> list[DiagnosticIssue]:
    seen: set[tuple] = set()
    out: list[DiagnosticIssue] = []
    for i in issues:
        key = (i.file, i.line, i.column, i.code or "", i.message[:80])
        if key in seen:
            continue
        seen.add(key)
        out.append(i)
    return sorted(out, key=lambda x: (x.file, x.line, x.column))
