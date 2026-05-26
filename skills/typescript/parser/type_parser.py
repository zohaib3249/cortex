import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TsInterface:
    name: str
    file: Path
    line: int
    fields: list[dict] = field(default_factory=list)
    extends: list[str] = field(default_factory=list)


@dataclass
class TsTypeAlias:
    name: str
    file: Path
    line: int
    definition: str = ""


class TypeScriptTypeParser:
    def parse(
        self, path: Path, source: str
    ) -> tuple[list[TsInterface], list[TsTypeAlias], list[str]]:
        interfaces = []
        aliases = []
        exports = []

        for m in re.finditer(
            r"(?:export\s+)?interface\s+(\w+)(?:\s+extends\s+([\w,\s]+))?\s*\{([^}]*)\}",
            source,
            re.DOTALL,
        ):
            name = m.group(1)
            extends = [e.strip() for e in (m.group(2) or "").split(",") if e.strip()]
            body = m.group(3)
            fields = []
            for line in body.splitlines():
                fm = re.match(r"\s*(\w+)(\?)?:\s*(.+?);?\s*$", line.strip())
                if fm:
                    fields.append({
                        "name": fm.group(1),
                        "type": fm.group(3).strip(),
                        "optional": fm.group(2) == "?",
                    })
            interfaces.append(
                TsInterface(
                    name=name,
                    file=path,
                    line=source[: m.start()].count("\n") + 1,
                    fields=fields,
                    extends=extends,
                )
            )
            if "export" in source[max(0, m.start() - 10) : m.start()]:
                exports.append(name)

        for m in re.finditer(
            r"export\s+type\s+(\w+)\s*=\s*([^;]+);",
            source,
        ):
            aliases.append(
                TsTypeAlias(
                    name=m.group(1),
                    file=path,
                    line=source[: m.start()].count("\n") + 1,
                    definition=m.group(2).strip(),
                )
            )
            exports.append(m.group(1))

        for m in re.finditer(
            r"export\s+(?:async\s+)?(?:function|const|class)\s+(\w+)",
            source,
        ):
            if m.group(1) not in exports:
                exports.append(m.group(1))

        return interfaces, aliases, exports
