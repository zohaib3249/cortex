import logging
from pathlib import Path
from .parse_result import ParseResult
from .symbol_interface import Symbol

logger = logging.getLogger(__name__)


class IncrementalParser:
    """
    Compares a new ParseResult against a cached one and returns only the
    symbols that were added, removed, or changed.
    """

    def diff(
        self, old: ParseResult | None, new: ParseResult
    ) -> tuple[list[Symbol], list[Symbol], list[Symbol]]:
        """Returns (added, removed, changed) symbol lists."""
        if old is None:
            return list(new.symbols), [], []

        old_map = {self._key(s): s for s in old.symbols}
        new_map = {self._key(s): s for s in new.symbols}

        added = [s for k, s in new_map.items() if k not in old_map]
        removed = [s for k, s in old_map.items() if k not in new_map]
        changed = [
            s for k, s in new_map.items()
            if k in old_map and not self._equal(old_map[k], s)
        ]

        return added, removed, changed

    def _key(self, sym: Symbol) -> str:
        return f"{sym.type.value}:{sym.parent or ''}:{sym.name}"

    def _equal(self, a: Symbol, b: Symbol) -> bool:
        return (
            a.line_start == b.line_start
            and a.line_end == b.line_end
            and a.docstring == b.docstring
            and a.decorators == b.decorators
        )
