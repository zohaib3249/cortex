import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class ServerAction:
    name: str
    file: Path
    line: int
    is_async: bool = True


class ServerActionParser:
    def parse(self, path: Path, source: str) -> list[ServerAction]:
        if '"use server"' not in source and "'use server'" not in source:
            return []
        actions = []
        for m in re.finditer(
            r"(?:export\s+)?async\s+function\s+(\w+)\s*\(",
            source,
        ):
            actions.append(
                ServerAction(
                    name=m.group(1),
                    file=path,
                    line=source[: m.start()].count("\n") + 1,
                    is_async=True,
                )
            )
        for m in re.finditer(
            r"export\s+const\s+(\w+)\s*=\s*async\s*\(",
            source,
        ):
            actions.append(
                ServerAction(
                    name=m.group(1),
                    file=path,
                    line=source[: m.start()].count("\n") + 1,
                    is_async=True,
                )
            )
        return actions
