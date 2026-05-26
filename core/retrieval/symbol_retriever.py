from .query_models import ContextItem


class SymbolRetriever:
    """Exact symbol lookups from metadata storage."""

    def __init__(self, storage):
        self._storage = storage

    def find(self, name: str, file_filter: str | None = None) -> list[ContextItem]:
        results = self._storage.symbols.find_symbol(name, file_filter)
        return [
            ContextItem(
                type="symbol",
                label=f"{r.get('type', 'symbol')}:{r.get('name', name)}",
                content=r,
                token_estimate=self._estimate(r),
            )
            for r in results
        ]

    def find_usages(self, name: str) -> list[ContextItem]:
        results = self._storage.symbols.find_usages(name)
        return [
            ContextItem(
                type="usage",
                label=f"usage:{r.get('from_symbol')} in {r.get('from_file', '?')}",
                content=r,
                token_estimate=50,
            )
            for r in results
        ]

    def get_file(self, path: str) -> ContextItem | None:
        result = self._storage.symbols.get_file_metadata(path)
        if result is None:
            return None
        return ContextItem(
            type="file",
            label=f"file:{path}",
            content=result,
            token_estimate=self._estimate(result),
        )

    def _estimate(self, obj) -> int:
        import json
        return max(1, len(json.dumps(obj, default=str)) // 4)
