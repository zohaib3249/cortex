"""Rebuild agent rule files from skills/<name>/prompts/*.md."""

from __future__ import annotations

import re
from pathlib import Path

from .installer import (
    BEGIN,
    END,
    _load_rules_body,
    _templates_dir,
    _upsert_marked_block,
    load_state,
    save_state,
)
from .registry import AGENTS, AgentIntegration

SKILLS_BEGIN = "<!-- cortex:begin active-skills -->"
SKILLS_END = "<!-- cortex:end active-skills -->"
SKILL_RULE_PREFIX = "cortex-skill-"
_TOOL_NAME_RE = re.compile(r'name="([^"]+)"')


def _package_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def skills_root(project_root: Path) -> Path:
    """Project skills/ first, then the Cortex package skills/ (pip install)."""
    local = project_root.resolve() / "skills"
    if local.is_dir():
        return local
    return _package_root() / "skills"


def read_active_skills(project_root: Path) -> list[str]:
    from core.config_paths import read_active_skills as _read

    return _read(project_root)


def detect_agent_ids(project_root: Path) -> list[str]:
    """Agents from integrations.json plus heuristics (.cursor, .mcp.json, …)."""
    project_root = project_root.resolve()
    found: set[str] = set(load_state(project_root).get("agents", {}))
    probes: list[tuple[str, list[Path]]] = [
        ("cursor", [
            project_root / ".cursor/mcp.json",
            project_root / ".cursor/rules/cortex.mdc",
        ]),
        ("claude", [
            project_root / ".mcp.json",
            project_root / ".claude/rules/cortex.md",
        ]),
        ("continue", [
            project_root / ".continue/mcp.json",
            project_root / ".continue/rules/cortex.md",
        ]),
        ("cline", [project_root / ".clinerules"]),
    ]
    for agent_id, paths in probes:
        if any(p.exists() for p in paths):
            found.add(agent_id)
    return sorted(found)


def list_prompt_files(project_root: Path, skill_name: str) -> list[Path]:
    prompts_dir = skills_root(project_root) / skill_name / "prompts"
    if not prompts_dir.is_dir():
        return []
    return sorted(prompts_dir.glob("*.md"))


def _rules_dir(agent: AgentIntegration) -> Path | None:
    if agent.rules_file is None or agent.rules_kind == "append_clinerules":
        return None
    return agent.rules_file.parent


def _skill_rule_ext(agent: AgentIntegration) -> str:
    return ".mdc" if agent.rules_kind == "mdc" else ".md"


def _skill_rule_rel(agent: AgentIntegration, skill: str, prompt_stem: str) -> str:
    rules_dir = _rules_dir(agent)
    assert rules_dir is not None
    name = f"{SKILL_RULE_PREFIX}{skill}-{prompt_stem}{_skill_rule_ext(agent)}"
    return str(rules_dir / name)


def _discover_tool_names(project_root: Path, skill_name: str) -> list[str]:
    tools_dir = skills_root(project_root) / skill_name / "tools"
    if not tools_dir.is_dir():
        return []
    names: list[str] = []
    for py in sorted(tools_dir.glob("*_tools.py")):
        try:
            text = py.read_text(encoding="utf-8")
        except OSError:
            continue
        names.extend(_TOOL_NAME_RE.findall(text))
    return sorted(set(names))


def _read_prompt_file(md_path: Path) -> tuple[str, str] | None:
    try:
        text = md_path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not text:
        return None
    return md_path.stem, text


def _mdc_from_prompt(skill: str, stem: str, body: str, tools: list[str]) -> str:
    title = stem.replace("_", " ").strip() or skill
    lines = [
        "---",
        f"description: Cortex {skill} — {title}",
        "alwaysApply: true",
        "---",
        "",
        f"<!-- Source: skills/{skill}/prompts/{stem}.md -->",
        "",
    ]
    if tools:
        lines.append(
            "<!-- MCP tools: " + ", ".join(tools) + " -->"
        )
        lines.append("")
    lines.append(body.rstrip())
    lines.append("")
    return "\n".join(lines)


def _markdown_from_prompt(skill: str, stem: str, body: str, tools: list[str]) -> str:
    title = stem.replace("_", " ").strip() or skill
    lines = [
        f"<!-- Source: skills/{skill}/prompts/{stem}.md -->",
        "",
        f"# Cortex {skill} — {title}",
        "",
    ]
    if tools:
        lines.append("**MCP tools:** " + ", ".join(f"`{t}`" for t in tools))
        lines.append("")
    lines.append(body.rstrip())
    lines.append("")
    return "\n".join(lines)


def build_skills_index_section(active: list[str], rule_files: list[str]) -> str:
    if not active:
        return (
            f"{SKILLS_BEGIN}\n"
            "## Active Cortex skills\n\n"
            "_No skills enabled._ Use `cortex skills add <name>` "
            "(then `cortex restart` for MCP tools).\n"
            f"{SKILLS_END}"
        )

    lines = [
        SKILLS_BEGIN,
        "## Active Cortex skills",
        "",
        "Synced from `skills/<name>/prompts/*.md` → separate rule files below.",
        "",
        "**Enabled:** " + ", ".join(f"`{s}`" for s in active),
        "",
        "Run `cortex restart` after changing skills so MCP tools reload in the daemon.",
        "",
        "### Prompt rule files",
        "",
    ]
    if rule_files:
        for rel in sorted(rule_files):
            lines.append(f"- `{rel}`")
    else:
        lines.append(
            "_No `.md` files under `skills/<active-skill>/prompts/` — "
            "check skill name in `cortex.toml`._"
        )
    lines.append("")
    lines.append(SKILLS_END)
    return "\n".join(lines)


def build_rules_body(
    project_root: Path,
    *,
    active: list[str] | None = None,
    skill_rule_rels: list[str] | None = None,
    embed_skill_content: bool = False,
) -> str:
    base = _load_rules_body().rstrip()
    base = re.sub(r"\n?<!-- cortex:generated -->\s*$", "", base)

    if active is None:
        active = read_active_skills(project_root)
    if skill_rule_rels is None:
        skill_rule_rels = []

    if embed_skill_content:
        skills_block = _build_embedded_skills_section(project_root, active)
    else:
        skills_block = build_skills_index_section(active, skill_rule_rels)

    skills_pattern = re.compile(
        re.escape(SKILLS_BEGIN) + r".*?" + re.escape(SKILLS_END),
        re.DOTALL,
    )
    if skills_pattern.search(base):
        base = skills_pattern.sub(skills_block, base)
    else:
        base = base + "\n\n" + skills_block
    return base + "\n"


def _build_embedded_skills_section(project_root: Path, active: list[str]) -> str:
    if not active:
        return build_skills_index_section(active, [])

    parts = [
        SKILLS_BEGIN,
        "## Active Cortex skills",
        "",
        "**Enabled:** " + ", ".join(f"`{s}`" for s in active),
        "",
    ]
    for skill in active:
        tools = _discover_tool_names(project_root, skill)
        parts.append(f"### {skill}")
        if tools:
            parts.append("")
            parts.append("**MCP tools:** " + ", ".join(f"`{t}`" for t in tools))
        for md_path in list_prompt_files(project_root, skill):
            parsed = _read_prompt_file(md_path)
            if not parsed:
                continue
            stem, text = parsed
            parts.append("")
            parts.append(f"#### {skill} — {stem}")
            parts.append("")
            parts.append(text)
        parts.append("")
    parts.append(SKILLS_END)
    return "\n".join(parts)


def build_full_rules_block(
    agent: AgentIntegration,
    project_root: Path,
    *,
    skill_rule_rels: list[str] | None = None,
    embed_skill_content: bool = False,
) -> str:
    body = build_rules_body(
        project_root,
        skill_rule_rels=skill_rule_rels,
        embed_skill_content=embed_skill_content,
    )
    if agent.rules_kind == "mdc":
        prefix = (_templates_dir() / "cursor_rules.mdc").read_text(encoding="utf-8")
        if BEGIN in prefix:
            return prefix + body + "\n"
        return f"{BEGIN}\n{body}\n{END}\n"
    return f"{BEGIN}\n{body}\n{END}\n"


def _write_skill_rule_files(
    project_root: Path,
    agent: AgentIntegration,
    active: list[str],
) -> list[str]:
    rules_dir = _rules_dir(agent)
    if rules_dir is None:
        return []

    project_root = project_root.resolve()
    abs_dir = project_root / rules_dir
    abs_dir.mkdir(parents=True, exist_ok=True)

    written: list[str] = []
    expected_names: set[str] = set()
    root = skills_root(project_root)

    for skill in active:
        tools = _discover_tool_names(project_root, skill)
        prompt_paths = list_prompt_files(project_root, skill)
        if not prompt_paths:
            rel = _skill_rule_rel(agent, skill, "missing-prompts")
            expected_names.add(Path(rel).name)
            msg = (
                f"No files in `{root / skill / 'prompts'}/`. "
                f"Add `.md` prompts there or check `cortex skills list`."
            )
            content = (
                _mdc_from_prompt(skill, "missing-prompts", msg, tools)
                if agent.rules_kind == "mdc"
                else _markdown_from_prompt(skill, "missing-prompts", msg, tools)
            )
            (project_root / rel).write_text(content, encoding="utf-8")
            written.append(rel)
            continue

        for md_path in prompt_paths:
            parsed = _read_prompt_file(md_path)
            if not parsed:
                continue
            stem, text = parsed
            rel = _skill_rule_rel(agent, skill, stem)
            expected_names.add(Path(rel).name)
            if agent.rules_kind == "mdc":
                content = _mdc_from_prompt(skill, stem, text, tools)
            else:
                content = _markdown_from_prompt(skill, stem, text, tools)
            (project_root / rel).write_text(content, encoding="utf-8")
            written.append(rel)

    ext = _skill_rule_ext(agent)
    for path in abs_dir.glob(f"{SKILL_RULE_PREFIX}*{ext}"):
        if path.name not in expected_names:
            path.unlink(missing_ok=True)

    return written


def _ensure_agent_state(project_root: Path, agent_id: str, files: list[str]) -> None:
    from datetime import datetime, timezone

    state = load_state(project_root)
    agents = state.setdefault("agents", {})
    entry = agents.setdefault(agent_id, {})
    if "installed_at" not in entry:
        entry["installed_at"] = datetime.now(timezone.utc).isoformat()
    agent = AGENTS[agent_id]
    keep: list[str] = []
    for rel in entry.get("files", []):
        if agent.mcp_file and rel == str(agent.mcp_file):
            keep.append(rel)
        elif rel.endswith("mcp.json"):
            keep.append(rel)
    entry["files"] = list(dict.fromkeys(keep + files))
    save_state(project_root, state)


def sync_rules_for_agent(project_root: Path, agent_id: str) -> list[str]:
    agent_id = agent_id.lower().strip()
    agent = AGENTS.get(agent_id)
    if agent is None or agent.rules_file is None:
        return []

    project_root = project_root.resolve()
    active = read_active_skills(project_root)
    written: list[str] = []

    if agent.rules_kind == "append_clinerules":
        block = build_full_rules_block(
            agent, project_root, embed_skill_content=True,
        )
        path = project_root / agent.rules_file
        if path.exists():
            text = path.read_text(encoding="utf-8")
            path.write_text(_upsert_marked_block(text, block), encoding="utf-8")
        else:
            path.write_text(block, encoding="utf-8")
        written.append(str(agent.rules_file))
    else:
        skill_files = _write_skill_rule_files(project_root, agent, active)
        main_rel = str(agent.rules_file)
        block = build_full_rules_block(
            agent, project_root, skill_rule_rels=skill_files,
        )
        main_path = project_root / agent.rules_file
        main_path.parent.mkdir(parents=True, exist_ok=True)
        main_path.write_text(block, encoding="utf-8")
        written = [main_rel, *skill_files]

    _ensure_agent_state(project_root, agent_id, written)
    return written


def remove_managed_skill_rules(project_root: Path, agent_id: str) -> list[str]:
    agent = AGENTS.get(agent_id)
    if agent is None:
        return []
    rules_dir = _rules_dir(agent)
    if rules_dir is None:
        return []
    removed: list[str] = []
    abs_dir = project_root / rules_dir
    if not abs_dir.is_dir():
        return removed
    ext = _skill_rule_ext(agent)
    for path in abs_dir.glob(f"{SKILL_RULE_PREFIX}*{ext}"):
        rel = str(path.relative_to(project_root))
        path.unlink(missing_ok=True)
        removed.append(rel)
    return removed


def sync_installed_agent_rules(project_root: Path) -> list[tuple[str, list[str]]]:
    """Refresh rules for every detected agent (state file + .cursor / .mcp.json, …)."""
    project_root = project_root.resolve()
    results: list[tuple[str, list[str]]] = []
    for agent_id in detect_agent_ids(project_root):
        files = sync_rules_for_agent(project_root, agent_id)
        if files:
            results.append((agent_id, files))
    return results
