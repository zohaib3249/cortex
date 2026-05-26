import logging
from typing import TYPE_CHECKING

from .models import DiagnosticIssue
from .symbol_from_message import infer_category_and_symbol

if TYPE_CHECKING:
    from core.storage.repositories.symbol_repository import SymbolRepository

logger = logging.getLogger(__name__)


class DiagnosticEnricher:
    """Attach Cortex index context: definitions, usages, imports."""

    def __init__(self, symbols: "SymbolRepository | None"):
        self._symbols = symbols

    def enrich(self, issue: DiagnosticIssue) -> DiagnosticIssue:
        cat, sym = infer_category_and_symbol(issue.message, issue.code)
        if issue.category is None:
            issue.category = cat
        if issue.symbol is None:
            issue.symbol = sym

        if not self._symbols or not issue.symbol:
            return issue

        name = issue.symbol
        ctx: dict = {}

        definitions = self._find_definitions(name)
        if definitions:
            ctx["defined_in_project"] = definitions
            ctx["is_undefined_in_project"] = False
        elif issue.category == "undefined":
            ctx["defined_in_project"] = []
            ctx["is_undefined_in_project"] = True

        usages = self._symbols.find_usages(name)
        if usages:
            ctx["references_in_project"] = usages[:30]

        imports = self._find_imports_of(name, issue.file)
        if imports:
            ctx["imports_in_file"] = imports

        importers = self._files_importing_module(name)
        if importers:
            ctx["imported_by_files"] = importers[:20]

        if issue.category == "import" and not definitions:
            ctx["hint"] = (
                f"No indexed definition for '{name}'. Check PYTHONPATH, package layout, "
                "or add the module to the repo."
            )
        elif issue.category == "undefined" and definitions:
            other = [d for d in definitions if d.get("file") != issue.file]
            if other:
                ctx["hint"] = (
                    f"'{name}' is defined elsewhere — add import or fix typo. "
                    f"See defined_in_project."
                )
            else:
                ctx["hint"] = f"'{name}' may be used before assignment in this file."
        elif issue.category == "type":
            ctx["hint"] = (
                "Type mismatch — check annotations and call sites in references_in_project."
            )

        issue.context = ctx
        return issue

    def _find_definitions(self, name: str) -> list[dict]:
        out: list[dict] = []
        if not self._symbols:
            return out
        for sym in self._symbols.find_symbol(name):
            out.append({
                "kind": sym.get("type"),
                "name": sym.get("name"),
                "file": sym.get("file"),
                "line": sym.get("line_start"),
                "class": sym.get("class_name"),
            })
        try:
            rows = self._symbols._db.execute(
                "SELECT c.name, c.line, f.path FROM constants c"
                " JOIN files f ON f.id = c.file_id WHERE c.name=?",
                (name,),
            ).fetchall()
            for r in rows:
                out.append({
                    "kind": "constant",
                    "name": r["name"],
                    "file": r["path"],
                    "line": r["line"],
                })
        except Exception as e:
            logger.debug("constants lookup: %s", e)
        return out

    def _find_imports_of(self, name: str, file_path: str) -> list[dict]:
        if not self._symbols or not file_path:
            return []
        meta = self._symbols.get_file_metadata(file_path)
        if not meta:
            return []
        return [
            i for i in meta.get("imports", [])
            if i.get("name") == name or (i.get("source_module") or "").endswith(name)
        ]

    def _files_importing_module(self, module: str) -> list[str]:
        if not self._symbols:
            return []
        try:
            rows = self._symbols._db.execute(
                "SELECT DISTINCT f.path FROM imports i"
                " JOIN files f ON f.id = i.file_id"
                " WHERE i.source_module LIKE ? OR i.name=?",
                (f"%{module}%", module),
            ).fetchall()
            return [r["path"] for r in rows]
        except Exception:
            return []
