from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AgentIntegration:
    id: str
    display_name: str
    mcp_file: Path | None
    rules_file: Path | None
    rules_kind: str  # mdc | markdown | append_claude_md
    notes: str = ""


AGENTS: dict[str, AgentIntegration] = {
    "cursor": AgentIntegration(
        id="cursor",
        display_name="Cursor",
        mcp_file=Path(".cursor/mcp.json"),
        rules_file=Path(".cursor/rules/cortex.mdc"),
        rules_kind="mdc",
        notes="Reload MCP in Cursor Settings after install. Use Agent mode with Cortex tools enabled.",
    ),
    "claude": AgentIntegration(
        id="claude",
        display_name="Claude Code",
        mcp_file=Path(".mcp.json"),
        rules_file=Path(".claude/rules/cortex.md"),
        rules_kind="markdown",
        notes="Run `cortex start` in this repo. MCP is project-scoped in .mcp.json.",
    ),
    "cline": AgentIntegration(
        id="cline",
        display_name="Cline",
        mcp_file=Path(".vscode/mcp.json"),
        rules_file=Path(".clinerules"),
        rules_kind="append_clinerules",
        notes="Cline reads MCP from .vscode/mcp.json in many setups; adjust if your Cline uses another path.",
    ),
    "continue": AgentIntegration(
        id="continue",
        display_name="Continue",
        mcp_file=Path(".continue/mcp.json"),
        rules_file=Path(".continue/rules/cortex.md"),
        rules_kind="markdown",
        notes="Continue may also use ~/.continue/config.json — copy MCP block from .continue/mcp.json if needed.",
    ),
}


def list_agent_ids() -> list[str]:
    return sorted(AGENTS.keys())
