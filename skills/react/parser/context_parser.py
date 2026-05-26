import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ContextDef:
    name: str
    file: Path
    line: int
    default_value: str = ""


@dataclass
class ContextUsage:
    context_name: str
    hook: str           # "useContext" or custom
    file: Path
    line: int


class ContextParser:
    """Detects React Context definitions and usage."""

    def parse_from_source(self, source: str, file: Path) -> tuple[list[ContextDef], list[ContextUsage]]:
        defs: list[ContextDef] = []
        usages: list[ContextUsage] = []

        # createContext(...)
        for i, line in enumerate(source.splitlines(), 1):
            m = re.search(r'(?:const|let|var)\s+(\w+Context)\s*=\s*createContext\s*\(', line)
            if m:
                defs.append(ContextDef(name=m.group(1), file=file, line=i))

            # useContext(XxxContext)
            m2 = re.search(r'useContext\s*\(\s*(\w+Context)\s*\)', line)
            if m2:
                usages.append(ContextUsage(context_name=m2.group(1), hook="useContext", file=file, line=i))

        return defs, usages
