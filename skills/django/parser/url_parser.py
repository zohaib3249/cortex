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
    # When view_name == "include", this carries the included module path so
    # downstream chain resolution can stitch the URL prefix onto the real
    # routes defined in that module. e.g. include("apps.users.urls") →
    # include_target = "apps.users.urls".
    include_target: str | None = None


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
            # Bare include() — no enclosing path() prefix. Record the module
            # so a future chain-resolution pass can still find it.
            if node.args and isinstance(node.args[0], ast.Constant):
                config.includes.append(str(node.args[0].value))
            return

        if func_name not in ("path", "re_path", "url"):
            return

        pattern = ""
        view_name = ""
        url_name = None
        include_target: str | None = None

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
                inner_name = (
                    func2.attr if isinstance(func2, ast.Attribute)
                    else (func2.id if isinstance(func2, ast.Name) else "")
                )
                view_name = inner_name
                # Special case: path("api/users/", include("apps.users.urls"))
                # — capture the include target so chain_builder can follow it.
                if inner_name == "include" and view_arg.args:
                    arg0 = view_arg.args[0]
                    if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                        include_target = arg0.value
                    # include([...]) form — list of patterns — uncommon, skip
                    # for now (chain_builder treats include_target=None as a
                    # dead-end and just emits the URL with view='include').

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
                include_target=include_target,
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
