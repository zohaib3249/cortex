import ast
from dataclasses import dataclass
from pathlib import Path


@dataclass
class DecoratorInfo:
    name: str
    full_name: str
    symbol: str       # decorated function/class name
    file: Path
    line: int
    args: list[str] = None

    def __post_init__(self):
        if self.args is None:
            self.args = []


# Decorators with semantic meaning we track explicitly
SEMANTIC_DECORATORS = {
    "property", "classmethod", "staticmethod", "abstractmethod",
    "dataclass", "override",
    # Django
    "login_required", "permission_required", "csrf_exempt", "api_view",
    "action",
    # Celery
    "task", "shared_task", "periodic_task",
    # pytest
    "pytest.fixture", "pytest.mark",
    # FastAPI
    "app.get", "app.post", "app.put", "app.delete", "router.get", "router.post",
}


class DecoratorParser:
    """Extracts decorator information with semantic awareness."""

    def parse(self, tree: ast.Module, file: Path) -> list[DecoratorInfo]:
        results: list[DecoratorInfo] = []
        self._walk(tree, file, results)
        return results

    def _walk(self, node: ast.AST, file: Path, results: list) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for dec in child.decorator_list:
                    info = self._extract(dec, child.name, file, child.lineno)
                    if info:
                        results.append(info)
                self._walk(child, file, results)
            else:
                self._walk(child, file, results)

    def _extract(self, dec: ast.expr, symbol: str, file: Path, line: int) -> DecoratorInfo | None:
        name = ""
        full_name = ""
        args: list[str] = []

        if isinstance(dec, ast.Name):
            name = full_name = dec.id
        elif isinstance(dec, ast.Attribute):
            name = dec.attr
            full_name = f"{dec.value.id}.{dec.attr}" if isinstance(dec.value, ast.Name) else dec.attr
        elif isinstance(dec, ast.Call):
            func = dec.func
            if isinstance(func, ast.Name):
                name = full_name = func.id
            elif isinstance(func, ast.Attribute):
                name = func.attr
                full_name = f"{func.value.id}.{func.attr}" if isinstance(func.value, ast.Name) else func.attr
            for arg in dec.args:
                try:
                    args.append(ast.unparse(arg))
                except Exception:
                    pass
        else:
            return None

        return DecoratorInfo(name=name, full_name=full_name, symbol=symbol, file=file, line=line, args=args)
