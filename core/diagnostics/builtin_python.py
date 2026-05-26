"""Syntax and basic undefined-name checks without external linters."""

import ast
from pathlib import Path

from .models import DiagnosticIssue


class _UndefinedVisitor(ast.NodeVisitor):
    def __init__(self, path: Path):
        self.path = path
        self.issues: list[DiagnosticIssue] = []
        self._scopes: list[set[str]] = [set()]

    def _scope(self) -> set[str]:
        return self._scopes[-1]

    def _push_scope(self, extra: set[str] | None = None) -> None:
        inherited = set(self._scope())
        if extra:
            inherited |= extra
        self._scopes.append(inherited)

    def _pop_scope(self) -> None:
        if len(self._scopes) > 1:
            self._scopes.pop()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._scope().add(alias.asname or alias.name.split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            self._scope().add(alias.asname or alias.name)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._define(node.name)
        args = {a.arg for a in node.args.args + node.args.kwonlyargs}
        if node.args.vararg:
            args.add(node.args.vararg.arg)
        if node.args.kwarg:
            args.add(node.args.kwarg.arg)
        self._push_scope(args | {node.name})
        self.generic_visit(node)
        self._pop_scope()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.visit_FunctionDef(node)  # type: ignore[arg-type]

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._define(node.name)
        self._push_scope({node.name})
        self.generic_visit(node)
        self._pop_scope()

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            self._collect_targets(target)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.target:
            self._collect_targets(node.target)
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        self._collect_targets(node.target)
        self.generic_visit(node)

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            if item.optional_vars:
                self._collect_targets(item.optional_vars)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self._define(node.name)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load) and node.id not in self._scope():
            if node.id.startswith("_") and not node.id.startswith("__"):
                return
            self.issues.append(
                DiagnosticIssue(
                    file=str(self.path),
                    line=node.lineno or 1,
                    column=node.col_offset + 1 if node.col_offset is not None else 1,
                    message=f"Undefined name '{node.id}' (builtin static check)",
                    severity="error",
                    code="cortex:undefined-name",
                    category="undefined",
                    symbol=node.id,
                    source="builtin",
                )
            )

    def _define(self, name: str) -> None:
        self._scope().add(name)

    def _collect_targets(self, node: ast.AST) -> None:
        if isinstance(node, ast.Name):
            self._define(node.id)
        elif isinstance(node, (ast.Tuple, ast.List)):
            for elt in node.elts:
                self._collect_targets(elt)
        elif isinstance(node, ast.Starred):
            self._collect_targets(node.value)


def builtin_python_diagnostics(path: Path) -> list[DiagnosticIssue]:
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return [
            DiagnosticIssue(
                file=str(path),
                line=1,
                message=str(e),
                severity="error",
                category="other",
                source="builtin",
            )
        ]

    issues: list[DiagnosticIssue] = []
    try:
        ast.parse(source, filename=str(path))
    except SyntaxError as e:
        issues.append(
            DiagnosticIssue(
                file=str(path),
                line=e.lineno or 1,
                column=(e.offset or 0) + 1,
                message=e.msg or "Syntax error",
                severity="error",
                code="cortex:syntax-error",
                category="syntax",
                source="builtin",
            )
        )
        return issues

    visitor = _UndefinedVisitor(path)
    visitor.visit(ast.parse(source, filename=str(path)))
    return visitor.issues
