import importlib
import logging
from pathlib import Path

from .skill_interface import Skill
from .skill_registry import SkillRegistry

logger = logging.getLogger(__name__)

_SKILLS_DIR = Path(__file__).parent.parent.parent / "skills"


class SkillLoader:
    def __init__(self, active_skills: list[str], core):
        self._active = active_skills
        self._core = core
        self.registry = SkillRegistry()

    async def load_all(self) -> None:
        for name in self._active:
            await self._load_skill(name)

    async def reload(self, active_skills: list[str]) -> None:
        """Stop current skills and load a new active set (hot reload)."""
        self.stop()
        self._active = list(active_skills)
        self.registry.clear()
        await self.load_all()

    async def _load_skill(self, name: str) -> None:
        skill_dir = _SKILLS_DIR / name
        if not skill_dir.exists():
            logger.warning(f"skill directory not found: {skill_dir}")
            return

        module_path = f"skills.{name}.skill"
        try:
            mod = importlib.import_module(module_path)
            skill_cls = getattr(mod, "SKILL_CLASS", None)
            if skill_cls is None:
                logger.warning(f"skill {name}: no SKILL_CLASS defined in skill.py")
                return

            skill: Skill = skill_cls()
            # `skill.register()` is synchronous CPU + I/O (graph hydration,
            # AST parsing, SQLite reads). Run it in a worker thread so the
            # asyncio event loop stays responsive — without this, calling
            # `cortex serve` from an MCP client times out on the
            # `initialize` handshake on large repos.
            import asyncio
            await asyncio.to_thread(skill.register, self._core)
            self.registry.register(skill)
            logger.info(f"skill loaded: {name} v{skill.version}")
        except ImportError as e:
            logger.error(f"failed to import skill {name}: {e}")
        except Exception as e:
            logger.error(f"error loading skill {name}: {e}", exc_info=True)

    def stop(self) -> None:
        for skill in self.registry.all():
            try:
                skill.stop()
            except Exception as e:
                logger.warning(f"error stopping skill {skill.name}: {e}")

    def get_all_tools(self) -> list:
        return self.registry.all_tools()

    def get_skill_status(self) -> list[dict]:
        return [
            {
                "name": s.name,
                "version": s.version,
                "healthy": s.health_check(),
                "tools": len(s.get_tools()),
            }
            for s in self.registry.all()
        ]
