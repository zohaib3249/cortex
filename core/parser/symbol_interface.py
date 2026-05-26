from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class SymbolType(str, Enum):
    CLASS = "class"
    FUNCTION = "function"
    METHOD = "method"
    VARIABLE = "variable"
    IMPORT = "import"
    MODULE = "module"


@dataclass
class Symbol:
    name: str
    type: SymbolType
    file: Path
    line_start: int
    line_end: int
    parent: str | None = None      # enclosing class name if method
    docstring: str | None = None
    decorators: list[str] = field(default_factory=list)
    raw_node: object = field(default=None, repr=False, compare=False)
