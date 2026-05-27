"""Create or refresh .cortex/cortexignore (per-project ignore list).

Single source of truth: when this file exists and has any rules, IgnoreRules
treats it as the policy (DEFAULT_IGNORE is not merged in at runtime). The
body written here is therefore the consolidated default — built from
DEFAULT_IGNORE, every active skill's `default_ignores`, and any
`[watcher].ignore` patterns from `.cortex/cortex.toml`.

This file is never overwritten without explicit user consent.
"""

from __future__ import annotations

import sys
from pathlib import Path

from core.config_paths import CORTEXIGNORE_IN_CORTEX, legacy_cortexignore_path


CORTEXIGNORE_HEADER = """# Cortex ignore — single source of truth for indexing exclusions
#
# Lives in .cortex/cortexignore. While this file exists and has at least one
# non-comment line, Cortex uses ONLY these rules — DEFAULT_IGNORE is not
# merged in at runtime. Delete a line and that path becomes indexable.
# Empty the file (or delete it) to fall back to built-in defaults.
#
# Pattern types:
#   migrations/       directory (and everything under it)
#   **/tests/**       any path segment
#   *.generated.ts    file glob
#   re:^_private/     regex on project-relative path
#
# Built-in hard guardrails (always ignored even if removed from this file):
#   .cortex/    .git/
#
# Saving this file triggers a live diff-reindex when `cortex serve` or
# `cortex start` is running — newly-ignored files are purged, newly-allowed
# files are indexed.
"""


def _section(title: str, lines: list[str]) -> str:
    body = "\n".join(lines)
    return f"\n# ── {title} ─────────────────────────────────────────────────\n{body}\n"


def _collect_skill_ignores(active_skills: list[str] | None) -> dict[str, list[str]]:
    """Import enabled skill modules and pull their `default_ignores` attribute.

    Best-effort: a skill that fails to import (missing optional dep, etc.) is
    silently skipped — we never want this to break `cortex init`.
    """
    if not active_skills:
        return {}

    # Make sure the skills package is reachable.
    repo_root = Path(__file__).resolve().parents[2]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    out: dict[str, list[str]] = {}
    for name in active_skills:
        try:
            module = __import__(f"skills.{name}.skill", fromlist=["*"])
        except Exception:
            continue
        # Look for the first class with a non-empty `default_ignores` attribute.
        for attr in vars(module).values():
            patterns = getattr(attr, "default_ignores", None)
            if isinstance(patterns, list) and patterns:
                out[name] = list(patterns)
                break
    return out


def build_cortexignore_body(
    *,
    toml_patterns: list[str] | None = None,
    active_skills: list[str] | None = None,
) -> str:
    """Render the full consolidated cortexignore body."""
    from .ignore_rules import DEFAULT_IGNORE

    seen: set[str] = set()
    parts = [CORTEXIGNORE_HEADER]

    def _add_section(title: str, patterns: list[str]) -> None:
        deduped: list[str] = []
        for p in patterns:
            p = p.strip()
            if not p or p in seen:
                continue
            seen.add(p)
            deduped.append(p)
        if deduped:
            parts.append(_section(title, deduped))

    _add_section("Core defaults", list(DEFAULT_IGNORE))

    skill_ignores = _collect_skill_ignores(active_skills)
    for name in sorted(skill_ignores):
        _add_section(f"Skill: {name}", skill_ignores[name])

    if toml_patterns:
        _add_section("From cortex.toml [watcher] ignore", list(toml_patterns))

    parts.append(
        "\n# ── Your project paths ──────────────────────────────────────\n"
        "# Add custom ignores below. Lines you DELETE above will be re-indexed\n"
        "# on next save (or run `cortex reindex`).\n"
    )
    return "".join(parts)


def _prompt_overwrite(path: Path) -> bool:
    """Ask the user before overwriting. Default = No. Non-interactive = No."""
    if not sys.stdin.isatty():
        return False
    try:
        ans = input(
            f"{path} already exists. Overwrite with consolidated defaults? [y/N] "
        ).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return ans in ("y", "yes")


def ensure_cortexignore(
    project_root: Path,
    *,
    toml_patterns: list[str] | None = None,
    active_skills: list[str] | None = None,
    overwrite: bool | None = None,
) -> bool:
    """Ensure .cortex/cortexignore exists.

    - Missing → write the consolidated body.
    - Present + `overwrite is True` → overwrite without asking.
    - Present + `overwrite is None` → prompt the user (default No).
    - Present + `overwrite is False` → leave untouched.
    - Legacy `./.cortexignore` is migrated on first create.

    Returns True when the file was written or rewritten.
    """
    root = Path(project_root).resolve()
    path = root / CORTEXIGNORE_IN_CORTEX

    if path.exists():
        if overwrite is True or (overwrite is None and _prompt_overwrite(path)):
            body = build_cortexignore_body(
                toml_patterns=toml_patterns,
                active_skills=active_skills,
            )
            path.write_text(body, encoding="utf-8")
            return True
        return False

    path.parent.mkdir(parents=True, exist_ok=True)
    legacy = legacy_cortexignore_path(root)
    if legacy.is_file():
        path.write_text(legacy.read_text(encoding="utf-8"), encoding="utf-8")
        return True

    body = build_cortexignore_body(
        toml_patterns=toml_patterns,
        active_skills=active_skills,
    )
    path.write_text(body, encoding="utf-8")
    return True
