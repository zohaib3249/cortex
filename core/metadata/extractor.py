import ast
from pathlib import Path
from typing import Any

from core.parser.parse_result import ParseResult
from core.parser.symbol_interface import SymbolType
from .models import (
    FileMetadata, ClassMeta, MethodMeta, ImportMeta, ArgumentMeta, ReferenceMeta, ConstantMeta
)


class MetadataExtractor:
    """Converts a ParseResult into structured FileMetadata."""

    def extract(self, result: ParseResult) -> FileMetadata:
        if result.language == "python":
            return self._extract_python(result)
        return self._extract_generic(result)

    def _extract_python(self, result: ParseResult) -> FileMetadata:
        meta = FileMetadata(path=result.file_path, language="python")

        if result.raw_ast is None:
            return meta

        tree: ast.Module = result.raw_ast

        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.ClassDef):
                meta.classes.append(self._extract_class(node, result.file_path))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                meta.functions.append(self._extract_method(node, result.file_path, class_name=None))
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                meta.imports.extend(self._extract_import(node, result.file_path))
            elif isinstance(node, ast.Assign):
                meta.constants.extend(self._extract_constants(node, result.file_path))

        return meta

    def _extract_constants(self, node: ast.Assign, file: Path) -> list[ConstantMeta]:
        results = []
        for target in node.targets:
            if not isinstance(target, ast.Name):
                continue
            name = target.id
            if not self._looks_like_constant(name):
                continue
            value_repr = None
            try:
                value_repr = ast.unparse(node.value)[:120]
            except Exception:
                pass
            results.append(ConstantMeta(name=name, file=file, line=node.lineno, value_repr=value_repr))
        return results

    def _looks_like_constant(self, name: str) -> bool:
        if not name or name.startswith("_"):
            return False
        if name.isupper():
            return True
        return name in ("DEBUG", "TESTING", "ALLOWED_HOSTS")

    def _extract_class(self, node: ast.ClassDef, file: Path) -> ClassMeta:
        bases = []
        for b in node.bases:
            if isinstance(b, ast.Name):
                bases.append(b.id)
            elif isinstance(b, ast.Attribute):
                bases.append(f"{b.value.id}.{b.attr}" if isinstance(b.value, ast.Name) else b.attr)

        methods = []
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                methods.append(self._extract_method(child, file, class_name=node.name))

        return ClassMeta(
            name=node.name,
            file=file,
            line_start=node.lineno,
            line_end=node.end_lineno or node.lineno,
            bases=bases,
            docstring=ast.get_docstring(node),
            decorators=self._decorator_names(node),
            methods=methods,
        )

    def _extract_method(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        file: Path,
        class_name: str | None,
    ) -> MethodMeta:
        args = []
        for arg in node.args.args:
            if arg.arg == "self":
                continue
            type_str = None
            if arg.annotation:
                try:
                    type_str = ast.unparse(arg.annotation)
                except Exception:
                    pass
            args.append(ArgumentMeta(name=arg.arg, type=type_str))

        returns = None
        if node.returns:
            try:
                returns = ast.unparse(node.returns)
            except Exception:
                pass

        return MethodMeta(
            name=node.name,
            file=file,
            class_name=class_name,
            line_start=node.lineno,
            line_end=node.end_lineno or node.lineno,
            arguments=args,
            returns=returns,
            docstring=ast.get_docstring(node),
            decorators=self._decorator_names(node),
            is_async=isinstance(node, ast.AsyncFunctionDef),
            calls=self._extract_calls_from_node(node, file),
        )

    def _extract_calls_from_node(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        file: Path,
    ) -> list[ReferenceMeta]:
        calls: list[ReferenceMeta] = []
        for child in ast.walk(node):
            if not isinstance(child, ast.Call):
                continue
            symbol = self._call_symbol(child.func)
            if symbol:
                calls.append(ReferenceMeta(
                    file=file,
                    line=child.lineno,
                    symbol=symbol,
                    context="call",
                ))
        return calls

    def _call_symbol(self, func: ast.expr) -> str | None:
        if isinstance(func, ast.Name):
            return func.id
        if isinstance(func, ast.Attribute):
            return func.attr
        if isinstance(func, ast.Call):
            return self._call_symbol(func.func)
        return None

    def _extract_import(self, node: ast.Import | ast.ImportFrom, file: Path) -> list[ImportMeta]:
        results = []
        if isinstance(node, ast.Import):
            for alias in node.names:
                results.append(ImportMeta(
                    name=alias.asname or alias.name,
                    file=file,
                    line=node.lineno,
                    source_module=alias.name,
                    alias=alias.asname,
                ))
        else:
            module = node.module or ""
            for alias in node.names:
                results.append(ImportMeta(
                    name=alias.asname or alias.name,
                    file=file,
                    line=node.lineno,
                    source_module=module,
                    alias=alias.asname,
                ))
        return results

    def _decorator_names(self, node: Any) -> list[str]:
        names = []
        for d in node.decorator_list:
            if isinstance(d, ast.Name):
                names.append(d.id)
            elif isinstance(d, ast.Attribute):
                names.append(d.attr)
            elif isinstance(d, ast.Call):
                func = d.func
                if isinstance(func, ast.Name):
                    names.append(func.id)
                elif isinstance(func, ast.Attribute):
                    names.append(func.attr)
        return names

    def _extract_generic(self, result: ParseResult) -> FileMetadata:
        meta = FileMetadata(path=result.file_path, language=result.language)
        for sym in result.symbols:
            if sym.type == SymbolType.CLASS:
                meta.classes.append(ClassMeta(
                    name=sym.name,
                    file=sym.file,
                    line_start=sym.line_start,
                    line_end=sym.line_end,
                ))
            elif sym.type in (SymbolType.FUNCTION, SymbolType.METHOD):
                meta.functions.append(MethodMeta(
                    name=sym.name,
                    file=sym.file,
                    class_name=sym.parent,
                    line_start=sym.line_start,
                    line_end=sym.line_end,
                ))
        return meta
