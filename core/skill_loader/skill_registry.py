from .skill_interface import Skill


class SkillRegistry:
    def __init__(self):
        self._skills: dict[str, Skill] = {}

    def register(self, skill: Skill) -> None:
        self._skills[skill.name] = skill

    def unregister(self, name: str) -> None:
        self._skills.pop(name, None)

    def get(self, name: str) -> Skill | None:
        return self._skills.get(name)

    def all(self) -> list[Skill]:
        return list(self._skills.values())

    def all_tools(self) -> list:
        tools = []
        for skill in self._skills.values():
            tools.extend(skill.get_tools())
        return tools

    def names(self) -> list[str]:
        return list(self._skills.keys())

    def clear(self) -> None:
        self._skills.clear()
