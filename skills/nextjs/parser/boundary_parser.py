import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class BoundaryMarker:
    kind: str  # client | server
    file: Path
    line: int


class BoundaryParser:
    def parse(self, path: Path, source: str) -> list[BoundaryMarker]:
        markers = []
        for m in re.finditer(r"""['"]use client['"]""", source):
            markers.append(
                BoundaryMarker(
                    kind="client",
                    file=path,
                    line=source[: m.start()].count("\n") + 1,
                )
            )
        for m in re.finditer(r"""['"]use server['"]""", source):
            markers.append(
                BoundaryMarker(
                    kind="server",
                    file=path,
                    line=source[: m.start()].count("\n") + 1,
                )
            )
        return markers
