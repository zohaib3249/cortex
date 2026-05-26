from .installer import (
    install_agent,
    load_state,
    refresh_mcp_for_skill_change,
    remove_agent,
    rewrite_mcp_config_files,
    status_agents,
)
from .registry import AGENTS, list_agent_ids
from .rules_sync import (
    detect_agent_ids,
    list_prompt_files,
    remove_managed_skill_rules,
    sync_installed_agent_rules,
    sync_rules_for_agent,
)

__all__ = [
    "AGENTS",
    "install_agent",
    "list_agent_ids",
    "load_state",
    "remove_agent",
    "status_agents",
    "detect_agent_ids",
    "list_prompt_files",
    "refresh_mcp_for_skill_change",
    "rewrite_mcp_config_files",
    "remove_managed_skill_rules",
    "sync_installed_agent_rules",
    "sync_rules_for_agent",
]
