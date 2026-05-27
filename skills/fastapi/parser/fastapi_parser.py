"""FastAPI/Flask parser — deep Python AST + regex analysis.

Handles:
- FastAPI: @router.get/post/put/patch/delete, APIRouter, FastAPI(), dependencies,
           Pydantic models, response_model, status_code, path params.
- Flask: @app.route, @bp.route, Blueprint, MethodView, request, jsonify.
- Starlette: direct route registration.

Uses stdlib ast for reliability, regex for decorators.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class RouteParam:
    name: str
    type: str
    required: bool = True
    default: str | None = None
    where: str = "path"  # path|query|body|header|cookie


@dataclass
class RouteInfo:
    method: str           # GET POST PUT PATCH DELETE
    path: str
    handler: str          # function name
    router_var: str       # the router/app variable name
    response_model: str | None = None
    status_code: int | None = None
    summary: str | None = None
    tags: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    params: list[RouteParam] = field(default_factory=list)
    file: str = ""
    line: int = 0
    framework: str = "fastapi"


@dataclass
class PydanticModel:
    name: str
    bases: list[str] = field(default_factory=list)
    fields: list[dict] = field(default_factory=list)  # {name, type, default, required}
    validators: list[str] = field(default_factory=list)
    config: dict = field(default_factory=dict)
    docstring: str | None = None
    file: str = ""
    line: int = 0


@dataclass
class RouterInfo:
    var_name: str
    prefix: str = ""
    tags: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    is_main_app: bool = False
    line: int = 0


@dataclass
class FastApiFileAnalysis:
    path: str
    framework: str = "fastapi"  # fastapi|flask|starlette
    imports: list[dict] = field(default_factory=list)
    routes: list[RouteInfo] = field(default_factory=list)
    routers: list[RouterInfo] = field(default_factory=list)
    pydantic_models: list[PydanticModel] = field(default_factory=list)
    dependencies: list[dict] = field(default_factory=list)  # Depends() usages
    middlewares: list[dict] = field(default_factory=list)
    has_app_instance: bool = False

    def to_dict(self) -> dict:
        import dataclasses
        return dataclasses.asdict(self)


_HTTP_METHODS = {"get", "post", "put", "patch", "delete", "options", "head", "websocket"}
_FLASK_METHODS = {"route", "get", "post", "put", "patch", "delete"}
_PYDANTIC_BASES = {"BaseModel", "BaseSettings", "SQLModel"}


class FastApiParser:
    def parse(self, path: Path, source: str) -> FastApiFileAnalysis:
        analysis = FastApiFileAnalysis(path=str(path))

        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError:
            return analysis

        # Detect framework
        analysis.framework = self._detect_framework(tree)

        # Imports
        analysis.imports = self._parse_imports(tree)

        # Routers / app instances
        analysis.routers = self._parse_routers(tree, source, str(path))
        analysis.has_app_instance = any(r.is_main_app for r in analysis.routers)

        # Routes (decorated functions)
        analysis.routes = self._parse_routes(tree, source, str(path), analysis.framework)

        # Pydantic models
        analysis.pydantic_models = self._parse_pydantic_models(tree, str(path))

        # Middlewares
        analysis.middlewares = self._parse_middlewares(tree, source)

        return analysis

    def _detect_framework(self, tree: ast.Module) -> str:
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if isinstance(node, ast.ImportFrom) and node.module:
                    if node.module.startswith("fastapi"):
                        return "fastapi"
                    if node.module == "flask":
                        return "flask"
                    if node.module.startswith("starlette"):
                        return "starlette"
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith("fastapi"):
                            return "fastapi"
                        if alias.name == "flask":
                            return "flask"
        return "fastapi"

    def _parse_imports(self, tree: ast.Module) -> list[dict]:
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imports.append({
                    "module": node.module,
                    "names": [a.name for a in node.names],
                    "line": node.lineno,
                })
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append({
                        "module": alias.name,
                        "names": [],
                        "line": node.lineno,
                    })
        return imports

    def _parse_routers(self, tree: ast.Module, source: str, file: str) -> list[RouterInfo]:
        routers = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            if not isinstance(node.value, ast.Call):
                continue
            func = node.value.func
            func_name = (
                func.id if isinstance(func, ast.Name)
                else func.attr if isinstance(func, ast.Attribute)
                else ""
            )
            if func_name not in ("APIRouter", "FastAPI", "Blueprint", "Flask"):
                continue
            var_names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if not var_names:
                continue
            prefix = ""
            tags: list[str] = []
            deps: list[str] = []
            for kw in node.value.keywords:
                if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                    prefix = str(kw.value.value)
                elif kw.arg == "tags":
                    tags = self._extract_str_list(kw.value)
                elif kw.arg == "dependencies":
                    deps = self._extract_depends(kw.value)
            routers.append(RouterInfo(
                var_name=var_names[0],
                prefix=prefix,
                tags=tags,
                dependencies=deps,
                is_main_app=func_name in ("FastAPI", "Flask"),
                line=node.lineno,
            ))
        return routers

    def _parse_routes(self, tree: ast.Module, source: str, file: str, framework: str) -> list[RouteInfo]:
        routes = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                route = self._extract_route_from_decorator(dec, node, file, framework)
                if route:
                    routes.append(route)
        return routes

    def _extract_route_from_decorator(
        self, dec: ast.expr, fn: ast.FunctionDef | ast.AsyncFunctionDef,
        file: str, framework: str,
    ) -> RouteInfo | None:
        if not isinstance(dec, ast.Call):
            return None
        func = dec.func
        if not isinstance(func, ast.Attribute):
            return None
        method = func.attr.lower()

        # Flask: @app.route('/path', methods=['GET','POST'])
        if framework == "flask" and method == "route":
            path = self._first_str_arg(dec)
            if path is None:
                return None
            methods = self._extract_flask_methods(dec)
            router_var = func.value.id if isinstance(func.value, ast.Name) else "app"
            for m in methods:
                return RouteInfo(
                    method=m, path=path, handler=fn.name,
                    router_var=router_var, file=file, line=fn.lineno, framework="flask",
                )

        if method not in _HTTP_METHODS and method not in _FLASK_METHODS:
            return None

        path = self._first_str_arg(dec)
        if path is None:
            return None

        router_var = func.value.id if isinstance(func.value, ast.Name) else "router"
        response_model = None
        status_code = None
        summary = None
        tags: list[str] = []
        deps: list[str] = []

        for kw in dec.keywords:
            if kw.arg == "response_model":
                response_model = self._node_to_str(kw.value)
            elif kw.arg == "status_code" and isinstance(kw.value, ast.Constant):
                status_code = int(kw.value.value)
            elif kw.arg == "summary" and isinstance(kw.value, ast.Constant):
                summary = str(kw.value.value)
            elif kw.arg == "tags":
                tags = self._extract_str_list(kw.value)
            elif kw.arg == "dependencies":
                deps = self._extract_depends(kw.value)

        params = self._parse_fn_params(fn)

        # Merge docstring as summary
        doc = ast.get_docstring(fn)
        if doc and not summary:
            summary = doc[:200]

        return RouteInfo(
            method=method.upper(),
            path=path,
            handler=fn.name,
            router_var=router_var,
            response_model=response_model,
            status_code=status_code,
            summary=summary,
            tags=tags,
            dependencies=deps,
            params=params,
            file=file,
            line=fn.lineno,
            framework=framework,
        )

    def _parse_fn_params(self, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[RouteParam]:
        params = []
        args = fn.args
        all_args = args.args + args.posonlyargs + args.kwonlyargs
        defaults_offset = len(all_args) - len(args.defaults)
        for i, arg in enumerate(all_args):
            if arg.arg in ("self", "cls"):
                continue
            type_str = self._node_to_str(arg.annotation) if arg.annotation else "Any"
            default = None
            required = True
            if i >= defaults_offset:
                d = args.defaults[i - defaults_offset]
                default = self._node_to_str(d)
                required = False
            # Classify: if type is Request/Response/Session skip; Depends() = dependency
            where = "path"
            if "Query" in type_str:
                where = "query"
            elif "Header" in type_str:
                where = "header"
            elif "Cookie" in type_str:
                where = "cookie"
            elif "Body" in type_str or "Form" in type_str or "File" in type_str:
                where = "body"
            elif "Depends" in (default or "") or "Depends" in type_str:
                where = "dependency"
            params.append(RouteParam(
                name=arg.arg, type=type_str, required=required,
                default=default, where=where,
            ))
        return params

    def _parse_pydantic_models(self, tree: ast.Module, file: str) -> list[PydanticModel]:
        models = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            bases = [self._node_to_str(b) for b in node.bases]
            if not any(b.split(".")[-1] in _PYDANTIC_BASES for b in bases):
                continue
            fields = []
            validators = []
            config: dict = {}
            for item in node.body:
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    default = self._node_to_str(item.value) if item.value else None
                    fields.append({
                        "name": item.target.id,
                        "type": self._node_to_str(item.annotation),
                        "default": default,
                        "required": item.value is None,
                    })
                elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for dec in item.decorator_list:
                        if "validator" in self._node_to_str(dec):
                            validators.append(item.name)
                elif isinstance(item, ast.ClassDef) and item.name == "Config":
                    for ci in item.body:
                        if isinstance(ci, ast.Assign):
                            for t in ci.targets:
                                if isinstance(t, ast.Name):
                                    config[t.id] = self._node_to_str(ci.value)
            models.append(PydanticModel(
                name=node.name,
                bases=bases,
                fields=fields[:60],
                validators=validators,
                config=config,
                docstring=ast.get_docstring(node),
                file=file,
                line=node.lineno,
            ))
        return models

    def _parse_middlewares(self, tree: ast.Module, source: str) -> list[dict]:
        middlewares = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute) and func.attr == "add_middleware":
                    mw = self._first_str_arg(node) or self._node_to_str(node.args[0]) if node.args else "?"
                    middlewares.append({"type": mw, "line": node.lineno})
        return middlewares[:20]

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _first_str_arg(self, call: ast.Call) -> str | None:
        if call.args and isinstance(call.args[0], ast.Constant):
            return str(call.args[0].value)
        return None

    def _extract_str_list(self, node: ast.expr) -> list[str]:
        if isinstance(node, (ast.List, ast.Tuple)):
            return [e.value for e in node.elts if isinstance(e, ast.Constant)]
        return []

    def _extract_depends(self, node: ast.expr) -> list[str]:
        if isinstance(node, (ast.List, ast.Tuple)):
            return [self._node_to_str(e) for e in node.elts]
        return []

    def _extract_flask_methods(self, call: ast.Call) -> list[str]:
        for kw in call.keywords:
            if kw.arg == "methods":
                return [
                    e.value.upper()
                    for e in (kw.value.elts if isinstance(kw.value, (ast.List, ast.Tuple)) else [])
                    if isinstance(e, ast.Constant)
                ]
        return ["GET"]

    def _node_to_str(self, node: ast.expr | None) -> str:
        if node is None:
            return ""
        if isinstance(node, ast.Constant):
            return repr(node.value)
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return f"{self._node_to_str(node.value)}.{node.attr}"
        if isinstance(node, ast.Subscript):
            return f"{self._node_to_str(node.value)}[{self._node_to_str(node.slice)}]"
        if isinstance(node, ast.Call):
            fn = self._node_to_str(node.func)
            args = ", ".join(self._node_to_str(a) for a in node.args[:3])
            return f"{fn}({args})"
        if isinstance(node, (ast.List, ast.Tuple)):
            items = ", ".join(self._node_to_str(e) for e in node.elts[:4])
            return f"[{items}]"
        try:
            return ast.unparse(node)
        except Exception:
            return "?"
