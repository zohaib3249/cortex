"""Web terminal: filesystem + whitelisted cortex commands (repo-bound cwd)."""

from __future__ import annotations

import shlex
from pathlib import Path

from .cli_runner import assert_allowed, parse_cli_line, run_cli

_CLI_ALIASES = {
    "find": "find-symbol",
    "usages": "find-usages",
    "metadata": "get-metadata",
    "deps": "find-dependencies",
    "context": "project-context",
}


def _resolve_cwd(cwd: str | None, repo_root: Path) -> Path:
    root = repo_root.resolve()
    if not cwd or cwd == "~":
        return root
    p = Path(cwd)
    if not p.is_absolute():
        p = (root / p).resolve()
    else:
        p = p.resolve()
    try:
        p.relative_to(root)
    except ValueError as e:
        raise ValueError(f"Path must be inside project repo: {root}") from e
    return p


def _resolve_path(arg: str, cwd: Path, repo_root: Path) -> Path:
    p = Path(arg)
    resolved = p.resolve() if p.is_absolute() else (cwd / p).resolve()
    resolved.relative_to(repo_root.resolve())
    return resolved


def run_terminal(
    command: str,
    cwd: str | None,
    *,
    repo_root: Path,
    config_path: Path | None = None,
    storage=None,
) -> dict:
    """
    Run one terminal line. Returns output, cwd, exit_code, ok, stderr.
  """
    line = (command or "").strip()
    if not line:
        raise ValueError("Empty command")

    repo_root = repo_root.resolve()
    current = _resolve_cwd(cwd, repo_root)

    try:
        parts = shlex.split(line)
    except ValueError as e:
        return _fail(str(e), current)

    head = parts[0].lower()
    rest = parts[1:]

    if head in ("clear", "cls"):
        return _ok("", current)

    if head in ("help", "?"):
        return _ok(
            _help_text(),
            current,
        )

    if head == "pwd":
        return _ok(str(current), current)

    if head == "cd":
        target = rest[0] if rest else str(repo_root)
        try:
            new = _resolve_path(target, current, repo_root)
        except ValueError as e:
            return _fail(str(e), current)
        if not new.is_dir():
            return _fail(f"not a directory: {new}", current)
        return _ok("", new)

    if head in ("ls", "ll"):
        long_fmt = head == "ll" or "-l" in rest or "--long" in rest
        show_all = "-a" in rest or "--all" in rest
        paths = [p for p in rest if not p.startswith("-")]
        try:
            target = _resolve_path(paths[0], current, repo_root) if paths else current
        except ValueError as e:
            return _fail(str(e), current)
        if not target.exists():
            return _fail(f"not found: {target}", current)
        lines = _format_ls(target, long_fmt=long_fmt, show_all=show_all)
        return _ok("\n".join(lines), current)

    if head == "cat":
        if not rest:
            return _fail("usage: cat <file>", current)
        try:
            path = _resolve_path(rest[0], current, repo_root)
        except ValueError as e:
            return _fail(str(e), current)
        if not path.is_file():
            return _fail(f"not a file: {path}", current)
        if path.stat().st_size > 200_000:
            return _fail("file too large (>200KB)", current)
        return _ok(path.read_text(encoding="utf-8", errors="replace"), current)

    if head == "status" and storage is not None:
        stats = storage.stats()
        out = (
            f"project repo: {repo_root}\n"
            f"cwd:         {current}\n"
            f"files:       {stats.get('files', 0)}\n"
            f"symbols:     {stats.get('symbols', 0)}"
        )
        return _ok(out, current)

    argv = list(parts)
    if argv[0].lower() in _CLI_ALIASES:
        argv[0] = _CLI_ALIASES[argv[0].lower()]

    try:
        assert_allowed(argv)
    except ValueError as e:
        return _fail(str(e), current)

    try:
        result = run_cli(argv, config_path)
        result["cwd"] = str(current)
        return result
    except Exception as e:
        return _fail(str(e), current)


def _format_ls(target: Path, *, long_fmt: bool, show_all: bool) -> list[str]:
    if target.is_file():
        return [_ls_line(target, long_fmt)]
    entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    if not show_all:
        entries = [e for e in entries if not e.name.startswith(".")]
    return [_ls_line(e, long_fmt) for e in entries]


def _ls_line(path: Path, long_fmt: bool) -> str:
    if long_fmt:
        kind = "d" if path.is_dir() else "-"
        size = path.stat().st_size if path.is_file() else 0
        return f"{kind} {size:>8}  {path.name}{'/' if path.is_dir() else ''}"
    return f"{path.name}{'/' if path.is_dir() else ''}"


def _help_text() -> str:
    return (
        "Filesystem:  ls  ll  cd [path]  pwd  cat <file>\n"
        "Cortex:      status  reindex  find-symbol  find-usages  get-metadata\n"
        "             issues  project-context  find-dependencies  skills list|reload\n"
        "             clear  help"
    )


def _ok(output: str, cwd: Path) -> dict:
    return {
        "output": output,
        "stderr": "",
        "cwd": str(cwd),
        "exit_code": 0,
        "ok": True,
    }


def _fail(message: str, cwd: Path) -> dict:
    return {
        "output": "",
        "stderr": message,
        "cwd": str(cwd),
        "exit_code": 1,
        "ok": False,
    }
