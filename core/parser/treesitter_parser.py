import logging
from pathlib import Path

from .symbol_interface import Symbol, SymbolType
from .parse_result import ParseResult

logger = logging.getLogger(__name__)


class TreeSitterParser:
    """Parses JS/TS/JSX/TSX using tree-sitter."""

    def __init__(self):
        self._parsers: dict[str, object] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        try:
            import tree_sitter_python as tspython
            import tree_sitter_javascript as tsjs
            import tree_sitter_typescript as tsts
            from tree_sitter import Language, Parser

            self._py_parser = Parser(Language(tspython.language()))
            self._js_parser = Parser(Language(tsjs.language()))
            self._ts_parser = Parser(Language(tsts.language_typescript()))
            self._tsx_parser = Parser(Language(tsts.language_tsx()))
            self._Language = Language
            self._loaded = True
        except ImportError as e:
            logger.warning(f"tree-sitter not available: {e}. JS/TS parsing disabled.")
            self._loaded = True  # don't retry

    def _get_parser(self, language: str):
        self._ensure_loaded()
        return {
            "javascript": getattr(self, "_js_parser", None),
            "typescript": getattr(self, "_ts_parser", None),
            "tsx": getattr(self, "_tsx_parser", None),
        }.get(language)

    def parse(self, path: Path, source: str, language: str) -> ParseResult:
        self._ensure_loaded()
        parser = self._get_parser(language)

        if parser is None:
            return ParseResult(
                file_path=path,
                language=language,
                symbols=[],
                parse_error="tree-sitter parser not available",
                source=source,
            )

        try:
            tree = parser.parse(source.encode("utf-8"))
        except Exception as e:
            return ParseResult(
                file_path=path,
                language=language,
                symbols=[],
                parse_error=str(e),
                source=source,
            )

        symbols = self._extract_symbols(tree.root_node, path, source)
        return ParseResult(
            file_path=path,
            language=language,
            symbols=symbols,
            raw_ast=tree,
            source=source,
        )

    def _extract_symbols(self, node, path: Path, source: str) -> list[Symbol]:
        symbols: list[Symbol] = []
        self._walk(node, path, source, symbols, parent=None)
        return symbols

    def _walk(self, node, path: Path, source: str, symbols: list[Symbol], parent: str | None) -> None:
        if node.type in ("function_declaration", "function_expression", "arrow_function",
                         "method_definition"):
            name = self._node_name(node, source)
            if name:
                sym_type = SymbolType.METHOD if parent else SymbolType.FUNCTION
                symbols.append(Symbol(
                    name=name,
                    type=sym_type,
                    file=path,
                    line_start=node.start_point[0] + 1,
                    line_end=node.end_point[0] + 1,
                    parent=parent,
                ))

        elif node.type == "class_declaration":
            name = self._node_name(node, source)
            if name:
                symbols.append(Symbol(
                    name=name,
                    type=SymbolType.CLASS,
                    file=path,
                    line_start=node.start_point[0] + 1,
                    line_end=node.end_point[0] + 1,
                    parent=parent,
                ))
                for child in node.children:
                    self._walk(child, path, source, symbols, parent=name)
                return

        elif node.type in ("import_statement", "import_declaration"):
            symbols.append(Symbol(
                name=self._import_name(node, source),
                type=SymbolType.IMPORT,
                file=path,
                line_start=node.start_point[0] + 1,
                line_end=node.end_point[0] + 1,
                parent=parent,
            ))

        for child in node.children:
            self._walk(child, path, source, symbols, parent=parent)

    def _node_name(self, node, source: str) -> str | None:
        for child in node.children:
            if child.type == "identifier":
                return source[child.start_byte:child.end_byte]
        return None

    def _import_name(self, node, source: str) -> str:
        return source[node.start_byte:node.end_byte].split("\n")[0][:80]
