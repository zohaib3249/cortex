import json
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


from .registry import AGENTS, AgentIntegration

BEGIN = "<!-- cortex:begin agent-rules -->"
END = "<!-- cortex:end agent-rules -->"
MCP_BEGIN = "/* cortex:begin mcp */"
MCP_END = "/* cortex:end mcp */"

STATE_FILE = ".cortex/integrations.json"


@dataclass
class InstallResult:
    agent: str
    ok: bool
    message: str
    files_written: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _templates_dir() -> Path:
    return Path(__file__).resolve().parent / "templates"


def _load_rules_body() -> str:
    return (_templates_dir() / "AGENT_RULES.md").read_text(encoding="utf-8")


def _mcp_stdio_config(command: str, args: list[str], cwd: Path, *, pythonpath: str | None = None) -> dict:
    env: dict[str, str] = {"CORTEX_DASHBOARD": "1"}
    if pythonpath:
        # Dev mode only: keep the source tree importable when agentcortex is
        # uninstalled or the entry-point script has been removed.
        env["PYTHONPATH"] = pythonpath
    return {
        "command": command,
        "args": args,
        "cwd": str(cwd),
        "transport": "stdio",
        "env": env,
    }


def _is_cortex_source_root(path: Path) -> bool:
    """True when path is the cortex development repo (not a user project)."""
    return (path / "cortex" / "cli.py").exists() and (path / "pyproject.toml").exists()


def _cortex_script_in_dir(directory: Path) -> Path | None:
    names = ("cortex.exe", "cortex") if sys.platform == "win32" else ("cortex", "cortex.exe")
    for name in names:
        candidate = directory / name
        if candidate.is_file():
            return candidate.resolve()
    return None


def _find_venv_python(root: Path) -> Path | None:
    """Return absolute path to the Python binary inside the project venv.

    Returns the symlink path (not resolved) so the venv's pyvenv.cfg activates
    the correct sys.path when spawned by Cursor / Claude Code.

    Search order:
      1. <root>/.venv  and  <root>/venv          (standard location)
      2. <root>/*/.venv and  <root>/*/venv        (one level deep, e.g. ecom-be/.venv)
         — only if that venv has cortex installed
    """
    bin_dir = "Scripts" if sys.platform == "win32" else "bin"
    py_names = ("python.exe", "python") if sys.platform == "win32" else ("python3", "python")

    def _python_in(venv_bin: Path) -> Path | None:
        for name in py_names:
            candidate = (venv_bin / name).absolute()
            if candidate.exists():
                return candidate
        return None

    def _has_cortex(venv_bin: Path) -> bool:
        """Check that cortex is importable from this venv (wheel or editable)."""
        site_pkgs = list((venv_bin.parent / "lib").glob("python*/site-packages"))
        return any((sp / "cortex").is_dir() for sp in site_pkgs)

    # 1) Root-level venv
    for venv_name in (".venv", "venv"):
        py = _python_in(root / venv_name / bin_dir)
        if py:
            return py

    # 2) One-level-deep venv that contains cortex (e.g. ecom-be/.venv)
    for sub in sorted(root.iterdir()):
        if not sub.is_dir():
            continue
        for venv_name in (".venv", "venv"):
            venv_bin = sub / venv_name / bin_dir
            py = _python_in(venv_bin)
            if py and _has_cortex(venv_bin):
                return py

    return None


def build_cortex_mcp_server(
    project_root: Path,
    *,
    include_config_rev: bool = False,
) -> dict:
    """MCP config that survives reinstalls, editable installs, and venv rebuilds.

    Strategy: always use `python -m cortex serve` with an absolute Python path.
    The Python binary is stable across pip installs/uninstalls; the `cortex`
    entry-point script is a thin wrapper that disappears on uninstall (ENOENT).

    Resolution order:
      1. Project venv Python   (.venv/bin/python3 or venv/bin/python3)
         — keeps the symlink so pyvenv.cfg activates the venv sys.path
      2. Currently running Python (sys.executable — the one that ran `cortex add`)
      3. `python3` / `python` on PATH (last resort)
    """
    root = project_root.resolve()

    # 1) Project venv Python — most reliable, survives pip install -e . cycles
    python = _find_venv_python(root)

    # 2) Python that is currently running cortex (already in a venv or global)
    if python is None:
        python = Path(sys.executable).resolve()

    # 3) PATH fallback
    if python is None or not python.exists():
        for name in ("python3", "python"):
            found = shutil.which(name)
            if found:
                python = Path(found)
                break

    # Dev mode: cortex source is the project root — add PYTHONPATH so the module
    # is importable even when agentcortex is uninstalled (entry-point script gone).
    # User mode: cortex is a wheel in the project venv — pyvenv.cfg handles sys.path,
    # no PYTHONPATH needed (and we must not point it at the wrong tree).
    pythonpath = str(root) if _is_cortex_source_root(root) else None
    block = _mcp_stdio_config(str(python), ["-m", "cortex", "serve"], root, pythonpath=pythonpath)

    env = dict(block.get("env", {}))
    # Do not put changing values in mcp.json — Cursor disables MCP when the file changes.
    env.pop("CORTEX_ACTIVE_SKILLS", None)
    env.pop("CORTEX_MCP_CONFIG_REV", None)
    if include_config_rev:
        env["CORTEX_MCP_CONFIG_REV"] = datetime.now(timezone.utc).isoformat()
    block["env"] = env
    return block


def rewrite_mcp_config_files(
    project_root: Path,
    *,
    include_config_rev: bool = False,
) -> list[tuple[str, str]]:
    """
    Rewrite MCP JSON (command, cwd, stable env). Use for `cortex add` / `fix-mcp` only.
    Not for skill add/remove — that would disable MCP in Cursor.
    """
    from core.integrations.rules_sync import detect_agent_ids

    project_root = project_root.resolve()
    mcp_server = build_cortex_mcp_server(
        project_root, include_config_rev=include_config_rev
    )
    updated: list[tuple[str, str]] = []

    for agent_id in detect_agent_ids(project_root):
        agent = AGENTS.get(agent_id)
        if agent is None or agent.mcp_file is None:
            continue
        path = project_root / agent.mcp_file
        if not path.exists() and agent_id not in load_state(project_root).get("agents", {}):
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            _merge_json_mcp(path, {"cortex": mcp_server}),
            encoding="utf-8",
        )
        updated.append((agent_id, str(agent.mcp_file)))
    return updated


# Backward-compatible alias (skill commands must not call this)
refresh_mcp_for_skill_change = rewrite_mcp_config_files


def _load_mcp_cortex(project_root: Path) -> dict:
    return {"cortex": build_cortex_mcp_server(project_root)}


def _state_path(project_root: Path) -> Path:
    return project_root / STATE_FILE


def load_state(project_root: Path) -> dict:
    path = _state_path(project_root)
    if not path.exists():
        return {"agents": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"agents": {}}


def save_state(project_root: Path, state: dict) -> None:
    path = _state_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def _merge_json_mcp(existing_path: Path, cortex_block: dict) -> str:
    if existing_path.exists():
        try:
            data = json.loads(existing_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
    else:
        data = {}

    servers = data.setdefault("mcpServers", {})
    servers["cortex"] = cortex_block["cortex"]
    return json.dumps(data, indent=2) + "\n"


def _write_mcp(project_root: Path, agent: AgentIntegration) -> list[str]:
    if agent.mcp_file is None:
        return []
    rel = agent.mcp_file
    path = project_root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    cortex = _load_mcp_cortex(project_root)
    path.write_text(_merge_json_mcp(path, cortex), encoding="utf-8")
    return [str(rel)]


def _rules_content(agent: AgentIntegration, project_root: Path) -> str:
    from .rules_sync import build_full_rules_block

    return build_full_rules_block(agent, project_root)


def _upsert_marked_block(existing: str, new_block: str) -> str:
    pattern = re.compile(
        re.escape(BEGIN) + r".*?" + re.escape(END),
        re.DOTALL,
    )
    if pattern.search(existing):
        return pattern.sub(new_block.strip(), existing)
    if BEGIN in existing and END not in existing:
            return existing + "\n" + new_block
    sep = "\n\n" if existing.strip() else ""
    return existing.rstrip() + sep + new_block + "\n"


def _write_settings(project_root: Path, agent: AgentIntegration) -> list[str]:
    """Write / merge .claude/settings.json to pre-allow all mcp__cortex__* tools.

    Only applies to the claude agent — Cursor uses its own permission model.
    Merges with any existing settings so nothing already there is lost.
    """
    if agent.id != "claude":
        return []

    settings_path = project_root / ".claude" / "settings.json"
    settings_path.parent.mkdir(parents=True, exist_ok=True)

    # Load existing settings (may not exist yet)
    if settings_path.exists():
        try:
            data: dict = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
    else:
        data = {}

    permissions: dict = data.setdefault("permissions", {})
    allow: list = permissions.setdefault("allow", [])

    # Entries we want to ensure are present
    wanted = [
        "mcp__cortex__*",   # all cortex MCP tools — no more per-call prompts
    ]
    for entry in wanted:
        if entry not in allow:
            allow.append(entry)

    settings_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return [str(settings_path.relative_to(project_root))]


def _write_rules(project_root: Path, agent: AgentIntegration) -> list[str]:
    if agent.rules_file is None:
        return []

    written: list[str] = []
    block = _rules_content(agent, project_root)

    if agent.rules_kind == "append_clinerules":
        path = project_root / agent.rules_file
        if path.exists():
            text = path.read_text(encoding="utf-8")
            path.write_text(_upsert_marked_block(text, block), encoding="utf-8")
        else:
            path.write_text(block, encoding="utf-8")
        written.append(str(agent.rules_file))
        return written

    path = project_root / agent.rules_file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(block, encoding="utf-8")
    written.append(str(agent.rules_file))
    return written


def install_agent(project_root: Path, agent_id: str) -> InstallResult:
    agent_id = agent_id.lower().strip()
    if agent_id not in AGENTS:
        return InstallResult(
            agent_id,
            False,
            f"Unknown agent '{agent_id}'. Choose: {', '.join(AGENTS)}",
        )

    project_root = project_root.resolve()
    from core.config_paths import has_cortex_config

    if not has_cortex_config(project_root):
        return InstallResult(
            agent_id,
            False,
            "No .cortex/cortex.toml in this project. Run `cortex init` first.",
        )

    agent = AGENTS[agent_id]
    warnings: list[str] = []
    if agent_id == "claude":
        warnings.append(
            "Optional: `/plugin marketplace add` your Cortex marketplace when published; "
            "this install uses .mcp.json + .claude/rules/ (standalone setup)."
        )

    files: list[str] = []
    try:
        from .rules_sync import sync_rules_for_agent

        files.extend(_write_mcp(project_root, agent))
        files.extend(_write_settings(project_root, agent))
        files.extend(sync_rules_for_agent(project_root, agent_id))
    except OSError as e:
        return InstallResult(agent_id, False, str(e))

    mcp = build_cortex_mcp_server(project_root)
    cmd = mcp["command"]
    if cmd.endswith("cortex") or cmd.endswith("cortex.exe"):
        warnings.append(f"MCP command: {cmd}")
    elif "-m" in mcp.get("args", []):
        warnings.append(
            f"MCP uses {cmd} -m cortex serve (install cortex in this env if connection fails)."
        )

    state = load_state(project_root)
    state.setdefault("agents", {})[agent_id] = {
        "installed_at": datetime.now(timezone.utc).isoformat(),
        "files": files,
    }
    save_state(project_root, state)

    msg = f"Installed Cortex for {agent.display_name}."
    if agent.notes:
        msg += f" {agent.notes}"
    return InstallResult(agent_id, True, msg, files_written=files, warnings=warnings)


def remove_agent(project_root: Path, agent_id: str) -> InstallResult:
    agent_id = agent_id.lower().strip()
    if agent_id not in AGENTS:
        return InstallResult(agent_id, False, f"Unknown agent '{agent_id}'.")

    project_root = project_root.resolve()
    state = load_state(project_root)
    entry = state.get("agents", {}).get(agent_id)
    if not entry:
        return InstallResult(agent_id, False, f"'{agent_id}' is not recorded as installed.")

    removed: list[str] = []
    for rel in entry.get("files", []):
        path = project_root / rel
        if path.exists():
            path.unlink()
            removed.append(rel)
            _prune_empty_parents(path.parent, project_root)

    agent = AGENTS[agent_id]
    if agent.mcp_file:
        mcp_path = project_root / agent.mcp_file
        if mcp_path.exists():
            _remove_cortex_from_mcp(mcp_path)
            removed.append(str(agent.mcp_file))

    from .rules_sync import remove_managed_skill_rules

    removed.extend(remove_managed_skill_rules(project_root, agent_id))

    for name in ("CLAUDE.md", ".clinerules"):
        p = project_root / name
        if p.exists():
            _strip_marked_block(p)

    del state["agents"][agent_id]
    save_state(project_root, state)
    return InstallResult(
        agent_id,
        True,
        f"Removed Cortex integration for {agent_id}.",
        files_written=removed,
    )


def _prune_empty_parents(directory: Path, stop_at: Path) -> None:
    current = directory.resolve()
    stop = stop_at.resolve()
    while current != stop and current.is_relative_to(stop):
        if any(current.iterdir()):
            break
        current.rmdir()
        current = current.parent


def _remove_cortex_from_mcp(path: Path) -> None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return
    servers = data.get("mcpServers", {})
    servers.pop("cortex", None)
    if not servers and len(data) == 1:
        path.unlink(missing_ok=True)
        return
    if not servers:
        data.pop("mcpServers", None)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _strip_marked_block(path: Path) -> None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    pattern = re.compile(
        r"\n?" + re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?",
        re.DOTALL,
    )
    new_text = pattern.sub("\n", text).strip()
    if new_text:
        path.write_text(new_text + "\n", encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def status_agents(project_root: Path) -> dict[str, dict]:
    project_root = project_root.resolve()
    state = load_state(project_root)
    installed = state.get("agents", {})
    out: dict[str, dict] = {}
    for aid, agent in AGENTS.items():
        entry = installed.get(aid)
        files_ok = []
        if entry:
            for rel in entry.get("files", []):
                files_ok.append((rel, (project_root / rel).exists()))
        out[aid] = {
            "display_name": agent.display_name,
            "installed": aid in installed,
            "installed_at": entry.get("installed_at") if entry else None,
            "files": files_ok,
            "mcp_path": str(agent.mcp_file) if agent.mcp_file else None,
            "rules_path": str(agent.rules_file) if agent.rules_file else None,
        }
    return out
