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

    def health_check(self) -> bool:
        return True

    def stop(self) -> None:
        pass
