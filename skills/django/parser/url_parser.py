import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class UrlPattern:
    pattern: str
    view_name: str
    name: str | None = None
    namespace: str | None = None
    file: Path = None


@dataclass
class RouterRegistration:
    prefix: str
    viewset: str
    basename: str | None = None


@dataclass
class UrlConfig:
    file: Path
    patterns: list[UrlPattern] = field(default_factory=list)
    routers: list[RouterRegistration] = field(default_factory=list)
    includes: list[str] = field(default_factory=list)


class UrlParser:
    def parse(self, tree: ast.Module, file: Path) -> UrlConfig:
        config = UrlConfig(file=file)
        self._scan(tree, config, file)
        return config

    def _scan(self, node: ast.AST, config: UrlConfig, file: Path) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Assign):
                for target in child.targets:
                    if isinstance(target, ast.Name) and target.id == "urlpatterns":
                        if isinstance(child.value, (ast.List, ast.Tuple)):
                            for elt in child.value.elts:
                                self._extract_pattern(elt, config, file)
            elif isinstance(child, ast.Expr):
                if isinstance(child.value, ast.Call):
                    self._extract_router_call(child.value, config, file)
            self._scan(child, config, file)

    def _extract_pattern(self, node: ast.expr, config: UrlConfig, file: Path) -> None:
        if not isinstance(node, ast.Call):
            return
        func = node.func
        func_name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")

        if func_name == "include":
            if node.args and isinstance(node.args[0], ast.Constant):
                config.includes.append(str(node.args[0].value))
            return

        if func_name not in ("path", "re_path", "url"):
            return

        pattern = ""
        view_name = ""
        url_name = None

        if len(node.args) >= 1:
            try:
                pattern = ast.literal_eval(node.args[0])
            except Exception:
                pass
        if len(node.args) >= 2:
            view_arg = node.args[1]
            if isinstance(view_arg, ast.Attribute):
                view_name = f"{view_arg.value.id if isinstance(view_arg.value, ast.Name) else '?'}.{view_arg.attr}"
            elif isinstance(view_arg, ast.Name):
                view_name = view_arg.id
            elif isinstance(view_arg, ast.Call):
                func2 = view_arg.func
                view_name = f"{func2.value.id}.{func2.attr}" if isinstance(func2, ast.Attribute) else (func2.id if isinstance(func2, ast.Name) else "")

        for kw in node.keywords:
            if kw.arg == "name":
                try:
                    url_name = ast.literal_eval(kw.value)
                except Exception:
                    pass

        if pattern or view_name:
            config.patterns.append(UrlPattern(
                pattern=str(pattern),
                view_name=view_name,
                name=url_name,
                file=file,
            ))

    def _extract_router_call(self, node: ast.Call, config: UrlConfig, file: Path) -> None:
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "register"):
            return
        if len(node.args) < 2:
            return

        prefix = ""
        viewset = ""
        basename = None

        try:
            prefix = ast.literal_eval(node.args[0])
        except Exception:
            pass
        if isinstance(node.args[1], ast.Name):
            viewset = node.args[1].id
        for kw in node.keywords:
            if kw.arg == "basename":
                try:
                    basename = ast.literal_eval(kw.value)
                except Exception:
                    pass

        if prefix and viewset:
            config.routers.append(RouterRegistration(prefix=str(prefix), viewset=viewset, basename=basename))
