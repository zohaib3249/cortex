import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ReactContext:
    name: str
    file: Path
    line: int
    providers: list[str] = field(default_factory=list)
    consumers: list[str] = field(default_factory=list)


class ContextParser:
    """Detects React Context createContext, Provider, and useContext usage."""

    def parse_from_source(self, source: str, file: Path) -> list[ReactContext]:
        results = []
        for m in re.finditer(
            r"(?:const|let)\s+(\w+)\s*=\s*(?:React\.)?createContext\s*\(",
            source,
        ):
            name = m.group(1)
            line = source[: m.start()].count("\n") + 1
            providers = re.findall(rf"<{name}\.Provider\b", source)
            consumers = re.findall(rf"\buseContext\s*\(\s*{name}\s*\)", source)
            results.append(
                ReactContext(
                    name=name,
                    file=file,
                    line=line,
                    providers=providers,
                    consumers=consumers,
                )
            )
        return results
