from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class DiagnosticIssue:
    file: str
    line: int
    message: str
    severity: str = "error"  # error | warning | info | hint
    column: int = 1
    end_line: int | None = None
    end_column: int | None = None
    code: str | None = None
    rule: str | None = None
    category: str | None = None  # undefined | import | type | syntax | lint | other
    source: str = "builtin"  # pyright | ruff | pylint | tsc | builtin
    symbol: str | None = None
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)
