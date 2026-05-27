"""Deep Dart/Flutter source parser — regex AST walking, no tree-sitter required.

Extracts:
  Widgets: StatelessWidget, StatefulWidget, HookWidget, ConsumerWidget, etc.
  State management: BLoC, Cubit, ChangeNotifier, Riverpod Notifiers
  Navigation: GoRouter routes, Navigator named routes, AutoRoute
  Services & repositories: detected by name suffix and base class
  Models & entities: fromJson/toJson, Freezed, json_serializable
  HTTP clients: Dio, http package — base URLs, endpoints, interceptors
  Constants & configs: static const, AppConstants, Env, .env references
  Assets & flavors: pubspec references, --dart-define patterns
  YAML: pubspec.yaml dependencies, flutter section, assets, fonts
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


# ── Data models ────────────────────────────────────────────────────────────────

@dataclass
class DartImport:
    uri: str
    alias: str | None = None
    show: list[str] = field(default_factory=list)
    hide: list[str] = field(default_factory=list)
    is_package: bool = False
    is_dart_core: bool = False
    line: int = 0


@dataclass
class DartField:
    name: str
    type: str
    is_final: bool = False
    is_static: bool = False
    is_late: bool = False
    is_const: bool = False
    value: str | None = None   # literal value for constants
    line: int = 0


@dataclass
class DartMethod:
    name: str
    return_type: str
    params: str
    is_async: bool = False
    is_override: bool = False
    is_static: bool = False
    is_abstract: bool = False
    is_getter: bool = False
    docstring: str | None = None
    line: int = 0
    line_end: int = 0


@dataclass
class ApiEndpoint:
    method: str        # GET POST PUT PATCH DELETE
    path: str          # raw path string
    variable: str      # variable / client name
    base_url: str | None = None
    line: int = 0


@dataclass
class DartClass:
    name: str
    kind: str   # widget|stateful|stateless|bloc|cubit|provider|notifier|service|repo|model|enum|mixin|class
    bases: list[str] = field(default_factory=list)
    mixins: list[str] = field(default_factory=list)
    implements: list[str] = field(default_factory=list)
    fields: list[DartField] = field(default_factory=list)
    constants: list[DartField] = field(default_factory=list)
    methods: list[DartMethod] = field(default_factory=list)
    api_endpoints: list[ApiEndpoint] = field(default_factory=list)
    is_abstract: bool = False
    is_freezed: bool = False
    is_json_serializable: bool = False
    has_from_json: bool = False
    has_to_json: bool = False
    docstring: str | None = None
    line: int = 0
    line_end: int = 0
    file: str = ""


@dataclass
class RouteInfo:
    name: str
    path: str | None = None
    widget: str | None = None
    params: list[str] = field(default_factory=list)
    guard: str | None = None
    line: int = 0


@dataclass
class HttpClientInfo:
    var_name: str
    base_url: str | None = None
    library: str = "dio"   # dio|http|retrofit
    interceptors: list[str] = field(default_factory=list)
    line: int = 0


@dataclass
class ConstantGroup:
    """Top-level constants or static const fields grouped by class."""
    source: str          # class name or 'top-level'
    constants: list[DartField] = field(default_factory=list)


@dataclass
class DartFileAnalysis:
    path: str
    imports: list[DartImport] = field(default_factory=list)
    classes: list[DartClass] = field(default_factory=list)
    routes: list[RouteInfo] = field(default_factory=list)
    http_clients: list[HttpClientInfo] = field(default_factory=list)
    top_level_fns: list[DartMethod] = field(default_factory=list)
    top_level_constants: list[DartField] = field(default_factory=list)
    exports: list[str] = field(default_factory=list)
    has_main: bool = False
    material_app: bool = False
    env_vars: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        import dataclasses
        return dataclasses.asdict(self)


# ── Parser ─────────────────────────────────────────────────────────────────────

class DartParser:
    # Class declaration (handles generics, multiple bases)
    _CLS_RE = re.compile(
        r"(?P<abstract>abstract\s+)?"
        r"(?P<sealed>sealed\s+)?"
        r"(?P<base>base\s+)?"
        r"(?P<mixin_kw>mixin\s+)?"
        r"class\s+(?P<name>\w+)"
        r"(?:<[^>]+>)?"
        r"(?:\s+extends\s+(?P<extends>[\w<>., ]+?))?"
        r"(?:\s+with\s+(?P<with>[\w<>., ]+?))?"
        r"(?:\s+implements\s+(?P<implements>[\w<>., ]+?))?"
        r"\s*\{",
        re.MULTILINE,
    )
    _ENUM_RE = re.compile(r"^enum\s+(\w+)\s*\{([^}]+)\}", re.MULTILINE)
    _IMPORT_RE = re.compile(
        r"^import\s+'(?P<uri>[^']+)'"
        r"(?:\s+as\s+(?P<alias>\w+))?"
        r"(?:\s+show\s+(?P<show>[^;]+))?"
        r"(?:\s+hide\s+(?P<hide>[^;]+))?"
        r"\s*;",
        re.MULTILINE,
    )
    _METHOD_RE = re.compile(
        r"(?P<override>@override\s+)?"
        r"(?P<static>static\s+)?"
        r"(?P<async>async\s+)?"
        r"(?P<ret>[\w<>?,\[\] ]+?)\s+"
        r"(?P<getter>get\s+)?"
        r"(?P<name>\w+)\s*"
        r"(?:\((?P<params>[^)]*)\))?"
        r"(?:\s+async)?"
        r"\s*(?:\{|=>|;)",
        re.MULTILINE,
    )
    _FIELD_RE = re.compile(
        r"(?P<modifiers>(?:(?:final|static|late|const|late\s+final)\s+)+)?"
        r"(?P<type>[\w<>?,\[\] ]+?)\s+"
        r"(?P<name>[a-zA-Z_]\w*)\s*"
        r"(?:=\s*(?P<value>[^;]+?))?\s*;",
        re.MULTILINE,
    )
    _CONST_RE = re.compile(
        r"(?:static\s+)?const\s+(?:[\w<>]+\s+)?(?P<name>[a-zA-Z_]\w*)\s*=\s*(?P<value>[^;]+);",
        re.MULTILINE,
    )
    # Routes
    _GO_ROUTE_RE = re.compile(
        r"GoRoute\s*\("
        r"(?:[^)]*?path:\s*['\"](?P<path>[^'\"]+)['\"])?"
        r"(?:[^)]*?name:\s*['\"](?P<name>[^'\"]+)['\"])?"
        r"(?:[^)]*?builder:\s*\([^)]*\)\s*=>\s*(?P<widget>\w+))?",
        re.DOTALL,
    )
    _NAMED_ROUTE_RE = re.compile(
        r"['\"](?P<name>/[\w/:-]+)['\"]:\s*\([^)]*\)\s*=>\s*(?P<widget>\w+)\s*\(",
    )
    _AUTO_ROUTE_RE = re.compile(
        r"AutoRoute\s*\(\s*page:\s*(?P<widget>\w+)\s*(?:,\s*path:\s*['\"](?P<path>[^'\"]+)['\"])?",
    )
    # HTTP / Dio
    _DIO_BASE_RE = re.compile(
        r"(?:baseUrl|BaseOptions\s*\(\s*baseUrl)\s*[:=]\s*['\"](?P<url>[^'\"]+)['\"]",
    )
    _HTTP_ENDPOINT_RE = re.compile(
        r"(?P<client>[\w.]+)\s*\.\s*(?P<method>get|post|put|patch|delete)\s*\(\s*['\"](?P<path>[^'\"]+)['\"]",
        re.IGNORECASE,
    )
    _RETROFIT_PATH_RE = re.compile(
        r"@(?P<method>GET|POST|PUT|PATCH|DELETE)\s*\(['\"](?P<path>[^'\"]+)['\"]",
    )
    # Env / dart-define
    _ENV_RE = re.compile(
        r"(?:String\.fromEnvironment|bool\.fromEnvironment|int\.fromEnvironment)"
        r"\s*\(\s*['\"](?P<key>[^'\"]+)['\"]",
    )
    # Freezed / json_serializable
    _ANNOTATION_RE = re.compile(r"@(?P<ann>\w+(?:\([^)]*\))?)")

    _WIDGET_BASES = frozenset({
        "StatelessWidget", "StatefulWidget", "State",
        "HookWidget", "HookConsumerWidget", "ConsumerWidget",
        "ConsumerStatefulWidget", "ConsumerState",
        "PreferredSizeWidget",
    })
    _BLOC_BASES = frozenset({"Bloc", "Cubit", "HydratedBloc", "HydratedCubit", "Bloc"})
    _PROVIDER_BASES = frozenset({
        "ChangeNotifier", "ValueNotifier", "StateNotifier",
        "Notifier", "AsyncNotifier", "AutoDisposeNotifier",
        "AutoDisposeAsyncNotifier",
    })

    def parse(self, path: Path, source: str) -> DartFileAnalysis:
        analysis = DartFileAnalysis(path=str(path))
        lines = source.splitlines()

        analysis.imports = self._parse_imports(source)
        analysis.has_main = bool(re.search(r"\bvoid\s+main\s*\(", source))
        analysis.material_app = "MaterialApp(" in source or "CupertinoApp(" in source
        analysis.env_vars = list({m.group("key") for m in self._ENV_RE.finditer(source)})

        # Top-level constants (outside classes)
        analysis.top_level_constants = self._parse_top_level_constants(source)

        # Routes
        analysis.routes = self._parse_routes(source)

        # HTTP clients
        analysis.http_clients = self._parse_http_clients(source)

        # Classes
        for m in self._CLS_RE.finditer(source):
            cls = self._build_class(m, source, lines, str(path))
            analysis.classes.append(cls)

        # Enums
        for m in self._ENUM_RE.finditer(source):
            analysis.classes.append(DartClass(
                name=m.group(1),
                kind="enum",
                line=source[:m.start()].count("\n") + 1,
                file=str(path),
            ))

        # Top-level functions
        analysis.top_level_fns = self._parse_top_level_fns(source, lines)

        return analysis

    # ── Imports ────────────────────────────────────────────────────────────────

    def _parse_imports(self, source: str) -> list[DartImport]:
        imports = []
        for m in self._IMPORT_RE.finditer(source):
            uri = m.group("uri")
            line = source[:m.start()].count("\n") + 1
            show = [s.strip() for s in (m.group("show") or "").split(",") if s.strip()]
            hide = [s.strip() for s in (m.group("hide") or "").split(",") if s.strip()]
            imports.append(DartImport(
                uri=uri,
                alias=m.group("alias"),
                show=show,
                hide=hide,
                is_package=uri.startswith("package:"),
                is_dart_core=uri.startswith("dart:"),
                line=line,
            ))
        return imports

    # ── Constants ──────────────────────────────────────────────────────────────

    def _parse_top_level_constants(self, source: str) -> list[DartField]:
        consts = []
        # Only match lines NOT inside a class body (heuristic: not indented)
        for m in re.finditer(
            r"^(?:const|final)\s+(?:[\w<>]+\s+)?(?P<name>[a-zA-Z_]\w*)\s*=\s*(?P<value>[^;]+);",
            source, re.MULTILINE,
        ):
            line = source[:m.start()].count("\n") + 1
            consts.append(DartField(
                name=m.group("name"),
                type="const",
                is_const=True,
                value=m.group("value").strip()[:120],
                line=line,
            ))
        return consts[:100]

    # ── Routes ─────────────────────────────────────────────────────────────────

    def _parse_routes(self, source: str) -> list[RouteInfo]:
        routes = []
        seen: set[str] = set()

        for m in self._GO_ROUTE_RE.finditer(source):
            path = m.group("path")
            name = m.group("name") or path or ""
            widget = m.group("widget")
            if name and name not in seen:
                seen.add(name)
                line = source[:m.start()].count("\n") + 1
                params = re.findall(r":(\w+)", path or "")
                routes.append(RouteInfo(name=name, path=path, widget=widget, params=params, line=line))

        for m in self._NAMED_ROUTE_RE.finditer(source):
            name = m.group("name")
            if name not in seen:
                seen.add(name)
                line = source[:m.start()].count("\n") + 1
                routes.append(RouteInfo(name=name, path=name, widget=m.group("widget"), line=line))

        for m in self._AUTO_ROUTE_RE.finditer(source):
            widget = m.group("widget")
            path = m.group("path") or f"/{widget}"
            if path not in seen:
                seen.add(path)
                line = source[:m.start()].count("\n") + 1
                routes.append(RouteInfo(name=path, path=path, widget=widget, line=line))

        return routes[:200]

    # ── HTTP clients ───────────────────────────────────────────────────────────

    def _parse_http_clients(self, source: str) -> list[HttpClientInfo]:
        clients: dict[str, HttpClientInfo] = {}

        # Dio base URLs
        for m in self._DIO_BASE_RE.finditer(source):
            line = source[:m.start()].count("\n") + 1
            clients.setdefault("dio", HttpClientInfo(
                var_name="dio", base_url=m.group("url"),
                library="dio", line=line,
            ))

        # Interceptors
        for m in re.finditer(r"\.interceptors\.add\s*\(\s*(\w+)", source):
            for c in clients.values():
                c.interceptors.append(m.group(1))

        # Retrofit @GET/@POST paths (generate endpoint list separately)
        return list(clients.values())

    # ── Class body parsing ─────────────────────────────────────────────────────

    def _build_class(self, m: re.Match, source: str, lines: list[str], path: str) -> DartClass:
        name = m.group("name")
        is_abstract = bool(m.group("abstract"))
        extends_raw = (m.group("extends") or "").strip()
        with_raw = (m.group("with") or "").strip()
        impl_raw = (m.group("implements") or "").strip()
        bases = [b.strip().split("<")[0] for b in extends_raw.split(",") if b.strip()]
        mixins = [b.strip().split("<")[0] for b in with_raw.split(",") if b.strip()]
        implements = [b.strip().split("<")[0] for b in impl_raw.split(",") if b.strip()]
        all_bases = set(bases + mixins + implements)

        kind = self._classify_class(name, all_bases, m.group("mixin_kw"))

        line = source[:m.start()].count("\n") + 1
        body_end = self._find_block_end(source, m.end() - 1, lines)
        body = "\n".join(lines[line - 1:body_end])

        # Annotations on class
        preceding = source[max(0, m.start() - 300):m.start()]
        annotations = [a.group("ann") for a in self._ANNOTATION_RE.finditer(preceding)]
        is_freezed = any("freezed" in a.lower() for a in annotations)
        is_json_ser = any("jsonSerializable" in a or "JsonSerializable" in a for a in annotations)

        fields = self._parse_fields(body, line)
        methods = self._parse_methods(body, line)
        constants = [f for f in fields if f.is_const or f.is_static]
        api_endpoints = self._parse_class_api_calls(body, line)

        docstring = self._extract_doc(source, m.start())

        return DartClass(
            name=name,
            kind=kind,
            bases=bases,
            mixins=mixins,
            implements=implements,
            fields=[f for f in fields if not f.is_const],
            constants=constants,
            methods=methods,
            api_endpoints=api_endpoints,
            is_abstract=is_abstract,
            is_freezed=is_freezed,
            is_json_serializable=is_json_ser,
            has_from_json=any(m.name == "fromJson" for m in methods),
            has_to_json=any(m.name == "toJson" for m in methods),
            docstring=docstring,
            line=line,
            line_end=body_end,
            file=path,
        )

    def _classify_class(self, name: str, all_bases: set[str], mixin_kw: str | None) -> str:
        if mixin_kw:
            return "mixin"
        for b in all_bases:
            base = b.split("<")[0]
            if base in self._WIDGET_BASES:
                if "StatefulWidget" in all_bases or "HookWidget" in all_bases:
                    return "stateful"
                if "StatelessWidget" in all_bases:
                    return "stateless"
                return "widget"
            if base in self._BLOC_BASES:
                return "bloc"
            if base in self._PROVIDER_BASES:
                return "provider"
        if name.endswith("Service") or name.endswith("Client"):
            return "service"
        if name.endswith("Repository") or name.endswith("Repo"):
            return "repo"
        if name.endswith("Model") or name.endswith("Entity") or name.endswith("Dto") or name.endswith("Response"):
            return "model"
        if name.endswith("Notifier") or name.endswith("Provider") or name.endswith("ViewModel"):
            return "provider"
        if name.endswith("Bloc"):
            return "bloc"
        if name.endswith("Cubit"):
            return "bloc"
        return "class"

    def _parse_fields(self, body: str, base_line: int) -> list[DartField]:
        fields = []
        seen: set[str] = set()
        bad = {"return", "if", "else", "for", "while", "switch", "case", "break",
               "continue", "throw", "await", "yield"}
        for m in self._FIELD_RE.finditer(body):
            name = m.group("name")
            if not name or name in seen or name in bad:
                continue
            seen.add(name)
            mods = (m.group("modifiers") or "").lower()
            line = base_line + body[:m.start()].count("\n")
            fields.append(DartField(
                name=name,
                type=m.group("type").strip(),
                is_final="final" in mods,
                is_static="static" in mods,
                is_late="late" in mods,
                is_const="const" in mods,
                value=(m.group("value") or "").strip()[:80] or None,
                line=line,
            ))
        return fields[:60]

    def _parse_methods(self, body: str, base_line: int) -> list[DartMethod]:
        methods = []
        seen: set[str] = set()
        bad = {"if", "while", "for", "return", "class", "switch", "case"}
        for m in self._METHOD_RE.finditer(body):
            name = m.group("name")
            if not name or name in seen or name in bad:
                continue
            # Skip lines that look like variable assignments
            params = m.group("params")
            if params is None and not m.group("getter"):
                continue
            seen.add(name)
            line = base_line + body[:m.start()].count("\n")
            block_snippet = body[m.start():m.start() + 300]
            methods.append(DartMethod(
                name=name,
                return_type=m.group("ret").strip(),
                params=(params or "").strip()[:120],
                is_async="async" in block_snippet,
                is_override=bool(m.group("override")),
                is_static=bool(m.group("static")),
                is_getter=bool(m.group("getter")),
                line=line,
            ))
        return methods[:80]

    def _parse_class_api_calls(self, body: str, base_line: int) -> list[ApiEndpoint]:
        endpoints = []
        # Retrofit-style @GET/@POST annotations
        for m in self._RETROFIT_PATH_RE.finditer(body):
            line = base_line + body[:m.start()].count("\n")
            endpoints.append(ApiEndpoint(
                method=m.group("method"),
                path=m.group("path"),
                variable="retrofit",
                line=line,
            ))
        # Dio/http direct calls
        for m in self._HTTP_ENDPOINT_RE.finditer(body):
            line = base_line + body[:m.start()].count("\n")
            endpoints.append(ApiEndpoint(
                method=m.group("method").upper(),
                path=m.group("path"),
                variable=m.group("client"),
                line=line,
            ))
        return endpoints[:40]

    # ── Top-level functions ────────────────────────────────────────────────────

    def _parse_top_level_fns(self, source: str, lines: list[str]) -> list[DartMethod]:
        fns = []
        pat = re.compile(
            r"^(?P<ret>[\w<>?,\[\] ]+?)\s+(?P<name>[a-zA-Z_]\w*)\s*\((?P<params>[^)]*)\)"
            r"(?:\s+async)?\s*\{",
            re.MULTILINE,
        )
        bad = {"class", "if", "while", "for", "return", "enum", "import", "export"}
        seen: set[str] = set()
        for m in pat.finditer(source):
            name = m.group("name")
            if name in seen or name in bad:
                continue
            seen.add(name)
            line = source[:m.start()].count("\n") + 1
            fns.append(DartMethod(
                name=name,
                return_type=m.group("ret").strip(),
                params=m.group("params").strip()[:80],
                is_async="async" in source[m.start():m.start() + 100],
                line=line,
            ))
        return fns[:30]

    # ── Utilities ──────────────────────────────────────────────────────────────

    def _find_block_end(self, source: str, pos: int, lines: list[str]) -> int:
        start_line = source[:pos].count("\n")
        depth = 0
        for i in range(start_line, min(len(lines), start_line + 1000)):
            for ch in lines[i]:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        return i + 1
        return min(len(lines), start_line + 300)

    def _extract_doc(self, source: str, pos: int) -> str | None:
        preceding = source[max(0, pos - 600):pos]
        doc_lines = []
        for line in reversed(preceding.splitlines()):
            s = line.strip()
            if s.startswith("///"):
                doc_lines.insert(0, s[3:].strip())
            elif s.startswith("/**") or (s.startswith("*") and not s.startswith("*/")):
                doc_lines.insert(0, s.lstrip("/*").strip())
            elif s == "*/":
                pass
            else:
                break
        return " ".join(doc_lines).strip() or None


# ── YAML parser ────────────────────────────────────────────────────────────────

@dataclass
class PubspecAnalysis:
    name: str = ""
    version: str = ""
    description: str = ""
    flutter_sdk: str = ""
    dependencies: list[str] = field(default_factory=list)
    dev_dependencies: list[str] = field(default_factory=list)
    flutter_assets: list[str] = field(default_factory=list)
    flutter_fonts: list[str] = field(default_factory=list)
    generate: bool = False   # build_runner

    def to_dict(self) -> dict:
        import dataclasses
        return dataclasses.asdict(self)


class PubspecParser:
    def parse(self, source: str) -> PubspecAnalysis:
        out = PubspecAnalysis()
        lines = source.splitlines()
        section = ""
        flutter_section = ""

        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue

            # Top-level keys
            if not line.startswith(" ") and ":" in stripped:
                key = stripped.split(":")[0].strip()
                val = stripped.split(":", 1)[1].strip()
                section = key
                flutter_section = ""
                if key == "name":
                    out.name = val
                elif key == "version":
                    out.version = val
                elif key == "description":
                    out.description = val
                continue

            # Section items
            if section == "dependencies":
                m = re.match(r"\s{2}(\w[\w_-]+)\s*:", line)
                if m:
                    out.dependencies.append(m.group(1))
            elif section == "dev_dependencies":
                m = re.match(r"\s{2}(\w[\w_-]+)\s*:", line)
                if m:
                    out.dev_dependencies.append(m.group(1))
            elif section == "flutter":
                if "assets:" in stripped:
                    flutter_section = "assets"
                elif "fonts:" in stripped:
                    flutter_section = "fonts"
                elif "generate:" in stripped:
                    out.generate = "true" in stripped
                elif flutter_section == "assets" and stripped.startswith("-"):
                    out.flutter_assets.append(stripped.lstrip("- ").strip())
                elif flutter_section == "fonts" and stripped.startswith("-"):
                    fnt = re.search(r"family:\s*(\S+)", stripped)
                    if fnt:
                        out.flutter_fonts.append(fnt.group(1))

        return out
