from dataclasses import dataclass, field
from pathlib import Path
from .symbol_interface import Symbol


@dataclass
class ParseResult:
    file_path: Path
    language: str
    symbols: list[Symbol]
    raw_ast: object = field(default=None, repr=False)
    source: str = field(default="", repr=False)
    parse_error: str | None = None

    @property
    def ok(self) -> bool:
        return self.parse_error is None
