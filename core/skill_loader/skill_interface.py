from abc import ABC, abstractmethod
from typing import TYPE_CHECKING


class Skill(ABC):
    name: str = ""
    version: str = "0.1.0"
    languages: list[str] = []
    file_patterns: list[str] = []
    # Paths this skill should NEVER index (build output, generated code, vendor caches).
    # Merged into the consolidated cortexignore at init/sync time.
    default_ignores: list[str] = []

    @abstractmethod
    def register(self, core) -> None:
        """Called on load. Skill registers its watchers, enrichers, and tools."""

    async def on_file_change(self, event) -> None:
        """Called when a file matching file_patterns changes."""

    async def on_file_deleted(self, event) -> None:
        """Called when a watched file is deleted. Override to clean skill indexes."""

    def get_tools(self) -> list:
        """Returns MCP tool definitions for this skill."""
        return []

    def get_enrichers(self) -> list:
        """Returns graph enricher objects."""
        return []

    def get_cluster_seeders(self, storage, graph) -> list:
        """Return Clusterer instances this skill contributes to the cluster
        engine. Default: none. Skills that have framework-specific feature
        clusters (e.g. Django's viewset/apiview/model-usage seeders) override.

        The orchestrator calls this once at sweep time, after the skill is
        loaded and its persisted state is restored. `storage` and `graph`
        are passed so seeders that need either can be wired uniformly.
        """
        return []

    def discover_apps(self) -> list:
        """Return App descriptors this skill recognizes in the project.

        Each entry is a dict {name, path} where `name` is the app's
        cluster name (e.g. 'apps.users') and `path` is the absolute
        directory root. The hierarchy builder uses these as the level-2
        parents for feature clusters whose files live under that path.

        Default: skills declare no apps. User-defined globs in cortex.toml
        `[clusters] apps = [...]` override this list when set.
        """
        return []

    def health_check(self) -> bool:
        return True

    def stop(self) -> None:
        pass
