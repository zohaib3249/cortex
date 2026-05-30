import asyncio
import contextlib
import logging
import os
import sys
import time
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table

console = Console()

def _setup_logging(level: str, *, bus_level: str | None = None) -> None:
    """Configure root logging.

    - `level` controls the stderr handler (and the root logger filter).
    - `bus_level`, if given, installs a BusLogHandler at that threshold so the
      web dashboard streams logs over WebSocket. Defaults to `level` when None.
      In `cortex serve` we set stderr to WARNING (MCP runs over stdio and must
      stay clean) while passing bus_level="INFO" so the dashboard sees the full
      stream.
    """
    fmt = logging.Formatter(
        fmt="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )
    stderr_level = getattr(logging, level.upper(), logging.INFO)
    resolved_bus_level = getattr(
        logging, (bus_level or level).upper(), logging.INFO
    )

    root = logging.getLogger()
    # Root must allow the lowest of the two levels through; handlers re-filter.
    root.setLevel(min(stderr_level, resolved_bus_level))

    # Remove any previously-attached cortex handlers (idempotent re-config).
    for h in list(root.handlers):
        if getattr(h, "_cortex_handler", False):
            root.removeHandler(h)

    stderr = logging.StreamHandler(stream=sys.stderr)
    stderr.setLevel(stderr_level)
    stderr.setFormatter(fmt)
    stderr._cortex_handler = True  # type: ignore[attr-defined]
    root.addHandler(stderr)

    # Lazy import — event_bus pulls in asyncio bits we don't want at module load.
    from core.http.event_bus import BusLogHandler

    bus = BusLogHandler(level=resolved_bus_level)
    bus.setFormatter(fmt)
    bus._cortex_handler = True  # type: ignore[attr-defined]
    root.addHandler(bus)


def _load_config(config_path: str | None = None):
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from core.daemon.bootstrap import load_config
    p = Path(config_path) if config_path else None
    return load_config(p)


def _ensure_cortexignore(
    project_root: Path,
    *,
    toml_patterns: list[str] | None = None,
    active_skills: list[str] | None = None,
    overwrite: bool | None = False,
) -> None:
    """Wrapper around ensure_cortexignore that handles console messaging.

    `overwrite=False` (default) leaves an existing file alone silently — used
    by `start` / `serve` which run on every boot.
    `overwrite=None` (interactive) prompts the user with default = No — used
    by `init`.
    `overwrite=True` skips the prompt (e.g. `init --force-cortexignore`).
    """
    from core.config_paths import cortexignore_path
    from core.watcher.cortexignore_setup import ensure_cortexignore

    path = cortexignore_path(project_root)
    existed = path.exists()
    wrote = ensure_cortexignore(
        project_root,
        toml_patterns=toml_patterns,
        active_skills=active_skills,
        overwrite=overwrite,
    )
    if wrote and not existed:
        console.print(f"[green]created[/green] {path} — edit to exclude paths from indexing")
    elif wrote:
        console.print(f"[green]refreshed[/green] {path} — consolidated defaults written")
    elif not path.exists():
        console.print(f"[yellow]could not create {path}[/yellow]")


@click.group(invoke_without_command=True)
@click.pass_context
def main(ctx):
    """Cortex — Semantic infrastructure for AI coding agents."""
    if ctx.invoked_subcommand is None:
        if len(sys.argv) > 1:
            return
        from cortex.shell import run_shell

        run_shell()
        ctx.exit()


@main.command("shell")
@click.option("--config", default=None, help="Path to cortex.toml")
def shell_cmd(config):
    """Interactive shell (filesystem + cortex commands). Same as running ``cortex`` alone."""
    from cortex.shell import run_shell

    run_shell(config)


@main.command()
@click.option("--config", default=None, help="Path to cortex.toml (default: .cortex/cortex.toml)")
def start(config):
    """Start the Cortex daemon."""
    cfg = _load_config(config)
    _ensure_cortexignore(
        cfg.project_root,
        toml_patterns=cfg.watcher.ignore,
        active_skills=cfg.skills,
        overwrite=False,
    )
    _setup_logging(cfg.daemon.log_level)

    from core.daemon.daemon import CortexDaemon
    daemon = CortexDaemon(cfg)
    console.print(
        f"[bold green]cortexd[/bold green] starting — "
        f"[cyan]{cfg.project_name}[/cyan] @ {cfg.repo_path}"
    )

    try:
        asyncio.run(daemon.start())
    except KeyboardInterrupt:
        pass


@main.command()
@click.option("--config", default=None)
@click.option("--force", "-f", is_flag=True,
              help="Skip the graceful TERM step and go straight to KILL")
@click.option("--timeout", default=5.0, type=float,
              help="Seconds to wait for graceful shutdown before force-killing")
def stop(config, force, timeout):
    """Stop a running Cortex daemon — graceful, then force, cross-platform.

    Default flow:
      1. Send SIGTERM (POSIX) / CTRL_BREAK_EVENT (Windows).
      2. Poll until the PID exits, up to --timeout.
      3. If still alive, force kill (SIGKILL / TerminateProcess).
      4. Always remove the stale PID file at the end.
    """
    import time
    cfg = _load_config(config)
    from core.daemon.pid import PidFile
    from pathlib import Path

    pid_file = PidFile(cfg.daemon.pid_file)
    pid = pid_file.read()
    if pid is None or not pid_file.is_running():
        console.print("[yellow]cortexd is not running[/yellow]")
        # Clean up an orphaned PID file just in case.
        try:
            Path(cfg.daemon.pid_file).unlink(missing_ok=True)
        except Exception:
            pass
        return

    is_windows = sys.platform == "win32"

    def _alive(p: int) -> bool:
        """Cross-platform 'is this PID still running?'"""
        try:
            if is_windows:
                # On Windows, sending signal 0 to a dead pid raises OSError.
                os.kill(p, 0)
                return True
            else:
                os.kill(p, 0)
                return True
        except (OSError, ProcessLookupError):
            return False

    def _send_graceful(p: int) -> None:
        if is_windows:
            # SIGTERM on Windows is delivered as a terminate; CTRL_BREAK_EVENT
            # is the closest equivalent to a graceful interrupt and works on
            # console-attached processes spawned with CREATE_NEW_PROCESS_GROUP.
            try:
                os.kill(p, signal.CTRL_BREAK_EVENT)  # type: ignore[attr-defined]
            except Exception:
                # Fall back to terminate for daemonized processes.
                try:
                    os.kill(p, signal.SIGTERM)
                except Exception:
                    pass
        else:
            import signal as _sig
            os.kill(p, _sig.SIGTERM)

    def _send_force(p: int) -> None:
        if is_windows:
            # Windows: subprocess.Popen has terminate(); for arbitrary PIDs
            # we use taskkill /F which kills the process tree.
            import subprocess
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(p)],
                    capture_output=True, timeout=5,
                )
            except Exception as e:
                console.print(f"[red]taskkill failed:[/red] {e}")
        else:
            import signal as _sig
            try:
                os.kill(p, _sig.SIGKILL)
            except (OSError, ProcessLookupError):
                pass

    import signal  # late import so the function-level import doesn't shadow

    # Step 1: try graceful (unless --force was passed).
    if not force:
        try:
            _send_graceful(pid)
            console.print(f"[green]requesting graceful stop[/green] (PID {pid})")
        except (OSError, ProcessLookupError):
            console.print(f"[yellow]PID {pid} already gone[/yellow]")
            pid = None

    # Step 2: wait for the process to exit.
    if pid is not None:
        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() < deadline:
            if not _alive(pid):
                console.print(f"[green]cortexd stopped[/green] (PID {pid})")
                break
            time.sleep(0.2)
        else:
            # Step 3: force kill.
            console.print(
                f"[yellow]graceful stop timed out after {timeout:.1f}s — "
                f"force-killing PID {pid}[/yellow]"
            )
            _send_force(pid)
            # Confirm.
            time.sleep(0.3)
            if _alive(pid):
                console.print(
                    f"[red]PID {pid} still alive after force kill — "
                    f"check `ps -p {pid}` manually[/red]"
                )
            else:
                console.print(f"[green]force-killed[/green] (PID {pid})")

    # Step 4: always remove the PID file so a fresh start isn't blocked
    # by a stale lock.
    try:
        Path(cfg.daemon.pid_file).unlink(missing_ok=True)
    except Exception as e:
        console.print(f"[yellow]could not remove pid file: {e}[/yellow]")


@main.command()
@click.option("--config", default=None)
def status(config):
    """Show Cortex daemon status and statistics.

    Trusts cortex.toml as the source of truth: the daemon rewrites the
    `[daemon] port` line on startup if it has to fall back to a free
    port, so `cortex status` just reads the toml and probes that port.

    Identity is verified by comparing `/api/status.repo_path` against
    our `cfg.repo_path` — protects against another project's daemon
    that happens to be on the same port.
    """
    import httpx
    from core.daemon.pid import PidFile

    cfg = _load_config(config)
    port = cfg.daemon.port  # daemon writes the live port back into this
    our_repo = str(Path(cfg.repo_path).resolve())

    data = None
    identity_mismatch_owner = None  # repo_path of the foreign daemon, if any
    try:
        r = httpx.get(f"http://localhost:{port}/api/status", timeout=2)
        if r.status_code == 200:
            payload = r.json()
            payload_repo = str(Path(payload.get("repo_path", "")).resolve())
            if payload_repo == our_repo:
                data = payload
            else:
                identity_mismatch_owner = payload.get("project_name") or payload_repo
    except Exception:
        pass

    if data is not None:
        url = f"http://localhost:{port}"
        readiness = data.get("readiness") or {}
        stage = readiness.get("stage", "ready")
        is_ready = readiness.get("ready", True)

        if is_ready:
            console.print("[bold green]● cortexd running[/bold green]")
        elif stage == "skills_loading":
            loaded = readiness.get("skills_loaded", 0)
            total = readiness.get("skills_total", 0)
            console.print(
                f"[bold yellow]◐ cortexd warming up[/bold yellow] "
                f"[dim]— loading skills {loaded}/{total}[/dim]"
            )
        else:
            msg = readiness.get("message") or stage
            console.print(
                f"[bold yellow]◐ cortexd warming up[/bold yellow] [dim]— {msg}[/dim]"
            )
        if not is_ready:
            console.print(
                "  [dim]MCP tools work now; skill-specific tools attach "
                "as each skill finishes loading.[/dim]"
            )
        console.print(f"  dashboard: [cyan]{url}[/cyan]")
        console.print(f"  uptime:  {data.get('uptime_s', '?')}s")
        console.print(f"  project: {data.get('project_name', '?')}")
        console.print(f"  repo:    {data.get('repo_path', '?')}")
        console.print(f"  files:   {data.get('files', 0)}")
        console.print(f"  symbols: {data.get('symbols', 0)}")
        console.print(
            f"  graph:   {data.get('graph_nodes', 0)} nodes, "
            f"{data.get('graph_edges', 0)} edges"
        )
        skills = data.get("skills", [])
        active_names = {s["name"] for s in skills}
        if skills:
            t = Table("Skill", "Version", "Healthy", "Tools")
            for s in skills:
                t.add_row(
                    s["name"], s["version"],
                    "✓" if s["healthy"] else "✗", str(s["tools"]),
                )
            console.print(t)

        # Second table: skills found on disk but NOT in [skills] active.
        # Tells the user what they could turn on without scanning the folder.
        try:
            from core.init_setup import discover_skill_names
            available = discover_skill_names()
        except Exception:
            available = []
        inactive = [name for name in available if name not in active_names]
        if inactive:
            console.print(
                f"\n[dim]Available but inactive — enable with "
                f"[cyan]cortex skills add <name>[/cyan][/dim]"
            )
            t2 = Table("Skill", "Status")
            for name in inactive:
                t2.add_row(name, "[dim]not loaded[/dim]")
            console.print(t2)
        return

    pid_file = PidFile(cfg.daemon.pid_file)

    if identity_mismatch_owner is not None:
        # Another project's daemon is on the port our toml says we use.
        # We can't reach OUR daemon from here without scanning ports —
        # tell the user clearly so they know to run `cortex start` which
        # will fall back to a free port and rewrite the toml.
        console.print(
            "[yellow]● port in use by another cortex project — not this one[/yellow]"
        )
        console.print(f"  other project:  [cyan]{identity_mismatch_owner}[/cyan]")
        console.print(f"  this repo:      [cyan]{our_repo}[/cyan]")
        console.print(f"  configured port: {port}")
        if pid_file.is_running():
            console.print(
                f"  [yellow]but our PidFile says we ARE running (PID {pid_file.read()})[/yellow]"
            )
            console.print(
                "  → likely the daemon couldn't write its port back. Run "
                "[cyan]cortex stop && cortex start[/cyan] to refresh."
            )
        else:
            console.print(
                "  start ours with [cyan]cortex start[/cyan] — it will pick a "
                "free port and rewrite cortex.toml accordingly."
            )
        return

    if pid_file.is_running():
        console.print("[yellow]cortexd running but HTTP not responding[/yellow]")
        console.print(f"  pid:     {pid_file.read()}")
        console.print(f"  expected dashboard: [cyan]http://localhost:{port}[/cyan]")
        return

    console.print("[red]● cortexd not running[/red]")
    console.print(
        f"  start it with [cyan]cortex start[/cyan] — "
        f"dashboard will be at [cyan]http://localhost:{port}[/cyan]"
    )


@main.command()
@click.option("--config", default=None)
def restart(config):
    """Restart the Cortex daemon."""
    ctx = click.get_current_context()
    ctx.invoke(stop, config=config)
    import time
    time.sleep(1)
    ctx.invoke(start, config=config)


@main.command()
@click.option("-y", "--yes", is_flag=True, help="Use defaults only (no prompts)")
@click.option("--name", "project_name", default=None, help="Project display name")
@click.option("--port", default=None, type=int, help="Daemon HTTP port (default 7070)")
@click.option("--repo-path", default=None, help="Directory to index, relative to project root")
@click.option("--skills", default=None, help="Comma-separated skills (e.g. python,django)")
@click.option("--log-level", default=None, type=click.Choice(["debug", "info", "warning", "error"]))
@click.option("--force", is_flag=True, help="Overwrite existing .cortex/cortex.toml")
@click.option(
    "--force-cortexignore",
    is_flag=True,
    help="Also overwrite existing .cortex/cortexignore (default: prompt)",
)
def init(project_name, port, repo_path, skills, log_level, yes, force, force_cortexignore):
    """Initialize Cortex: create .cortex/cortex.toml with project settings."""
    from core.config_paths import CONFIG_IN_CORTEX
    from core.init_setup import collect_init_settings, write_init_config

    cwd = Path.cwd().resolve()
    config_path = cwd / CONFIG_IN_CORTEX
    legacy = cwd / "cortex.toml"

    if config_path.exists() and not force:
        if not click.confirm(
            f"{config_path} already exists. Overwrite?",
            default=False,
        ):
            console.print("[yellow]Init cancelled[/yellow]")
            raise SystemExit(0)

    settings = collect_init_settings(
        cwd,
        name=project_name,
        port=port,
        repo_path=repo_path,
        skills=skills,
        log_level=log_level,
        non_interactive=yes,
    )
    write_init_config(cwd, settings)

    cortex_dir = cwd / ".cortex"
    cortex_dir.mkdir(exist_ok=True)
    (cortex_dir / "logs").mkdir(exist_ok=True)

    # On init: build a fresh consolidated cortexignore. If one already exists
    # and the user didn't pass --force, prompt with default = No.
    _ensure_cortexignore(
        cwd,
        toml_patterns=None,  # no extra TOML overrides at init time
        active_skills=list(settings.skills or []),
        overwrite=(True if force_cortexignore else None),
    )

    console.print()
    console.print(f"[green]✓[/green] Config: {config_path}")
    console.print(f"  [dim]name:[/dim]      {settings.project_name}")
    console.print(f"  [dim]repo_path:[/dim] {settings.repo_path}")
    console.print(f"  [dim]port:[/dim]      {settings.port}")
    console.print(
        f"  [dim]skills:[/dim]    {', '.join(settings.skills) if settings.skills else '(none)'}"
    )

    if legacy.exists():
        console.print(
            "[dim]Legacy ./cortex.toml present — only .cortex/cortex.toml is used[/dim]"
        )

    if settings.skills:
        synced = _sync_agent_rules_after_skills(cwd)
        if synced:
            _print_rules_sync(synced)

    console.print("\n[bold]Next:[/bold]")
    console.print("  1. [cyan]cortex start[/cyan]")
    console.print("  2. [cyan]cortex add cursor[/cyan]  (or claude)")
    if settings.skills:
        console.print("  3. [cyan]cortex restart[/cyan]  (after add, if daemon already running)")


@main.command("add")
@click.argument("agent", type=click.Choice(["cursor", "claude", "cline", "continue"]))
@click.option("--config", default=None, help="Path to cortex.toml (project root inferred)")
def add_agent(agent, config):
    """Wire Cortex MCP + agent rules for Cursor, Claude Code, Cline, or Continue."""
    from core.integrations import install_agent

    root = Path.cwd()
    port = 7070
    try:
        cfg = _load_config(config)
        root = cfg.project_root
        port = cfg.daemon.port
    except Exception:
        pass

    result = install_agent(root, agent)
    if not result.ok:
        console.print(f"[red]{result.message}[/red]")
        raise SystemExit(1)
    console.print(f"[green]✓[/green] {result.message}")
    for path in result.files_written:
        console.print(f"  [dim]wrote[/dim] {path}")
    for w in result.warnings:
        console.print(f"  [yellow]{w}[/yellow]")
    console.print(
        f"[dim]When Cursor/Claude connects MCP, dashboard starts at "
        f"[cyan]http://127.0.0.1:{port}[/cyan]. "
        "For live file indexing run [cyan]cortex start[/cyan] (optional).[/dim]"
    )


@main.command("remove")
@click.argument("agent", type=click.Choice(["cursor", "claude", "cline", "continue"]))
@click.option("--config", default=None)
def remove_agent_cmd(agent, config):
    """Remove Cortex agent integration files installed by `cortex add`."""
    from core.integrations import remove_agent

    if config:
        root = _load_config(config).project_root
    else:
        root = Path.cwd()

    result = remove_agent(root, agent)
    if not result.ok:
        console.print(f"[red]{result.message}[/red]")
        raise SystemExit(1)
    console.print(f"[green]✓[/green] {result.message}")
    for path in result.files_written:
        console.print(f"  [dim]removed/updated[/dim] {path}")


@main.group()
def agents():
    """Manage AI agent integrations (Cursor, Claude Code, …)."""


@agents.command("list")
@click.option("--config", default=None)
def agents_list(config):
    """Show which agents have Cortex wired in this project."""
    from core.integrations import list_agent_ids, status_agents

    if config:
        root = _load_config(config).project_root
    else:
        root = Path.cwd()

    statuses = status_agents(root)
    t = Table("Agent", "Installed", "MCP", "Rules")
    for aid in list_agent_ids():
        s = statuses[aid]
        inst = "✓" if s["installed"] else "—"
        t.add_row(
            s["display_name"],
            inst,
            s["mcp_path"] or "—",
            s["rules_path"] or "—",
        )
    console.print(t)
    from core.config_paths import has_cortex_config

    if not has_cortex_config(root):
        console.print("[yellow]No .cortex/cortex.toml — run cortex init[/yellow]")


@agents.command("reload-mcp")
@click.option("--config", default=None)
@click.option(
    "--rewrite-config",
    is_flag=True,
    help="Rewrite mcp.json (Cursor may disable MCP — turn it back on in Settings)",
)
def agents_reload_mcp(config, rewrite_config):
    """Skills reload via .cortex/cortex.toml automatically; use --rewrite-config only if needed."""
    cfg = _load_config(config) if config else None
    root = cfg.project_root if cfg else Path.cwd()

    if rewrite_config:
        from core.integrations.installer import rewrite_mcp_config_files

        updated = rewrite_mcp_config_files(root)
        if not updated:
            console.print("[yellow]No MCP config found. Run `cortex add cursor`.[/yellow]")
            raise SystemExit(1)
        for _, path in updated:
            console.print(f"[green]✓[/green] {path}")
        console.print(
            "[yellow]If Cursor disabled Cortex MCP, enable it again in Settings → MCP.[/yellow]"
        )
    else:
        cfg.config_path.touch()
        console.print(
            "[green]✓[/green] Touched .cortex/cortex.toml — "
            "running cortex serve reloads tools in ~1s (mcp.json unchanged)."
        )


@agents.command("fix-mcp")
@click.option("--config", default=None)
def agents_fix_mcp(config):
    """Rewrite MCP config to use project .venv (fixes Cursor spawn cortex ENOENT)."""
    from core.integrations.installer import build_cortex_mcp_server, load_state
    from core.integrations.registry import AGENTS
    import json

    cfg = _load_config(config) if config else None
    root = cfg.project_root if cfg else Path.cwd()
    state = load_state(root)
    if not state.get("agents"):
        console.print("[yellow]Run `cortex add cursor` first.[/yellow]")
        raise SystemExit(1)

    mcp = build_cortex_mcp_server(root)
    for agent_id in state.get("agents", {}):
        agent = AGENTS.get(agent_id)
        if not agent or not agent.mcp_file:
            continue
        path = root / agent.mcp_file
        data = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                data = {}
        data.setdefault("mcpServers", {})["cortex"] = mcp
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        console.print(f"[green]✓[/green] {agent.mcp_file}")
        console.print(f"  [dim]command:[/dim] {mcp['command']}")
        console.print(f"  [dim]cwd:[/dim]     {mcp.get('cwd', root)}")
    console.print("[dim]Reload MCP in Cursor Settings → MCP.[/dim]")


@agents.command("sync")
@click.option("--config", default=None)
def agents_sync(config):
    """Rewrite agent rule files from skills/<name>/prompts/*.md for active skills."""
    if config:
        root = _load_config(config).project_root
    else:
        root = Path.cwd()

    from core.integrations import sync_installed_agent_rules
    from core.integrations.rules_sync import read_active_skills

    active = read_active_skills(root)
    if not active:
        console.print("[yellow]No active skills — cortex skills add <name>[/yellow]")
    else:
        console.print(f"[dim]Active skills:[/dim] {', '.join(active)}")

    synced = sync_installed_agent_rules(root)
    if synced:
        for agent_id, files in synced:
            skill_files = [f for f in files if "cortex-skill-" in f]
            console.print(f"[green]✓[/green] {agent_id}: {len(skill_files)} prompt rule file(s)")
            for f in sorted(skill_files):
                console.print(f"  [dim]{f}[/dim]")
    else:
        console.print(
            "[yellow]No agent detected. Run `cortex add cursor` or ensure .cursor/mcp.json exists.[/yellow]"
        )


main.add_command(agents)


# ── cluster commands ──────────────────────────────────────────────────


@main.group("clusters")
def clusters_group():
    """Build and inspect Cortex clusters (execution / pattern / change).

    All subcommands run in-process: open the project's SQLite + graph
    snapshot directly. No HTTP, no running daemon required. The dashboard
    has its own rebuild button that hits the HTTP API; the CLI does not
    need to round-trip through it.
    """


def _open_cluster_storage(cfg):
    """Open StorageManager for in-process CLI use. Returns the manager;
    caller is responsible for calling .stop() in a finally."""
    import asyncio
    from core.storage.storage_manager import StorageManager
    storage = StorageManager(cfg.storage)
    asyncio.get_event_loop().run_until_complete(storage.initialize())
    return storage


@clusters_group.command("rebuild")
@click.option("--config", default=None, help="Path to cortex.toml")
def clusters_rebuild(config):
    """Force a full cluster rebuild for this project (in-process).

    Loads skills first so Django / Next.js replays push their URL nodes
    into the graph snapshot before the execution clusterer reads it.
    """
    cfg = _load_config(config)
    _setup_logging("info")
    if not cfg.clusters.enabled:
        console.print("[red]clusters are disabled[/red] in cortex.toml")
        raise SystemExit(1)

    import asyncio
    from core.graph.graph_engine import GraphEngine
    from core.clusters.orchestrator import ClusterOrchestrator
    from core.skill_loader.skill_loader import SkillLoader
    from core.skill_loader.loader_core import LoaderCore

    storage = _open_cluster_storage(cfg)
    graph = GraphEngine(cfg.storage)
    graph.initialize()
    try:
        # Loading skills triggers each skill's _load_persisted +
        # _replay_persisted_to_graph hooks, which is how URL / COMPONENT
        # nodes land in the graph without a full reindex.
        core = LoaderCore(cfg, storage, graph)
        skill_loader = SkillLoader(cfg.skills, core)
        asyncio.get_event_loop().run_until_complete(skill_loader.load_all())

        orch = ClusterOrchestrator(
            storage=storage, graph=graph, config=cfg, skill_loader=skill_loader,
        )
        stats = orch.rebuild_all()
        console.print(
            f"[green]rebuilt[/green] {stats['count']} clusters in "
            f"{stats['duration_ms']}ms: {stats['type_breakdown']}"
        )
    finally:
        storage.stop()


@clusters_group.command("list")
@click.option("--config", default=None)
@click.option("--type", "cluster_type", default=None,
              help="execution | pattern | change")
@click.option("--limit", default=20, type=int)
def clusters_list(config, cluster_type, limit):
    """List clusters for this project (top N by recency, with member counts)."""
    cfg = _load_config(config)
    storage = _open_cluster_storage(cfg)
    try:
        clusters = storage.clusters.list(type=cluster_type, limit=limit)
    finally:
        storage.stop()

    if not clusters:
        console.print("[yellow]no clusters[/yellow] — run `cortex clusters rebuild`")
        return
    t = Table("ID", "Name", "Type", "Framework", "Members", "Cohesion")
    for c in clusters:
        t.add_row(
            str(c.id),
            c.name,
            c.type,
            c.framework or "-",
            str(c.member_count),
            f"{c.cohesion_score:.2f}",
        )
    console.print(t)


@clusters_group.command("info")
@click.argument("cluster_id", type=int)
@click.option("--config", default=None)
def clusters_info(cluster_id, config):
    """Show full members of one cluster."""
    cfg = _load_config(config)
    storage = _open_cluster_storage(cfg)
    try:
        c = storage.clusters.get(cluster_id, with_members=True)
    finally:
        storage.stop()

    if c is None:
        console.print(f"[red]no cluster {cluster_id}[/red]")
        raise SystemExit(1)

    console.print(
        f"[bold]{c.name}[/bold]  "
        f"({c.type}, {c.framework or 'no framework'})"
    )
    console.print(
        f"  members: {c.member_count}  cohesion: {c.cohesion_score:.2f}"
    )
    if c.entry_point:
        console.print(f"  entry:   [cyan]{c.entry_point}[/cyan]")
    t = Table("Role", "Symbol", "File")
    for m in c.members:
        t.add_row(m.role or "-", m.symbol, m.file)
    console.print(t)


@clusters_group.command("analyze-git")
@click.option("--config", default=None)
@click.option("--since", "since_days", default=90, type=int,
              help="Days of git history to read (default 90)")
def clusters_analyze_git(config, since_days):
    """Build co-change clusters from git history (opt-in, off the watcher path).

    Requires `[clusters] change = true` in cortex.toml.
    """
    cfg = _load_config(config)
    _setup_logging("info")

    if not cfg.clusters.change:
        console.print(
            "[yellow]change clusters are disabled[/yellow] — "
            "set [clusters] change = true in cortex.toml to enable."
        )
        raise SystemExit(1)

    from core.clusters.clusterers.change_clusterer import ChangeClusterer
    from core.clusters.cluster_models import Cluster

    storage = _open_cluster_storage(cfg)
    try:
        cc = ChangeClusterer(str(cfg.repo_path), since_days=since_days)
        cc.analyze()
        repo = storage.clusters
        wiped = repo.delete_all_of_type("change")
        repo.begin_batch()
        try:
            count = 0
            for seed in cc.seeds():
                members = cc.expand(seed)
                if len(members) < 2:
                    continue
                cluster = Cluster(
                    id=None, name=seed.name, type="change",
                    framework=None, entry_point=seed.entry_node_id,
                    members=members,
                )
                repo.upsert(cluster)
                count += 1
        finally:
            repo.end_batch()
        console.print(
            f"[green]rebuilt change clusters[/green] — "
            f"wiped {wiped} stale, wrote {count} new (since={since_days}d)"
        )
    finally:
        storage.stop()


main.add_command(clusters_group)


@main.command("find-symbol")
@click.argument("name")
@click.option("--config", default=None)
def find_symbol(name, config):
    """Look up a symbol by name."""
    import httpx, json
    cfg = _load_config(config)
    r = httpx.get(f"http://localhost:{cfg.daemon.port}/api/symbols", params={"name": name}, timeout=5)
    console.print_json(json.dumps(r.json()))


@main.command("find-usages")
@click.argument("name")
@click.option("--config", default=None)
def find_usages(name, config):
    """Find all usages of a symbol."""
    import httpx, json
    cfg = _load_config(config)
    r = httpx.get(f"http://localhost:{cfg.daemon.port}/api/usages", params={"name": name}, timeout=5)
    console.print_json(json.dumps(r.json()))


@main.command("trace-calls")
@click.argument("name")
@click.option("--depth", default=3, show_default=True)
@click.option("--file", "file_path", default=None, help="File containing the symbol")
@click.option("--config", default=None)
def trace_calls(name, depth, file_path, config):
    """Trace call graph for a symbol."""
    import httpx, json
    cfg = _load_config(config)
    params = {"symbol": name, "depth": depth}
    if file_path:
        params["path"] = file_path
    r = httpx.get(f"http://localhost:{cfg.daemon.port}/api/agent-context", params=params, timeout=10)
    console.print_json(json.dumps(r.json()))


@main.command("get-metadata")
@click.argument("path")
@click.option("--config", default=None)
def get_metadata(path, config):
    """Get full file metadata (classes, methods, imports)."""
    import httpx, json
    cfg = _load_config(config)
    r = httpx.get(f"http://localhost:{cfg.daemon.port}/api/metadata", params={"path": path}, timeout=5)
    console.print_json(json.dumps(r.json()))


@main.command("issues")
@click.argument("path", required=False, default=None)
@click.option("--limit", default=50, show_default=True, help="Max issues when scanning project")
@click.option("--config", default=None)
def issues(path, limit, config):
    """Report lint, type, import, and undefined-name issues (enriched with Cortex index)."""
    import asyncio
    import json
    from core.diagnostics import DiagnosticsEngine
    from core.storage.storage_manager import StorageManager

    cfg = _load_config(config)

    async def run():
        storage = StorageManager(cfg.storage)
        await storage.initialize()
        engine = DiagnosticsEngine(cfg.repo_path, storage.symbols)
        if path:
            result = engine.get_file_issues(path)
        else:
            result = engine.get_project_issues(limit=limit)
        storage.stop()
        return result

    result = asyncio.run(run())
    console.print_json(json.dumps(result, indent=2))


@main.command("check-ignore")
@click.argument("path", type=click.Path(exists=True))
@click.option("--config", default=None)
def check_ignore(path, config):
    """Show whether a file/folder is ignored by Cortex."""
    import json
    from core.watcher.ignore_rules import IgnoreRules

    cfg = _load_config(config)
    ignore = IgnoreRules(cfg.watcher.ignore, cfg.repo_path, active_skills=cfg.skills)
    console.print_json(json.dumps(ignore.explain(Path(path)), indent=2))


@main.command("project-context")
@click.option("--budget", default=8000, show_default=True)
@click.option("--sections", default="summary,symbols_compact,graph,skills")
@click.option("--config", default=None)
def project_context(budget, sections, config):
    """Get token-optimized full-project context for agents."""
    import httpx, json
    cfg = _load_config(config)
    r = httpx.get(
        f"http://localhost:{cfg.daemon.port}/api/project-context",
        params={"budget": budget, "sections": sections},
        timeout=30,
    )
    console.print_json(json.dumps(r.json()))


@main.command("find-dependencies")
@click.argument("path")
@click.option("--config", default=None)
def find_dependencies(path, config):
    """List imports and dependents for a file."""
    import httpx, json
    cfg = _load_config(config)
    r = httpx.get(f"http://localhost:{cfg.daemon.port}/api/dependencies", params={"path": path}, timeout=5)
    console.print_json(json.dumps(r.json()))


@click.group()
def skills():
    """Manage Cortex skills."""


@skills.command("list")
@click.option("--config", default=None)
def skills_list(config):
    """List active and available skills."""
    import httpx
    cfg = _load_config(config)
    try:
        r = httpx.get(f"http://localhost:{cfg.daemon.port}/api/skills", timeout=3)
        active = r.json()
    except Exception:
        active = []
    available = _discover_skill_names()
    t = Table("Skill", "Status", "Version")
    for name in sorted(set(available) | {s["name"] for s in active}):
        match = next((s for s in active if s["name"] == name), None)
        if match:
            t.add_row(name, "active", match.get("version", "?"))
        else:
            t.add_row(name, "available", "—")
    console.print(t)
    console.print("\nUse [cyan]cortex skills add <name>[/cyan] or edit [cyan].cortex/cortex.toml[/cyan]")


def _discover_skill_names(skills_dir: Path | None = None) -> list[str]:
    if skills_dir is not None:
        return sorted(
            p.name
            for p in skills_dir.iterdir()
            if p.is_dir() and not p.name.startswith(("_", "."))
        )
    from core.init_setup import discover_skill_names

    return discover_skill_names()


def _read_active_skills(config_path: Path) -> list[str]:
    import tomllib
    with open(config_path, "rb") as f:
        return tomllib.load(f).get("skills", {}).get("active", [])


def _sync_agent_rules_after_skills(project_root: Path) -> list[tuple[str, list[str]]]:
    from core.integrations import sync_installed_agent_rules

    return sync_installed_agent_rules(project_root)


def _after_skill_change(cfg, *, restart_daemon: bool = False) -> None:
    from core.daemon.pid import PidFile

    # Do not rewrite .cursor/mcp.json here — Cursor treats that as config change and
    # disables MCP (server_disabled). Skills reload via .cortex/cortex.toml watcher.
    console.print(
        "[dim]MCP tools reload automatically from .cortex/cortex.toml "
        "(keep Cortex enabled in Settings → MCP).[/dim]"
    )
    if not PidFile(cfg.daemon.pid_file).is_running():
        console.print("[dim]Optional indexer: [cyan]cortex start[/cyan][/dim]")

    if restart_daemon:
        pid_file = PidFile(cfg.daemon.pid_file)
        if pid_file.is_running():
            ctx = click.get_current_context(silent=True)
            if ctx:
                ctx.invoke(restart, config=str(cfg.config_path))
            else:
                console.print("[dim]Run [cyan]cortex restart[/cyan] to restart the daemon[/dim]")


def _print_rules_sync(synced: list[tuple[str, list[str]]]) -> None:
    if synced:
        for agent_id, files in synced:
            console.print(
                f"  [dim]refreshed rules for[/dim] {agent_id}: {', '.join(files)}"
            )
    else:
        console.print(
            "  [dim]no agent integration installed — "
            "run `cortex add cursor` (or claude) to wire rules[/dim]"
        )


def _write_active_skills(config_path: Path, active: list[str]) -> None:
    import re

    text = config_path.read_text(encoding="utf-8")
    formatted = ", ".join(f'"{s}"' for s in active)
    replacement = f"active = [{formatted}]"

    new_text, count = re.subn(
        r"^active\s*=\s*\[.*\]\s*$",
        replacement,
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if count == 0:
        if re.search(r"^\[skills\]\s*$", text, re.MULTILINE):
            new_text = re.sub(
                r"^(\[skills\]\s*)$",
                r"\1\n" + replacement,
                text,
                count=1,
                flags=re.MULTILINE,
            )
        else:
            new_text = text.rstrip() + f"\n\n[skills]\n{replacement}\n"
    config_path.write_text(new_text, encoding="utf-8")


@skills.command("add")
@click.argument("names", nargs=-1, required=True)
@click.option("--config", default=None)
@click.option(
    "--restart-daemon",
    is_flag=True,
    help="Restart cortexd after updating skills (MCP still needs editor reload)",
)
def skills_add(names, config, restart_daemon):
    """Activate skills in .cortex/cortex.toml (e.g. cortex skills add django python)."""
    cfg = _load_config(config)
    available = _discover_skill_names()
    active = _read_active_skills(cfg.config_path)
    added: list[str] = []

    from core.integrations.rules_sync import list_prompt_files

    for name in names:
        if name not in available:
            console.print(
                f"[red]Unknown skill '{name}'. Available: {', '.join(sorted(available))}[/red]"
            )
            raise SystemExit(1)
        if name in active:
            console.print(f"[yellow]{name} is already active — refreshing rules[/yellow]")
        else:
            active.append(name)
            added.append(name)
        prompts = list_prompt_files(cfg.project_root, name)
        if prompts:
            console.print(f"  [dim]{name} prompts:[/dim] " + ", ".join(p.name for p in prompts))
        else:
            console.print(f"  [yellow]{name}: no files in skills/{name}/prompts/*.md[/yellow]")

    if added:
        _write_active_skills(cfg.config_path, active)
        console.print(
            f"[green]Updated .cortex/cortex.toml[/green] — active: {', '.join(active)}"
        )

    synced = _sync_agent_rules_after_skills(cfg.project_root)
    if added:
        console.print(f"[green]Added:[/green] {', '.join(added)}")
    _print_rules_sync(synced)
    _after_skill_change(cfg, restart_daemon=restart_daemon)


@skills.command("remove")
@click.argument("name")
@click.option("--config", default=None)
@click.option("--restart-daemon", is_flag=True, help="Restart cortexd after removing a skill")
def skills_remove(name, config, restart_daemon):
    """Deactivate a skill in .cortex/cortex.toml."""
    cfg = _load_config(config)
    active = _read_active_skills(cfg.config_path)
    if name not in active:
        console.print(f"[yellow]{name} is not active[/yellow]")
        return
    active = [s for s in active if s != name]
    _write_active_skills(cfg.config_path, active)
    synced = _sync_agent_rules_after_skills(cfg.project_root)
    console.print(f"[green]Removed '{name}'[/green]")
    _print_rules_sync(synced)
    _after_skill_change(cfg, restart_daemon=restart_daemon)


@skills.command("reload")
@click.argument("name", required=False)
@click.option("--config", default=None)
def skills_reload(name, config):
    """Refresh agent rules and hot-reload skills (touches config for watchers)."""
    cfg = _load_config(config)
    if name:
        console.print(f"[dim]Reloading skills (including {name})…[/dim]")
    synced = _sync_agent_rules_after_skills(cfg.project_root)
    _print_rules_sync(synced)
    # Bump mtime so cortexd / cortex serve config watchers reload
    cfg.config_path.touch()
    _after_skill_change(cfg)


main.add_command(skills)


@main.command("reindex")
@click.option("--full", is_flag=True, default=False)
@click.option("--workers", default=0, type=int, help="Parallel workers (0 = auto)")
@click.option(
    "--with-skills/--no-skills",
    default=True,
    help=(
        "Run skill watchers after core index. Default: on. For projects whose "
        "primary language is framework-only (Flutter/Dart, Go, C#), without "
        "skill watchers the index stays empty."
    ),
)
@click.option("--config", default=None)
def reindex(full, workers, with_skills, config):
    """Reindex the repository."""
    cfg = _load_config(config)
    _setup_logging(cfg.daemon.log_level)

    sys.path.insert(0, str(Path(__file__).parent.parent))
    from core.storage.storage_manager import StorageManager
    from core.metadata.metadata_engine import MetadataEngine
    from core.graph.graph_engine import GraphEngine
    from core.parser.language_registry import language_for
    from core.watcher.ignore_rules import IgnoreRules

    def _progress(msg: str) -> None:
        console.print(msg)

    async def run():
        from core.watcher.change_event import ChangeEvent, ChangeType
        from core.watcher.dispatcher import get_registry

        _progress("[dim]Opening storage…[/dim]")
        storage = StorageManager(cfg.storage)
        try:
            await storage.initialize()
        except Exception as e:
            if "locked" in str(e).lower():
                console.print(f"[red]Cannot open index database[/red]\n{e}")
                console.print(
                    "[dim]Tip: run [cyan].venv/bin/cortex stop[/cyan], disable Cortex MCP in Cursor, "
                    "then [cyan].venv/bin/cortex reindex[/cyan][/dim]"
                )
                return
            raise

        _progress("[dim]Preparing empty graph for reindex…[/dim]")
        graph = GraphEngine(cfg.storage)
        graph.reset_for_reindex()

        meta_engine = MetadataEngine(storage, graph)

        _progress("[dim]Scanning files…[/dim]")
        ignore = IgnoreRules(cfg.watcher.ignore, cfg.repo_path, active_skills=cfg.skills)

        # Files are kept if EITHER the core parser handles them
        # (language_for ≠ None) OR an active skill claims them via
        # `file_patterns`. Without this, languages like Dart / Go / C# /
        # Flutter pubspec.yaml never reach the indexer even when the
        # corresponding skill is enabled in cortex.toml.
        skill_patterns: list[str] = []
        if cfg.skills:
            # Lightweight — we just need the patterns list, not the
            # full skill registration.
            import fnmatch
            import importlib
            for name in cfg.skills:
                try:
                    mod = importlib.import_module(f"skills.{name}.skill")
                    cls = getattr(mod, "SKILL_CLASS", None)
                    if cls is None:
                        continue
                    skill_patterns.extend(getattr(cls, "file_patterns", []) or [])
                except Exception:
                    continue

        def _claimed_by_skill(p: Path) -> bool:
            if not skill_patterns:
                return False
            name = p.name
            return any(fnmatch.fnmatch(name, pat) for pat in skill_patterns)

        files = [
            p for p in ignore.iter_indexable_files()
            if language_for(p) is not None or _claimed_by_skill(p)
        ]
        if full:
            console.print("[yellow]Full reindex — processing all files[/yellow]")

        worker_count = workers if workers > 0 else None
        active_skills = ", ".join(cfg.skills) if cfg.skills else "none"
        console.print(
            f"Indexing {len(files)} files "
            f"(workers: {worker_count or 'auto'}, "
            f"skills: {active_skills if with_skills else 'core only — use --with-skills for framework index'})…"
        )

        from core.indexing.reindex_runner import run_parallel_reindex

        indexed, errors = run_parallel_reindex(
            files,
            cfg.repo_path,
            meta_engine,
            workers=worker_count,
            emit=_progress,
        )

        if with_skills and cfg.skills:
            from core.skill_loader.skill_loader import SkillLoader
            from core.skill_loader.loader_core import LoaderCore

            _progress("Loading skill modules…")
            core = LoaderCore(cfg, storage, graph)
            skill_loader = SkillLoader(cfg.skills, core)
            await skill_loader.load_all()
            _progress(f"Running skill watchers ({active_skills})…")
            for i, f in enumerate(files, 1):
                await get_registry().dispatch(
                    ChangeEvent(path=f.resolve(), type=ChangeType.MODIFIED)
                )
                if i % 25 == 0 or i == len(files):
                    _progress(f"  skill pass {i}/{len(files)} files")
            # Persist the graph snapshot AGAIN after the skill pass —
            # `run_parallel_reindex` only saves what the core indexer
            # produced (file/module/function nodes). Skill enrichers
            # (Django api graph, Next.js routes, Flutter widgets) run
            # later and would otherwise be lost on the next daemon start.
            try:
                graph._storage.maybe_persist_snapshot(force=True)
            except Exception as e:
                logger.debug("post-skills graph snapshot save failed: %s", e)

        stats = storage.stats()
        gstats = graph.stats()
        console.print(
            f"[green]Done[/green] — indexed {indexed} files ({errors} errors), "
            f"{stats['files']} in DB, {stats['symbols']} symbols, "
            f"{gstats['nodes']} graph nodes, {gstats['edges']} edges"
        )
        storage.stop()

    asyncio.run(run())


@main.command("serve")
@click.option("--config", default=None)
@click.option(
    "--with-http/--no-http",
    default=True,
    help="Start dashboard/API on daemon port (default: on when Cursor/Claude loads MCP)",
)
def serve(config, with_http):
    """Serve MCP over stdio; optionally run the HTTP dashboard in the same process."""
    cfg = _load_config(config)
    # stderr stays at WARNING (MCP stdio must stay clean) but the dashboard
    # WebSocket gets the full INFO stream via BusLogHandler.
    _setup_logging("warning", bus_level="info")

    sys.path.insert(0, str(Path(__file__).parent.parent))
    from core.storage.storage_manager import StorageManager
    from core.skill_loader.skill_loader import SkillLoader
    from core.skill_loader.loader_core import LoaderCore
    from core.graph.graph_engine import GraphEngine
    from core.mcp.mcp_server import McpServer
    from core.http.http_server import HttpServer
    from core.http.port_check import resolve_listen_port

    preferred = cfg.daemon.port

    async def run():
        from core.config_paths import read_active_skills
        from core.config_reload import watch_project_config
        from core.watcher.cortexignore_setup import ensure_cortexignore
        from core.watcher.watcher import FileWatcher
        from core.watcher.dispatcher import Dispatcher
        from core.metadata.metadata_engine import MetadataEngine
        from core.parser.parser_engine import ParserEngine

        # ── PHASE 1: bare-minimum sync init so MCP can answer initialize ───
        # We do storage + graph here and nothing else. Skills (slow), HTTP,
        # watcher, and the cluster sweep all move into a background task so
        # the MCP `initialize` handshake returns within milliseconds — MCP
        # clients (Cursor, Claude Code) time out at ~30s and large repos
        # were tripping that on first boot. See attach_skill_tools() +
        # notify_tools_changed() on McpServer for the late-attach contract.

        ensure_cortexignore(
            cfg.project_root,
            toml_patterns=cfg.watcher.ignore,
            active_skills=cfg.skills,
            overwrite=False,
        )

        # ── Daemon detection ─────────────────────────────────────────
        # If another cortex process (typically `cortex start`) already
        # owns this repo, we go *passive*: load skills into memory for
        # MCP query handlers but skip every writer path (watcher,
        # cluster engine, graph replay, structured SQLite writes,
        # legacy-JSON purge). Without this, two cortex processes
        # contend on the same metadata.db and the user sees
        # `database is locked` errors plus duplicated work.
        #
        # Detection: read the PID file (authoritative). If the PID is
        # alive, resolve which port it actually listens on (it may have
        # fallen back from the configured `preferred` port) and verify
        # identity via /api/status.repo_path.
        passive_mode = False
        try:
            from core.daemon.pid import PidFile
            from core.daemon.pid_port import port_for_pid
            from core.http.port_check import (
                cortex_repo_on_port, is_cortex_http_running,
            )
            from pathlib import Path as _Path

            pid_file = PidFile(cfg.daemon.pid_file)
            pid = pid_file.read()
            if pid is not None and pid_file.is_running():
                # Find the actual port: try the configured one first,
                # then fall back to scanning the live PID's sockets.
                daemon_port: int | None = None
                if is_cortex_http_running(preferred):
                    daemon_port = preferred
                else:
                    daemon_port = port_for_pid(pid)
                if daemon_port and is_cortex_http_running(daemon_port):
                    owner = cortex_repo_on_port(daemon_port)
                    ours = str(_Path(cfg.repo_path).resolve())
                    if owner and str(_Path(owner).resolve()) == ours:
                        passive_mode = True
                        # WARNING level so the user sees it under
                        # serve's default warning-only stderr config.
                        logging.getLogger(__name__).warning(
                            "cortex serve: daemon (PID %s) already owns %s "
                            "on :%s — running passive (MCP only, no watcher "
                            "/ cluster engine / skill writers)",
                            pid, cfg.project_name, daemon_port,
                        )
        except Exception as e:
            logging.getLogger(__name__).debug(
                "passive-mode probe failed (assuming active): %s", e
            )

        storage = StorageManager(cfg.storage)
        await storage.initialize()
        if not passive_mode:
            try:
                from core.storage.skill_index import purge_legacy_json
                purge_legacy_json(cfg.project_root)
            except Exception as e:
                logging.getLogger(__name__).warning(
                    "legacy skill_index cleanup failed: %s", e
                )
        graph = GraphEngine(cfg.storage)
        graph.initialize()
        core = LoaderCore(cfg, storage, graph, passive=passive_mode)
        # Empty skill_loader at construction; load_all() runs in the
        # background task below. The MCP server only needs core + cluster
        # + redundancy tools for `initialize` to return — skill tools are
        # attached afterward.
        skill_loader = SkillLoader(cfg.skills, core)
        mcp = McpServer(
            storage=storage,
            skill_loader=skill_loader,
            transport="stdio",
            graph_engine=graph,
            repo_path=cfg.repo_path,
            project_name=cfg.project_name,
            config=cfg,
        )

        # ── PHASE 2: everything else, deferred ─────────────────────────────
        # Mutable holders so the post-init cleanup block can see whichever
        # of these the background task got around to constructing.
        http_server: HttpServer | None = None
        http_task: asyncio.Task | None = None
        watcher: FileWatcher | None = None
        watcher_task: asyncio.Task | None = None
        cluster_worker = None
        cluster_consumer_task: asyncio.Task | None = None

        # Readiness state, surfaced through HTTP `/api/status` so
        # `cortex status` can tell the user the daemon is up and warming
        # up vs. fully ready.
        readiness = {
            "stage": "starting",      # 'starting' | 'http_ready' | 'skills_loading' | 'ready'
            "started_at": time.time(),
            "skills_loaded": 0,
            "skills_total": len(cfg.skills),
            "message": "starting up — http port not yet bound",
        }

        async def _background_warmup():
            """Heavy startup work that doesn't need to block the MCP
            `initialize` handshake. Order is intentional:

              1. HTTP server FIRST — so `cortex status` can probe and see
                 we're alive (even if not all skills are ready yet).
              2. Skill loader — slowest step, runs each `register()` in
                 a worker thread (see SkillLoader._load_skill).
              3. Watcher — needs skill_loader registered.
              4. Cluster engine + initial sweep.
            """
            nonlocal http_server, http_task, watcher, watcher_task, cluster_worker, cluster_consumer_task

            await _start_http_server_only()
            readiness["stage"] = "skills_loading"
            readiness["message"] = (
                f"http ready — loading {readiness['skills_total']} skill(s) in background"
            )

            try:
                # Per-skill progress: bump `skills_loaded` after each finishes
                # so the status endpoint can show "loaded 4/10 skills".
                for name in list(cfg.skills):
                    await skill_loader._load_skill(name)
                    readiness["skills_loaded"] += 1
                    readiness["message"] = (
                        f"loading skills: {readiness['skills_loaded']}/{readiness['skills_total']}"
                    )
                attached = mcp.attach_skill_tools()
                if attached:
                    await mcp.notify_tools_changed()
                logging.getLogger(__name__).info(
                    "background warmup: skills loaded (%d new tools)", attached,
                )
            except Exception as e:
                logging.getLogger(__name__).error(
                    "background skill_loader.load_all() failed: %s", e, exc_info=True,
                )

            # In passive mode (another cortex owns the repo) we do NOT
            # start our own watcher or cluster engine. The daemon handles
            # both; our role is just to relay MCP queries against the
            # shared SQLite + graph snapshot.
            if not passive_mode:
                dispatcher = Dispatcher(
                    ParserEngine(),
                    MetadataEngine(storage, graph),
                    skill_loader,
                )
                watcher = FileWatcher(
                    repo_path=cfg.repo_path,
                    debounce_ms=cfg.watcher.debounce_ms,
                    ignore_patterns=cfg.watcher.ignore,
                    dispatcher=dispatcher,
                    storage=storage,
                    active_skills=cfg.skills,
                )
                watcher_task = asyncio.create_task(watcher.run(), name="cortex-watcher")

                await _start_clusters()
            readiness["stage"] = "ready"
            readiness["message"] = "ready (passive)" if passive_mode else "ready"

        async def _start_http_server_only():
            """Bind the HTTP port and start uvicorn so /api/status responds
            immediately. Cluster orchestrator gets wired in later via
            set_cluster_orchestrator() once skills are loaded."""
            nonlocal http_server, http_task
            if not with_http:
                return
            port, port_status = resolve_listen_port(
                preferred,
                our_repo_path=str(cfg.repo_path),
            )
            if port_status == "cortex_running":
                logging.getLogger(__name__).info(
                    "HTTP already running at http://127.0.0.1:%s (our cortex start) — MCP only in this process",
                    port,
                )
                return
            if port_status == "fallback":
                logging.getLogger(__name__).warning(
                    "Port %s in use; dashboard will use http://127.0.0.1:%s",
                    preferred, port,
                )
                if cfg.config_path:
                    try:
                        from core.daemon.pid_port import update_toml_port
                        if update_toml_port(Path(cfg.config_path), port):
                            cfg.daemon.port = port
                    except Exception as e:
                        logging.getLogger(__name__).warning(
                            "could not persist port to %s: %s",
                            cfg.config_path, e,
                        )
            http_server = HttpServer(
                port=port,
                storage=storage,
                skill_loader=skill_loader,
                graph_engine=graph,
                repo_path=cfg.repo_path,
                project_name=cfg.project_name,
                watcher_ignore=cfg.watcher.ignore,
                active_skills=cfg.skills,
                config_path=cfg.config_path,
            )
            # Expose readiness so /api/status can surface 'starting' vs 'ready'.
            http_server.set_readiness(readiness)
            http_task = asyncio.create_task(http_server.run(), name="cortex-http")
            readiness["stage"] = "http_ready"
            readiness["message"] = "http ready — waiting for skills"

        async def _start_clusters():
            nonlocal cluster_worker, cluster_consumer_task

            # ── cluster engine ─────────────────────────────────────────
            cluster_orchestrator = None
            if cfg.clusters.enabled:
                from core.clusters.orchestrator import ClusterOrchestrator
                from core.clusters.worker import ClusterWorker
                from core.http.event_bus import get_bus

                cluster_orchestrator = ClusterOrchestrator(
                    storage=storage, graph=graph, config=cfg,
                    skill_loader=skill_loader,
                )
                if http_server is not None:
                    http_server.set_cluster_orchestrator(cluster_orchestrator)
                cluster_worker = ClusterWorker()
                cluster_worker.set_rebuilder(
                    lambda path, reason: cluster_orchestrator.rebuild_for_file(path)
                )
                cluster_worker.start()

                bus = get_bus()
                cluster_queue = bus.subscribe()

                async def _consume_cluster_events():
                    try:
                        while True:
                            event = await cluster_queue.get()
                            if event.type == "SYMBOLS_UPDATED":
                                fp = (event.data or {}).get("file")
                                if fp:
                                    await cluster_worker.submit(fp)
                            elif event.type == "REINDEX_DONE":
                                cluster_worker._pool.submit(cluster_orchestrator.rebuild_all)
                    except asyncio.CancelledError:
                        pass
                    finally:
                        bus.unsubscribe(cluster_queue)

                cluster_consumer_task = asyncio.create_task(
                    _consume_cluster_events(), name="cortex-clusters-consume",
                )

                # First-boot sweep happens in the cluster worker pool so
                # the serve event loop isn't blocked.
                cluster_worker._pool.submit(cluster_orchestrator.rebuild_all)
                logging.getLogger(__name__).info(
                    "cluster engine started (initial sweep dispatched)"
                )

        async def on_config_change() -> None:
            active = read_active_skills(cfg.project_root)
            await mcp.reload_skills(active)
            if watcher is not None:
                await watcher.reload_with_diff(cfg.watcher.ignore)

        watch_task = asyncio.create_task(
            watch_project_config(cfg.project_root, on_config_change),
            name="cortex-mcp-config-watch",
        )

        # Kick off the heavy-init pipeline and start serving MCP in
        # parallel. The order matters: warmup_task starts first so it
        # gets a chance to begin schema/graph work, but `serve_stdio()`
        # is awaited next so MCP handshake responds immediately.
        warmup_task = asyncio.create_task(_background_warmup(), name="cortex-warmup")

        try:
            await mcp.serve_stdio()
        finally:
            warmup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await warmup_task
            watch_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watch_task
            if watcher is not None:
                watcher.stop()
                if watcher_task is not None:
                    with contextlib.suppress(asyncio.CancelledError):
                        await watcher_task
            if cluster_consumer_task is not None:
                cluster_consumer_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await cluster_consumer_task
            if cluster_worker is not None:
                await cluster_worker.stop()
            if http_server is not None:
                http_server.stop()
            if http_task is not None:
                http_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await http_task
        storage.stop()

    asyncio.run(run())


@main.command("dashboard")
@click.option("--config", default=None)
def dashboard(config):
    """Open the Cortex dashboard in a browser."""
    import webbrowser
    cfg = _load_config(config)
    url = f"http://localhost:{cfg.daemon.port}"
    console.print(f"Opening {url}")
    webbrowser.open(url)
