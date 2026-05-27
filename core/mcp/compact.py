"""Token-minimized encoding for MCP tool responses."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_DOC_KEYS = frozenset({"docstring", "doc", "d"})
_SKIP_KEYS = frozenset({"last_indexed", "decorators", "arguments", "meta"})
_MAX_DOC = 120


def normalize_text(value: str | None, *, max_len: int = _MAX_DOC) -> str | None:
    if not value:
        return None
    text = re.sub(r"\s+", " ", value.strip())
    if len(text) > max_len:
        return text[: max_len - 1] + "…"
    return text or None


def compact_code_block(source: str, *, strip_blank: bool = True) -> str:
    lines = source.splitlines()
    out: list[str] = []
    blank_run = 0
    for line in lines:
        trimmed = line.rstrip()
        if strip_blank and not trimmed:
            blank_run += 1
            if blank_run > 1:
                continue
            out.append("")
            continue
        blank_run = 0
        out.append(trimmed)
    return "\n".join(out).strip("\n")


def _compact_value(value: Any, key: str | None = None) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        if key in _DOC_KEYS:
            return normalize_text(value)
        return value.strip() if key == "code" else value
    if isinstance(value, dict):
        return compact_dict(value)
    if isinstance(value, list):
        return [_compact_value(v) for v in value if v is not None and v != "" and v != [] and v != {}]
    return value


def compact_dict(data: dict | None) -> dict | None:
    if not data:
        return data
    out: dict[str, Any] = {}
    for key, value in data.items():
        if key in _SKIP_KEYS:
            continue
        if value is None or value == "" or value == []:
            continue
        compacted = _compact_value(value, key)
        if compacted is None or compacted == "" or compacted == []:
            continue
        if key in _DOC_KEYS and isinstance(compacted, str):
            out[key] = compacted
        elif key == "methods" and isinstance(compacted, list):
            out[key] = [compact_symbol_row(m) for m in compacted]
        elif key == "classes" and isinstance(compacted, list):
            out[key] = [compact_class_row(c) for c in compacted]
        elif key == "functions" and isinstance(compacted, list):
            out[key] = [compact_symbol_row(f) for f in compacted]
        elif key == "imports" and isinstance(compacted, list):
            out[key] = [
                {
                    "name": i.get("name"),
                    "module": i.get("source_module") or i.get("module"),
                    "line": i.get("line"),
                }
                for i in compacted
                if isinstance(i, dict) and (i.get("name") or i.get("source_module"))
            ]
        else:
            out[key] = compacted
    return out


def compact_symbol_row(row: dict) -> dict:
    if not row:
        return {}
    item: dict[str, Any] = {
        "name": row.get("name"),
        "line_start": row.get("line_start"),
        "line_end": row.get("line_end"),
    }
    if row.get("type"):
        item["type"] = row["type"]
    if row.get("class_name"):
        item["class"] = row["class_name"]
    if row.get("returns"):
        item["returns"] = row["returns"]
    doc = normalize_text(row.get("docstring"))
    if doc:
        item["doc"] = doc
    return {k: v for k, v in item.items() if v is not None}


def compact_class_row(row: dict) -> dict:
    if not row:
        return {}
    item = compact_symbol_row(row)
    methods = row.get("methods") or []
    if methods:
        item["methods"] = [compact_symbol_row(m) for m in methods[:40]]
        if len(methods) > 40:
            item["methods_truncated"] = len(methods)
    return item


def compact_file_metadata(meta: dict | None) -> dict | None:
    if not meta:
        return None
    base = compact_dict(meta)
    if not base:
        return None
    try:
        p = Path(base.get("path", ""))
        base["path"] = str(p)
    except Exception:
        pass
    return base


def mcp_encode(result: Any) -> str:
    """Serialize MCP tool result with no pretty-print and compacted payloads."""
    payload = _compact_value(result)
    return json.dumps(payload, default=str, separators=(",", ":"), ensure_ascii=False)


def build_file_tree(paths: list[str], repo_path: Path, *, max_depth: int = 4) -> dict:
    """Nested folder → file names (no extensions clutter in leaves)."""
    root = repo_path.resolve()
    tree: dict = {}

    def _insert(parts: list[str], depth: int) -> None:
        if not parts or depth > max_depth:
            return
        node = tree
        for i, part in enumerate(parts[:-1]):
            node = node.setdefault(part + "/", {})
        leaf = parts[-1]
        if leaf:
            files = node.setdefault("_files", [])
            if leaf not in files and len(files) < 200:
                files.append(leaf)

    for raw in sorted(paths)[:800]:
        try:
            rel = Path(raw).resolve().relative_to(root)
        except ValueError:
            rel = Path(raw).name
        _insert(list(rel.parts), 0)

    return tree
