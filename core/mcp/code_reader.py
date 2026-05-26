"""Read source line ranges for MCP (token-efficient)."""

from __future__ import annotations

from pathlib import Path

from core.mcp.compact import compact_code_block, compact_dict


def resolve_path(repo_path: Path, path: str, storage) -> Path | None:
    candidate = Path(path)
    if candidate.is_absolute() and candidate.is_file():
        return candidate.resolve()
    joined = (repo_path / path).resolve()
    if joined.is_file():
        return joined
    meta = storage.symbols.get_file_metadata(path)
    if meta and meta.get("path"):
        p = Path(meta["path"])
        if p.is_file():
            return p.resolve()
    for fp in storage.symbols.all_file_paths():
        if fp.endswith(path) or fp == path:
            p = Path(fp)
            if p.is_file():
                return p.resolve()
    return None


def resolve_symbol_range(meta: dict, symbol: str) -> tuple[int, int] | None:
    for fn in meta.get("functions", []):
        if fn.get("name") == symbol:
            return fn.get("line_start"), fn.get("line_end")
    for cls in meta.get("classes", []):
        if cls.get("name") == symbol:
            return cls.get("line_start"), cls.get("line_end")
        for method in cls.get("methods", []):
            if method.get("name") == symbol:
                return method.get("line_start"), method.get("line_end")
    return None


def read_code_range(
    storage,
    repo_path: Path,
    *,
    path: str,
    symbol: str | None = None,
    line_start: int | None = None,
    line_end: int | None = None,
    include_code: bool = True,
    context_lines: int = 0,
) -> dict:
    resolved = resolve_path(repo_path, path, storage)
    if resolved is None:
        return {"error": "file not found", "path": path}

    meta = storage.symbols.get_file_metadata(str(resolved)) or storage.symbols.get_file_metadata(path)
    ls, le = line_start, line_end

    if symbol and meta:
        found = resolve_symbol_range(meta, symbol)
        if found and found[0]:
            ls, le = found
        else:
            matches = storage.symbols.find_symbol(symbol, str(resolved))
            if matches:
                m = matches[0]
                ls, le = m.get("line_start"), m.get("line_end")

    if not ls or not le:
        return {
            "error": "line range required",
            "path": str(resolved),
            "hint": "Pass symbol= or line_start= and line_end= (from get_file_metadata)",
        }

    ls = max(1, int(ls) - context_lines)
    le = int(le)
    if le < ls:
        le = ls

    try:
        rel = str(resolved.relative_to(repo_path.resolve()))
    except ValueError:
        rel = str(resolved)

    out: dict = {
        "path": rel,
        "abs_path": str(resolved),
        "line_start": ls,
        "line_end": le,
    }
    if symbol:
        out["symbol"] = symbol

    if include_code:
        text = resolved.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        slice_lines = lines[ls - 1 : le]
        out["code"] = compact_code_block("\n".join(slice_lines))
        out["lines"] = len(slice_lines)

    return compact_dict(out) or out
