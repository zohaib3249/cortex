from dataclasses import dataclass, field
from pathlib import Path
from .component_parser import PropDefinition


@dataclass
class PropTypesDef:
    component: str
    file: Path
    props: list[PropDefinition] = field(default_factory=list)


class PropParser:
    """
    Extracts props from TypeScript interfaces and PropTypes declarations.
    Works on raw source text since we're handling JS/TS files.
    """

    def parse_from_source(self, source: str, file: Path) -> list[PropTypesDef]:
        import re
        results = []

        # TypeScript: interface XxxProps { field: type }
        interface_pattern = re.compile(
            r'interface\s+(\w+Props)\s*\{([^}]+)\}', re.DOTALL
        )
        for m in interface_pattern.finditer(source):
            iface_name = m.group(1)
            body = m.group(2)
            props = self._parse_ts_interface_body(body)
            component_name = iface_name.replace("Props", "")
            results.append(PropTypesDef(component=component_name, file=file, props=props))

        return results

    def _parse_ts_interface_body(self, body: str) -> list[PropDefinition]:
        import re
        props = []
        for line in body.splitlines():
            line = line.strip()
            m = re.match(r'(\w+)(\?)?:\s*(.+?);?\s*$', line)
            if m:
                props.append(PropDefinition(
                    name=m.group(1),
                    type=m.group(3).strip(),
                    required=m.group(2) != "?",
                ))
        return props
