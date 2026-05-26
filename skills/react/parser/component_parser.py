from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PropDefinition:
    name: str
    type: str = ""
    required: bool = True
    default: str | None = None


@dataclass
class HookUsage:
    name: str
    line: int


@dataclass
class ReactComponent:
    name: str
    file: Path
    line: int
    props: list[PropDefinition] = field(default_factory=list)
    hooks: list[HookUsage] = field(default_factory=list)
    children: list[str] = field(default_factory=list)    # JSX child component names
    is_default_export: bool = False
    is_async: bool = False


class ComponentParser:
    """Extracts React component definitions from parsed tree-sitter nodes."""

    def parse_from_symbols(self, symbols: list, file: Path) -> list[ReactComponent]:
        components = []
        for sym in symbols:
            if sym.type.value in ("function", "class") and self._looks_like_component(sym.name):
                components.append(ReactComponent(
                    name=sym.name,
                    file=file,
                    line=sym.line_start,
                ))
        return components

    def _looks_like_component(self, name: str) -> bool:
        return bool(name) and name[0].isupper()


@dataclass
class HookDefinition:
    name: str
    file: Path
    line: int
    dependencies: list[str] = field(default_factory=list)


class HookParser:
    """Extracts custom React hook definitions."""

    def parse_from_symbols(self, symbols: list, file: Path) -> list[HookDefinition]:
        hooks = []
        for sym in symbols:
            if sym.type.value == "function" and sym.name.startswith("use") and len(sym.name) > 3:
                hooks.append(HookDefinition(name=sym.name, file=file, line=sym.line_start))
        return hooks
