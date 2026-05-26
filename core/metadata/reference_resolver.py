import ast
import logging
from pathlib import Path

from .models import FileMetadata, ReferenceMeta

logger = logging.getLogger(__name__)


class ReferenceResolver:
    """
    Resolves cross-file call references.
    Scans AST call nodes and maps them to known method metadata.
    """

    def resolve(self, meta: FileMetadata, known: dict[str, FileMetadata]) -> None:
        if meta.language != "python":
            return

        for method in meta.all_methods():
            try:
                self._resolve_method_calls(method, meta, known)
            except Exception as e:
                logger.debug(f"reference resolution error in {method.name}: {e}")

    def _resolve_method_calls(self, method, meta: FileMetadata, known: dict[str, FileMetadata]) -> None:
        if method.name not in self._get_source_cache(meta):
            return

        for file_meta in known.values():
            for other_method in file_meta.all_methods():
                for call in other_method.calls:
                    if call.symbol == method.name and str(call.file) == str(meta.path):
                        ref = ReferenceMeta(
                            file=file_meta.path,
                            line=call.line,
                            symbol=other_method.name,
                        )
                        if not self._already_in(ref, method.called_by):
                            method.called_by.append(ref)

    def _already_in(self, ref: ReferenceMeta, refs: list[ReferenceMeta]) -> bool:
        return any(
            r.file == ref.file and r.line == ref.line and r.symbol == ref.symbol
            for r in refs
        )

    def _get_source_cache(self, meta: FileMetadata) -> set[str]:
        names: set[str] = set()
        for cls in meta.classes:
            names.add(cls.name)
            for m in cls.methods:
                names.add(m.name)
        for f in meta.functions:
            names.add(f.name)
        return names
