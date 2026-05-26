import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ApiViewClass:
    name: str
    file: Path
    line: int
    bases: list[str] = field(default_factory=list)
    http_methods: list[str] = field(default_factory=list)
    permission_classes: list[str] = field(default_factory=list)
    authentication_classes: list[str] = field(default_factory=list)
    methods_detail: list[dict] = field(default_factory=list)


@dataclass
class FunctionView:
    name: str
    file: Path
    line: int
    methods: list[str] = field(default_factory=list)
    decorators: list[str] = field(default_factory=list)
    docstring: str | None = None


APIVIEW_BASES = {"APIView", "GenericAPIView"}
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}


class ApiViewParser:
    def parse(self, tree: ast.Module, file: Path) -> tuple[list[ApiViewClass], list[FunctionView]]:
        classes = []
        functions = []
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.ClassDef) and self._is_apiview(node):
                classes.append(self._extract_class(node, file))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fv = self._extract_function_view(node, file)
                if fv:
                    functions.append(fv)
        return classes, functions

    def _is_apiview(self, node: ast.ClassDef) -> bool:
        for base in node.bases:
            name = self._name(base)
            if name and any(name.endswith(b) for b in APIVIEW_BASES):
                return True
        return False

    def _extract_class(self, node: ast.ClassDef, file: Path) -> ApiViewClass:
        av = ApiViewClass(
            name=node.name,
            file=file,
            line=node.lineno,
            bases=[self._name(b) for b in node.bases if self._name(b)],
        )
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Assign):
                self._class_attr(child, av)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if child.name in HTTP_METHODS:
                    av.http_methods.append(child.name.upper())
                    av.methods_detail.append({
                        "name": child.name,
                        "line": child.lineno,
                        "docstring": ast.get_docstring(child),
                        "decorators": self._dec_names(child),
                    })
        return av

    def _extract_function_view(self, node: ast.FunctionDef | ast.AsyncFunctionDef, file: Path) -> FunctionView | None:
        methods = []
        decs = self._dec_names(node)
        for d in decs:
            if d.startswith("api_view") or d == "api_view":
                for kw in []:
                    pass
            if d in ("require_http_methods", "require_GET", "require_POST"):
                methods.append("RESTRICTED")
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name):
                if dec.func.id == "api_view":
                    for arg in dec.args:
                        if isinstance(arg, (ast.List, ast.Tuple)):
                            for elt in arg.elts:
                                if isinstance(elt, ast.Constant):
                                    methods.append(str(elt.value).upper())
        if not methods and not any("api_view" in d for d in decs):
            return None
        return FunctionView(
            name=node.name,
            file=file,
            line=node.lineno,
            methods=methods or ["GET"],
            decorators=decs,
            docstring=ast.get_docstring(node),
        )

    def _class_attr(self, node: ast.Assign, av: ApiViewClass) -> None:
        if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            return
        attr = node.targets[0].id
        if attr == "permission_classes":
            av.permission_classes = self._name_list(node.value)
        elif attr == "authentication_classes":
            av.authentication_classes = self._name_list(node.value)

    def _name_list(self, node: ast.expr) -> list[str]:
        if isinstance(node, (ast.List, ast.Tuple)):
            return [self._name(elt) for elt in node.elts if self._name(elt)]
        return []

    def _dec_names(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
        names = []
        for dec in node.decorator_list:
            n = self._name(dec)
            if isinstance(dec, ast.Call):
                n = self._name(dec.func)
            if n:
                names.append(n)
        return names

    def _name(self, node) -> str | None:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return f"{node.value.id}.{node.attr}" if isinstance(node.value, ast.Name) else node.attr
        if isinstance(node, ast.Call):
            return self._name(node.func)
        return None
