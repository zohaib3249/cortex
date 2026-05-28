"""MCP tools for the Redundancy Engine.

Two composite tools — both built ENTIRELY from existing primitives:
  - check_impact: 1 call replaces 4 (find_symbol_usages + trace_symbol_calls
    + find_dependencies + get_graph_neighbors)
  - get_pattern: reads a small static manifest + queries the live symbol
    index for 3 real examples of the pattern in THIS repo

Gated by `[redundancy] enabled = true` (the default). When the toml flag
is flipped off, register_redundancy_tools() is a no-op so `tools/list`
shrinks back to the baseline.

The plan explicitly rejects:
  - verify_signature (find_symbol already returns the signature)
  - pre_write_check  (conflates 3 separate gates already in AGENT_RULES)
  - get_placement    (get_folder_summary + find_dependencies cover it)
  - get_architecture_map (get_architecture_summary covers it)
  - get_hidden_couplings (circular_detector covers it; co-change is Phase 4)
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from .tool_registry import ToolDefinition, ToolRegistry

logger = logging.getLogger(__name__)

_PATTERNS_PATH = Path(__file__).parent.parent / "clusters" / "patterns.json"
_PER_LIST_CAP = 30  # how many rows we keep in each impact list


def register_redundancy_tools(
    registry: ToolRegistry,
    storage,
    graph_engine=None,
    config=None,
) -> None:
    """Register check_impact + get_pattern when [redundancy] enabled = true.

    Pass `config` to enable the flag check. If `config` is None we assume
    enabled (matches the plan: ON by default, flag is emergency disable)."""
    enabled = True
    if config is not None:
        red_cfg = getattr(config, "redundancy", None)
        if red_cfg is not None:
            enabled = bool(getattr(red_cfg, "enabled", True))
    if not enabled:
        logger.info("[redundancy] enabled = false — skipping tool registration")
        return

    registry.register_many([
        ToolDefinition(
            name="check_impact",
            description=(
                "Composite blast-radius report for one symbol. Replaces 4 tool "
                "calls with 1: direct callers, indirect call chain, the symbol's "
                "imports + reverse imports, and 1-hop graph neighbors. Use BEFORE "
                "modifying any existing symbol."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Symbol name"},
                    "file": {"type": "string", "description": "Optional file path filter"},
                    "depth": {"type": "integer", "default": 3},
                },
                "required": ["symbol"],
            },
            handler=lambda symbol, file=None, depth=3: _check_impact(
                storage, graph_engine, symbol, file, int(depth)
            ),
        ),
        ToolDefinition(
            name="get_pattern",
            description=(
                "Return the established pattern for a kind of code in THIS "
                "repo: fingerprint + 3 real examples (computed live from the "
                "symbol index, not training data). Use BEFORE writing a new "
                "class / module so you match the codebase's conventions."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "pattern_name": {
                        "type": "string",
                        "description": (
                            "viewset_layer | service_layer | celery_task | "
                            "next_app_route | dependency_injection"
                        ),
                    },
                },
                "required": ["pattern_name"],
            },
            handler=lambda pattern_name: _get_pattern(storage, pattern_name),
        ),
    ])


# ── check_impact ───────────────────────────────────────────────────────


def _check_impact(storage, graph_engine, symbol: str, file: str | None, depth: int) -> dict:
    """Compose existing tools into one trimmed payload."""
    out: dict = {"symbol": symbol}

    symbols = getattr(storage, "symbols", None)
    if symbols is None:
        out["error"] = "symbol index unavailable"
        return out

    # 1. Signature (find_symbol)
    try:
        matches = symbols.find_symbol(symbol, file) or []
        if matches:
            first = matches[0] if isinstance(matches, list) else matches
            out["signature"] = _signature_from_metadata(first)
            out["defined_at"] = {
                "file": first.get("file"),
                "line": first.get("line_start") or first.get("line"),
            }
        else:
            out["signature"] = None
            out["defined_at"] = None
    except Exception as e:
        logger.debug("find_symbol(%s) failed: %s", symbol, e)
        out["signature"] = None

    # 2. Direct callers + indirect call chain (find_usages)
    try:
        usages = symbols.find_usages(symbol) or []
    except Exception as e:
        logger.debug("find_usages(%s) failed: %s", symbol, e)
        usages = []
    direct, indirect = _split_callers(usages, depth)
    out["direct_callers"] = direct[:_PER_LIST_CAP]
    out["indirect_callers"] = indirect[:_PER_LIST_CAP]

    # 3. Import edges (find_dependencies on the defining file)
    out["imports_from"] = []
    out["imported_by"] = []
    if out.get("defined_at") and out["defined_at"].get("file"):
        deps = _find_file_dependencies(symbols, out["defined_at"]["file"])
        out["imports_from"] = (deps.get("imports") or [])[:_PER_LIST_CAP]
        out["imported_by"] = (deps.get("dependents") or [])[:_PER_LIST_CAP]

    # 4. Graph neighbors (one hop from the symbol's exec: node)
    out["graph_neighbors"] = []
    if graph_engine is not None and out.get("defined_at") and out["defined_at"].get("file"):
        try:
            node_id = f"exec:{out['defined_at']['file']}:{symbol}"
            result = graph_engine._storage.neighbors(node_id, depth=1, direction="both")
            seen: set[str] = set()
            for node in result.nodes:
                if node.id == node_id or node.id in seen:
                    continue
                seen.add(node.id)
                out["graph_neighbors"].append({
                    "id": node.id,
                    "label": node.label,
                    "type": node.type.value if hasattr(node.type, "value") else node.type,
                    "file": node.file,
                })
                if len(out["graph_neighbors"]) >= _PER_LIST_CAP:
                    break
        except Exception as e:
            logger.debug("graph neighbors for %s failed: %s", symbol, e)

    out["risk_level"] = _risk_label(out)
    return out


def _signature_from_metadata(meta: dict) -> str | None:
    """Best-effort one-line signature."""
    name = meta.get("name")
    args = meta.get("arguments")
    returns = meta.get("returns")
    if not name:
        return None
    arg_str = ""
    if isinstance(args, list) and args:
        formatted = []
        for a in args:
            if isinstance(a, dict):
                an = a.get("name", "")
                at = a.get("type")
                formatted.append(f"{an}: {at}" if at else an)
            else:
                formatted.append(str(a))
        arg_str = ", ".join(formatted)
    sig = f"{name}({arg_str})"
    if returns:
        sig += f" -> {returns}"
    return sig


def _split_callers(usages: list[dict], depth: int) -> tuple[list[dict], list[dict]]:
    """Heuristic: rows whose `kind` is 'call' are direct, 'import' are
    indirect. We keep both lists capped to PER_LIST_CAP elsewhere."""
    direct, indirect = [], []
    for row in usages:
        kind = (row.get("kind") or "").lower()
        bucket = direct if kind in ("call", "use") else indirect
        bucket.append({
            "file": row.get("from_file"),
            "symbol": row.get("from_symbol"),
            "line": row.get("line"),
            "kind": row.get("kind"),
        })
    # depth currently informs only the cap of the indirect list (kept short)
    return direct, indirect[: depth * _PER_LIST_CAP]


def _find_file_dependencies(symbols, file_path: str) -> dict:
    """Read the metadata.imports + reverse refs tables to surface the
    file-level dependency edges. We don't import a separate module here —
    we just go straight to the SqliteAdapter that symbols sits on."""
    try:
        db = symbols._db
    except AttributeError:
        return {}

    out = {"imports": [], "dependents": []}
    try:
        rows = db.execute(
            "SELECT i.source_module, i.name FROM imports i"
            " JOIN files f ON f.id = i.file_id WHERE f.path = ?",
            (file_path,),
        ).fetchall()
        out["imports"] = [{"module": r["source_module"], "name": r["name"]} for r in rows]
    except Exception as e:
        logger.debug("imports query failed for %s: %s", file_path, e)
    try:
        rows = db.execute(
            "SELECT DISTINCT from_file FROM refs WHERE to_file = ?",
            (file_path,),
        ).fetchall()
        out["dependents"] = [{"file": r["from_file"]} for r in rows]
    except Exception as e:
        logger.debug("dependents query failed for %s: %s", file_path, e)
    return out


def _risk_label(payload: dict) -> str:
    """Coarse HIGH/MEDIUM/LOW based on caller count."""
    total = (
        len(payload.get("direct_callers") or []) +
        len(payload.get("indirect_callers") or []) +
        len(payload.get("imported_by") or [])
    )
    if total >= 10:
        return "HIGH"
    if total >= 3:
        return "MEDIUM"
    return "LOW"


# ── get_pattern ────────────────────────────────────────────────────────


def _get_pattern(storage, pattern_name: str) -> dict:
    try:
        manifest = json.loads(_PATTERNS_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        return {"error": f"patterns manifest unavailable: {e}"}
    spec = manifest.get(pattern_name)
    if spec is None:
        return {
            "error": f"unknown pattern '{pattern_name}'",
            "available": sorted(manifest.keys()),
        }

    # Find 3 real examples using deep_search (existing tool).
    examples: list[dict] = []
    symbols = getattr(storage, "symbols", None)
    if symbols is not None and hasattr(symbols, "deep_search"):
        search_args = dict(spec.get("search") or {})
        # deep_search takes per_page, page — we cap at 3.
        search_args.setdefault("per_page", 3)
        search_args.setdefault("page", 1)
        try:
            result = symbols.deep_search(**search_args)
            if isinstance(result, dict):
                examples = (result.get("results") or [])[:3]
            elif isinstance(result, list):
                examples = result[:3]
        except Exception as e:
            logger.debug("deep_search for %s failed: %s", pattern_name, e)

    return {
        "pattern": pattern_name,
        "framework": spec.get("framework"),
        "description": spec.get("description"),
        "fingerprint": {
            k: v for k, v in spec.items()
            if k not in ("description", "framework", "search")
        },
        "real_examples": examples,
        "guidance": (
            "Follow this exact pattern when adding new code of this kind. "
            "Extend an existing example rather than creating a parallel module."
        ),
    }
