from abc import ABC, abstractmethod
from typing import TYPE_CHECKING


class Skill(ABC):
    name: str = ""
    version: str = "0.1.0"
    languages: list[str] = []
    file_patterns: list[str] = []

    @abstractmethod
    def register(self, core) -> None:
        """Called on load. Skill registers its watchers, enrichers, and tools."""

    async def on_file_change(self, event) -> None:
        """Called when a file matching file_patterns changes."""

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
