import sys
import tomllib
from pathlib import Path
from dataclasses import dataclass, field


@dataclass
class DaemonConfig:
    port: int = 7070
    log_level: str = "info"
    pid_file: str = ".cortex/cortex.pid"


@dataclass
class WatcherConfig:
    debounce_ms: int = 300
    ignore: list[str] = field(default_factory=list)


@dataclass
class StorageConfig:
    metadata_db: str = ".cortex/metadata.db"
    graph_db: str = ".cortex/graph/"
    vector_db: str = ".cortex/vectors/"


@dataclass
class RetrievalConfig:
    default_token_budget: int = 8000
    semantic_fallback: bool = True


@dataclass
class McpConfig:
    transport: str = "stdio"


@dataclass
class ClustersConfig:
    # Master switch — when off, the cluster worker never starts and no
    # cluster events fire. Tables still exist; data goes stale.
    enabled: bool = True
    # Per-clusterer toggles. `execution` is the must-have; pattern + change
    # are heavier and opt-in.
    execution: bool = True
    pattern: bool = False
    change: bool = False
    # How far back co-change clustering reads git history when `change`
    # is enabled and `cortex clusters analyze-git` is invoked.
    git_history_days: int = 90
    # App boundary globs (override of skill-declared apps).
    # Each entry is a path glob relative to repo_path. Matching directories
    # become an `app`-level cluster; feature clusters whose files live
    # under them get parented to the app. When empty (default), skills'
    # `discover_apps()` results are used.
    apps: list[str] = field(default_factory=list)


@dataclass
class RedundancyConfig:
    # When off, redundancy MCP tools (`check_impact`, `get_pattern`) are
    # NOT registered with the MCP server. Existing agent rules referencing
    # them will see a tool-not-found error — that's the emergency-disable
    # contract documented in the plan.
    enabled: bool = True


@dataclass
class CortexConfig:
    project_name: str = "unnamed"
    project_root: Path = field(default_factory=Path)
    repo_path: Path = field(default_factory=Path)
    config_path: Path = field(default_factory=Path)
    skills: list[str] = field(default_factory=list)
    daemon: DaemonConfig = field(default_factory=DaemonConfig)
    watcher: WatcherConfig = field(default_factory=WatcherConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    retrieval: RetrievalConfig = field(default_factory=RetrievalConfig)
    mcp: McpConfig = field(default_factory=McpConfig)
    clusters: ClustersConfig = field(default_factory=ClustersConfig)
    redundancy: RedundancyConfig = field(default_factory=RedundancyConfig)


def _resolve_project_path(project_root: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path.resolve()
    return (project_root / path).resolve()


def load_config(config_path: Path | None = None) -> CortexConfig:
    from core.config_paths import resolve_config

    config_path, project_root = resolve_config(config_path)

    with open(config_path, "rb") as f:
        raw = tomllib.load(f)

    project = raw.get("project", {})
    repo_path = _resolve_project_path(project_root, project.get("repo_path", "."))

    if not repo_path.exists():
        raise ValueError(f"repo_path '{repo_path}' does not exist")

    daemon_raw = raw.get("daemon", {})
    watcher_raw = raw.get("watcher", {})
    storage_raw = raw.get("storage", {})
    retrieval_raw = raw.get("retrieval", {})
    mcp_raw = raw.get("mcp", {})
    clusters_raw = raw.get("clusters", {})
    redundancy_raw = raw.get("redundancy", {})

    return CortexConfig(
        project_name=project.get("name", project_root.name),
        project_root=project_root,
        repo_path=repo_path,
        config_path=config_path,
        skills=raw.get("skills", {}).get("active", []),
        daemon=DaemonConfig(
            port=daemon_raw.get("port", 7070),
            log_level=daemon_raw.get("log_level", "info"),
            pid_file=str(_resolve_project_path(project_root, daemon_raw.get("pid_file", ".cortex/cortex.pid"))),
        ),
        watcher=WatcherConfig(
            debounce_ms=watcher_raw.get("debounce_ms", 300),
            ignore=watcher_raw.get("ignore", []),
        ),
        storage=StorageConfig(
            metadata_db=str(_resolve_project_path(project_root, storage_raw.get("metadata_db", ".cortex/metadata.db"))),
            graph_db=str(_resolve_project_path(project_root, storage_raw.get("graph_db", ".cortex/graph/"))),
            vector_db=str(_resolve_project_path(project_root, storage_raw.get("vector_db", ".cortex/vectors/"))),
        ),
        retrieval=RetrievalConfig(
            default_token_budget=retrieval_raw.get("default_token_budget", 8000),
            semantic_fallback=retrieval_raw.get("semantic_fallback", True),
        ),
        mcp=McpConfig(
            transport=mcp_raw.get("transport", "stdio"),
        ),
        clusters=ClustersConfig(
            enabled=clusters_raw.get("enabled", True),
            execution=clusters_raw.get("execution", True),
            pattern=clusters_raw.get("pattern", False),
            change=clusters_raw.get("change", False),
            git_history_days=clusters_raw.get("git_history_days", 90),
            apps=list(clusters_raw.get("apps", []) or []),
        ),
        redundancy=RedundancyConfig(
            enabled=redundancy_raw.get("enabled", True),
        ),
    )
