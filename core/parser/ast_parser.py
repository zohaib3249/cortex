import ast
import logging
from pathlib import Path

from .symbol_interface import Symbol, SymbolType
from .parse_result import ParseResult

logger = logging.getLogger(__name__)


def _get_docstring(node: ast.AST) -> str | None:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
        return ast.get_docstring(node)
    return None


def _decorator_names(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> list[str]:
    names = []
    for d in node.decorator_list:
        if isinstance(d, ast.Name):
            names.append(d.id)
        elif isinstance(d, ast.Attribute):
            names.append(f"{d.value.id}.{d.attr}" if isinstance(d.value, ast.Name) else d.attr)
        elif isinstance(d, ast.Call):
            func = d.func
            if isinstance(func, ast.Name):
                names.append(func.id)
            elif isinstance(func, ast.Attribute):
                names.append(func.attr)
    return names


class PythonAstParser:
    def parse(self, path: Path, source: str) -> ParseResult:
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as e:
            return ParseResult(
                file_path=path,
                language="python",
                symbols=[],
                parse_error=str(e),
                source=source,
            )

        symbols: list[Symbol] = []
        self._walk(tree, path, symbols, parent=None)

        return ParseResult(
            file_path=path,
            language="python",
            symbols=symbols,
            raw_ast=tree,
            source=source,
        )

    def _walk(
        self,
        node: ast.AST,
        path: Path,
        symbols: list[Symbol],
        parent: str | None,
    ) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                sym = Symbol(
                    name=child.name,
                    type=SymbolType.CLASS,
                    file=path,
                    line_start=child.lineno,
                    line_end=child.end_lineno or child.lineno,
                    parent=parent,
                    docstring=_get_docstring(child),
                    decorators=_decorator_names(child),
                    raw_node=child,
                )
                symbols.append(sym)
                self._walk(child, path, symbols, parent=child.name)

            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                sym_type = SymbolType.METHOD if parent else SymbolType.FUNCTION
                sym = Symbol(
                    name=child.name,
                    type=sym_type,
                    file=path,
                    line_start=child.lineno,
                    line_end=child.end_lineno or child.lineno,
                    parent=parent,
                    docstring=_get_docstring(child),
                    decorators=_decorator_names(child),
                    raw_node=child,
                )
                symbols.append(sym)
                self._walk(child, path, symbols, parent=parent)

            elif isinstance(child, (ast.Import, ast.ImportFrom)):
                if isinstance(child, ast.Import):
                    for alias in child.names:
                        symbols.append(Symbol(
                            name=alias.asname or alias.name,
                            type=SymbolType.IMPORT,
                            file=path,
                            line_start=child.lineno,
                            line_end=child.lineno,
                            parent=parent,
                        ))
                else:
                    module = child.module or ""
                    for alias in child.names:
                        symbols.append(Symbol(
                            name=f"{module}.{alias.name}" if module else alias.name,
                            type=SymbolType.IMPORT,
                            file=path,
                            line_start=child.lineno,
                            line_end=child.lineno,
                            parent=parent,
                        ))
            else:
                self._walk(child, path, symbols, parent=parent)
