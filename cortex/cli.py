import asyncio
import logging
import os
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table

console = Console()


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
        datefmt="%H:%M:%S",
        level=getattr(logging, level.upper(), logging.INFO),
        stream=sys.stderr,
    )


def _load_config(config_path: str | None = None):
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from core.daemon.bootstrap import load_config
    p = Path(config_path) if config_path else None
    return load_config(p)


@click.group()
def main():
    """Cortex — Semantic infrastructure for AI coding agents."""


@main.command()
@click.option("--config", default=None, help="Path to cortex.toml")
def start(config):
    """Start the Cortex daemon."""
    cfg = _load_config(config)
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
def stop(config):
    """Stop a running Cortex daemon."""
    import signal
    cfg = _load_config(config)
    from core.daemon.pid import PidFile
    pid_file = PidFile(cfg.daemon.pid_file)
    pid = pid_file.read()
    if pid is None or not pid_file.is_running():
        console.print("[yellow]cortexd is not running[/yellow]")
        return
    os.kill(pid, signal.SIGTERM)
    console.print(f"[green]Sent SIGTERM to cortexd (PID {pid})[/green]")


@main.command()
@click.option("--config", default=None)
def status(config):
    """Show Cortex daemon status and statistics."""
    import httpx
    cfg = _load_config(config)
    try:
        r = httpx.get(f"http://localhost:{cfg.daemon.port}/api/status", timeout=3)
        data = r.json()
        console.print(f"[bold green]● cortexd running[/bold green]")
        console.print(f"  uptime: {data.get('uptime_s', '?')}s")
        console.print(f"  project: {data.get('project_name', '?')}")
        console.print(f"  repo:    {data.get('repo_path', '?')}")
        console.print(f"  files:   {data.get('files', 0)}")
        console.print(f"  symbols: {data.get('symbols', 0)}")
        console.print(f"  graph:   {data.get('graph_nodes', 0)} nodes, {data.get('graph_edges', 0)} edges")

        skills = data.get("skills", [])
        if skills:
            t = Table("Skill", "Version", "Healthy", "Tools")
            for s in skills:
                t.add_row(s["name"], s["version"], "✓" if s["healthy"] else "✗", str(s["tools"]))
            console.print(t)
    except Exception:
        from core.daemon.pid import PidFile
        pid_file = PidFile(cfg.daemon.pid_file)
        if pid_file.is_running():
            console.print("[yellow]cortexd running but HTTP not responding[/yellow]")
        else:
            console.print("[red]● cortexd not running[/red]")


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
def init():
    """Initialize Cortex in the current repository."""
    cwd = Path.cwd()
    cortex_dir = cwd / ".cortex"
    toml_path = cwd / "cortex.toml"

    if toml_path.exists():
        console.print("[yellow]cortex.toml already exists[/yellow]")
    else:
        template = (Path(__file__).parent.parent / "cortex.toml").read_text()
        content = template.replace('name = "my-project"', f'name = "{cwd.name}"', 1)
        toml_path.write_text(content)
        console.print(f"[green]created[/green] {toml_path}")
        console.print(f"[dim]Watching project:[/dim] {cwd.resolve()}")

    cortex_dir.mkdir(exist_ok=True)
    (cortex_dir / "logs").mkdir(exist_ok=True)
    console.print(f"[green]created[/green] {cortex_dir}")
    console.print("\n[bold]Run [cyan]cortex start[/cyan] to begin.[/bold]")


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
    available = [p.name for p in (Path(__file__).parent.parent / "skills").iterdir() if p.is_dir()]
    t = Table("Skill", "Status", "Version")
    for name in sorted(set(available) | {s["name"] for s in active}):
        match = next((s for s in active if s["name"] == name), None)
        if match:
            t.add_row(name, "active", match.get("version", "?"))
        else:
            t.add_row(name, "available", "—")
    console.print(t)
    console.print("\nTo activate: add skill name to [cyan]skills.active[/cyan] in cortex.toml and run [cyan]cortex restart[/cyan]")


main.add_command(skills)


@main.command("reindex")
@click.option("--full", is_flag=True, default=False)
@click.option("--config", default=None)
def reindex(full, config):
    """Reindex the repository."""
    cfg = _load_config(config)
    _setup_logging(cfg.daemon.log_level)

    sys.path.insert(0, str(Path(__file__).parent.parent))
    from core.storage.storage_manager import StorageManager
    from core.parser.parser_engine import ParserEngine
    from core.metadata.metadata_engine import MetadataEngine
    from core.graph.graph_engine import GraphEngine
    from core.parser.language_registry import language_for
    from core.watcher.ignore_rules import IgnoreRules

    async def run():
        storage = StorageManager(cfg.storage)
        await storage.initialize()
        graph = GraphEngine(cfg.storage)
        graph.initialize()
        parser = ParserEngine()
        meta_engine = MetadataEngine(storage, graph)
        ignore = IgnoreRules(cfg.watcher.ignore, cfg.repo_path)

        repo = cfg.repo_path
        files = [
            p for p in repo.rglob("*")
            if p.is_file() and language_for(p) is not None
            and not ignore.should_ignore(p)
        ]
        if full:
            console.print("[yellow]Full reindex — processing all files[/yellow]")
        console.print(f"Indexing {len(files)} files...")
        for f in files:
            result = parser.parse(f)
            if result:
                meta_engine.process(result)
        stats = storage.stats()
        gstats = graph.stats()
        console.print(
            f"[green]Done[/green] — {stats['files']} files, {stats['symbols']} symbols, "
            f"{gstats['nodes']} graph nodes, {gstats['edges']} edges"
        )
        storage.stop()

    asyncio.run(run())


@main.command("serve")
@click.option("--config", default=None)
def serve(config):
    """Serve MCP over stdio (for AI agent integration)."""
    cfg = _load_config(config)
    _setup_logging("warning")

    sys.path.insert(0, str(Path(__file__).parent.parent))
    from core.storage.storage_manager import StorageManager
    from core.skill_loader.skill_loader import SkillLoader
    from core.skill_loader.loader_core import LoaderCore
    from core.graph.graph_engine import GraphEngine
    from core.mcp.mcp_server import McpServer

    async def run():
        storage = StorageManager(cfg.storage)
        await storage.initialize()
        graph = GraphEngine(cfg.storage)
        graph.initialize()
        core = LoaderCore(cfg, storage, graph)
        skill_loader = SkillLoader(cfg.skills, core)
        await skill_loader.load_all()
        server = McpServer(storage=storage, skill_loader=skill_loader, transport="stdio")
        await server.serve_stdio()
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
