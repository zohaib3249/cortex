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
    # Widgets instantiated inside this class's `build()` body. Pulled
    # from the source via a name-only scan; we don't try to resolve
    # them to other DartClass entries (the resolver pass in the graph
    # enricher can do that with the full file index).
    child_widgets: list[str] = field(default_factory=list)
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
class DartExport:
    """`export 'foo.dart' show X, Y hide Z;` declaration."""
    uri: str
    show: list[str] = field(default_factory=list)
    hide: list[str] = field(default_factory=list)
    line: int = 0


@dataclass
class DartProvider:
    """Top-level Riverpod provider declaration.

      final fooProvider = Provider<Type>((ref) => ...);
      final barProvider = StateNotifierProvider<MyNotifier, MyState>(...);
      final bazProvider = FutureProvider.autoDispose.family<X, Y>(...);

    `kind` identifies the provider type (Provider, StateProvider,
    StateNotifierProvider, ChangeNotifierProvider, FutureProvider,
    StreamProvider, Notifier/AsyncNotifier-based generated, etc.).
    `generic` captures the type-arg string for downstream display.
    """
    name: str
    kind: str
    generic: str = ""    # `<Type>` or `<Notifier, State>` (raw text minus angles)
    is_autodispose: bool = False
    is_family: bool = False
    line: int = 0


@dataclass
class DartMixin:
    """`mixin X on Y, Z { ... }` declaration."""
    name: str
    on: list[str] = field(default_factory=list)
    implements: list[str] = field(default_factory=list)
    methods: list[DartMethod] = field(default_factory=list)
    line: int = 0
    line_end: int = 0


@dataclass
class DartExtension:
    """`extension X on Y { ... }` declaration. Extension methods are
    useful for `find-method` lookups even though they're not class
    members."""
    name: str
    on: str
    methods: list[DartMethod] = field(default_factory=list)
    line: int = 0
    line_end: int = 0


@dataclass
class DartEnumValue:
    """One enum constant. For enhanced enums (Dart 2.17+) the values can
    take constructor arguments; we capture the raw args text."""
    name: str
    args: str = ""


@dataclass
class DartEnumDecl:
    """Enhanced enum declaration with parsed values."""
    name: str
    values: list[DartEnumValue] = field(default_factory=list)
    line: int = 0
    line_end: int = 0
    bases: list[str] = field(default_factory=list)   # `implements X, Y`


@dataclass
class DartFileAnalysis:
    path: str
    imports: list[DartImport] = field(default_factory=list)
    classes: list[DartClass] = field(default_factory=list)
    routes: list[RouteInfo] = field(default_factory=list)
    http_clients: list[HttpClientInfo] = field(default_factory=list)
    top_level_fns: list[DartMethod] = field(default_factory=list)
    top_level_constants: list[DartField] = field(default_factory=list)
    # `exports` used to be a plain list[str]; preserved for back-compat
    # while the structured DartExport list lives at `export_decls`.
    exports: list[str] = field(default_factory=list)
    export_decls: list[DartExport] = field(default_factory=list)
    providers: list[DartProvider] = field(default_factory=list)
    mixins: list[DartMixin] = field(default_factory=list)
    extensions: list[DartExtension] = field(default_factory=list)
    enums: list[DartEnumDecl] = field(default_factory=list)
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
    # Routes — anchored on `GoRoute(`, then independently search the
    # following window for each named arg. Limited to ~600 chars per
    # GoRoute body to avoid bleeding into the next route. Widget extraction
    # skips a leading `const` so `builder: (_, __) => const HomeScreen()`
    # captures `HomeScreen` and not `const`.
    _GO_ROUTE_HEAD_RE = re.compile(r"GoRoute\s*\(", re.MULTILINE)
    _GO_ROUTE_PATH_RE = re.compile(r"path\s*:\s*['\"](?P<path>[^'\"]+)['\"]")
    _GO_ROUTE_NAME_RE = re.compile(r"name\s*:\s*['\"](?P<name>[^'\"]+)['\"]")
    _GO_ROUTE_BUILDER_RE = re.compile(
        r"builder\s*:\s*\([^)]*\)\s*=>\s*(?:const\s+)?(?P<widget>[A-Z]\w*)"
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

    # `export 'foo.dart' [as alias] [show A, B] [hide C, D];`
    _EXPORT_RE = re.compile(
        r"^export\s+'(?P<uri>[^']+)'"
        r"(?:\s+show\s+(?P<show>[^;]+))?"
        r"(?:\s+hide\s+(?P<hide>[^;]+))?"
        r"\s*;",
        re.MULTILINE,
    )

    # Top-level riverpod provider declaration. Recognizes the common
    # provider kinds; we keep the `_PROVIDER_RE` non-greedy on the type
    # parameters to avoid swallowing the `=` on the right.
    #
    # Examples matched:
    #   final fooProvider = Provider<int>((ref) => 1);
    #   final barProvider = StateNotifierProvider.autoDispose<X, Y>(...);
    #   final bazProvider = FutureProvider.family<X, int>(...);
    #   final quxProvider = NotifierProvider.autoDispose<MyNotifier, S>(...);
    _PROVIDER_RE = re.compile(
        r"^final\s+(?P<name>\w+Provider)\s*="
        r"\s*(?P<kind>"
        r"(?:Provider|StateProvider|StateNotifierProvider|ChangeNotifierProvider"
        r"|FutureProvider|StreamProvider|NotifierProvider|AsyncNotifierProvider"
        r"|HookConsumerProvider"
        r"))"
        r"(?P<mods>(?:\.(?:autoDispose|family|autoDisposeFamily))*)"
        r"(?:<(?P<generic>[^>]+)>)?",
        re.MULTILINE,
    )

    # `mixin X on Foo, Bar implements Baz { ... }`
    _MIXIN_RE = re.compile(
        r"^mixin\s+(?P<name>\w+)"
        r"(?:<[^>]+>)?"
        r"(?:\s+on\s+(?P<on>[\w<>, ]+?))?"
        r"(?:\s+implements\s+(?P<implements>[\w<>, ]+?))?"
        r"\s*\{",
        re.MULTILINE,
    )

    # `extension X<T> on Foo<T> { ... }`. The `on` clause is greedy
    # enough to capture generic types but stops at `{`.
    _EXTENSION_RE = re.compile(
        r"^extension\s+(?P<name>\w+)"
        r"(?:<[^>]+>)?"
        r"\s+on\s+(?P<on>[\w<>?, ]+?)"
        r"\s*\{",
        re.MULTILINE,
    )

    # Enhanced enum:  enum Foo implements Bar { a(1), b('x'); ... }
    # The values portion is followed either by `;` (when methods follow)
    # or `}` (when it's just bare values).
    _ENHANCED_ENUM_RE = re.compile(
        r"^enum\s+(?P<name>\w+)"
        r"(?:\s+implements\s+(?P<implements>[\w<>, ]+?))?"
        r"\s*\{(?P<body>[^}]*)\}",
        re.MULTILINE | re.DOTALL,
    )

    # Inside an enum body: identifier optionally followed by (...).
    _ENUM_VALUE_RE = re.compile(
        r"(?P<name>\w+)(?:\((?P<args>[^)]*)\))?\s*[,;]",
        re.MULTILINE,
    )

    _WIDGET_BASES = frozenset({
        "StatelessWidget", "StatefulWidget", "State",
        "HookWidget", "HookConsumerWidget", "ConsumerWidget",
        "ConsumerStatefulWidget", "ConsumerState",
        "PreferredSizeWidget",
    })
    _BLOC_BASES = frozenset({"Bloc", "Cubit", "HydratedBloc", "HydratedCubit"})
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
        # MaterialApp.router(...) and CupertinoApp.router(...) are common
        # entrypoints, so match the prefix not the literal `(`.
        analysis.material_app = bool(re.search(
            r"\b(?:Material|Cupertino)App\s*(?:\.\w+)?\s*\(", source
        ))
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

        # Enums — parse the *enhanced* form first so we can surface
        # values+args on the new `enums` list, then fall back to the
        # simple `_ENUM_RE` for cases the enhanced regex misses.
        analysis.enums = self._parse_enhanced_enums(source)
        enum_seen = {e.name for e in analysis.enums}
        for e in analysis.enums:
            analysis.classes.append(DartClass(
                name=e.name,
                kind="enum",
                line=e.line,
                line_end=e.line_end,
                file=str(path),
                bases=e.bases,
            ))
        for m in self._ENUM_RE.finditer(source):
            if m.group(1) in enum_seen:
                continue
            analysis.classes.append(DartClass(
                name=m.group(1),
                kind="enum",
                line=source[:m.start()].count("\n") + 1,
                file=str(path),
            ))

        # Exports — both the structured list and the legacy uri-only one.
        analysis.export_decls = self._parse_exports(source)
        analysis.exports = [e.uri for e in analysis.export_decls]

        # Riverpod providers (top-level final ...Provider = ...).
        analysis.providers = self._parse_providers(source)

        # Mixins + extensions.
        analysis.mixins = self._parse_mixins(source, lines, str(path))
        analysis.extensions = self._parse_extensions(source, lines, str(path))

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

        # Each GoRoute(…) is parsed by anchoring on the `GoRoute(` head and
        # then balancing parens until the matching `)`. Each named arg
        # (path / name / builder) is searched independently within that
        # body — order-agnostic and resilient to multi-line nesting.
        for head in self._GO_ROUTE_HEAD_RE.finditer(source):
            body_start = head.end() - 1  # point at the opening `(`
            body_end = self._find_paren_end(source, body_start)
            body = source[body_start + 1:body_end]
            # Strip nested `routes: [ ... GoRoute(...) ... ]` so a parent
            # ShellRoute / GoRoute doesn't steal its child's builder.
            stripped = self._strip_nested_routes(body)
            path_m = self._GO_ROUTE_PATH_RE.search(stripped)
            name_m = self._GO_ROUTE_NAME_RE.search(stripped)
            builder_m = self._GO_ROUTE_BUILDER_RE.search(stripped)
            path = path_m.group("path") if path_m else None
            name = (name_m.group("name") if name_m else None) or path or ""
            widget = builder_m.group("widget") if builder_m else None
            if name and name not in seen:
                seen.add(name)
                line = source[:head.start()].count("\n") + 1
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
        child_widgets = self._extract_child_widgets(body)

        # Promote plain `class X { ... fromJson ... toJson ... }` to
        # 'model' — a value object with JSON marshalling is a model
        # regardless of suffix.
        if kind == "class" and ("fromJson" in body or "toJson" in body):
            kind = "model"
        elif kind == "class" and is_freezed:
            kind = "model"

        docstring = self._extract_doc(source, m.start())

        # `fromJson` / `toJson` may be expressed as `factory X.fromJson(...)`,
        # `static X fromJson(...)`, or a plain method — _parse_methods only
        # catches the last form. Search the body text for the markers
        # directly so models still flag has_from_json / has_to_json.
        has_from_json = (
            any(m.name == "fromJson" for m in methods)
            or bool(re.search(r"\b(?:factory|static)\s+\w+(?:\.\w+)?\s*\.?fromJson\s*\(", body))
            or "fromJson(" in body
        )
        has_to_json = (
            any(m.name == "toJson" for m in methods)
            or bool(re.search(r"\btoJson\s*\(\s*\)\s*(?:=>|\{)", body))
        )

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
            child_widgets=child_widgets,
            is_abstract=is_abstract,
            is_freezed=is_freezed,
            is_json_serializable=is_json_ser,
            has_from_json=has_from_json,
            has_to_json=has_to_json,
            docstring=docstring,
            line=line,
            line_end=body_end,
            file=path,
        )

    def _classify_class(self, name: str, all_bases: set[str], mixin_kw: str | None) -> str:
        if mixin_kw:
            return "mixin"
        # Strip generics off each base for set membership tests.
        bases = {b.split("<")[0] for b in all_bases}
        stateless_bases = {
            "StatelessWidget", "ConsumerWidget", "HookWidget", "HookConsumerWidget",
            "PreferredSizeWidget",
        }
        stateful_bases = {
            "StatefulWidget", "ConsumerStatefulWidget",
        }
        state_bases = {"State", "ConsumerState"}
        if bases & stateful_bases:
            return "stateful"
        if bases & stateless_bases:
            return "stateless"
        if bases & state_bases:
            # `State<HomeScreen>` — surface as 'state' so the UI can
            # distinguish from a StatefulWidget shell.
            return "state"
        if bases & self._WIDGET_BASES:
            return "widget"
        if bases & self._BLOC_BASES:
            return "bloc"
        if bases & self._PROVIDER_BASES:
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
        bad = {
            "if", "while", "for", "return", "class", "switch", "case",
            "await", "throw", "yield",
        }
        # Build a set of brace-balanced ranges that represent method
        # BODIES inside this class — anything matching _METHOD_RE inside
        # one of those ranges is a nested call, not a declaration.
        nested_ranges: list[tuple[int, int]] = []
        for cm in re.finditer(r"\{", body):
            # Track from each open-brace to its matching close-brace,
            # but only treat ranges that look like method bodies (the
            # outer class brace is excluded by the offset: 0).
            pass
        # Simpler: keep the regex but reject matches where the preceding
        # token suggests this is a call expression, not a declaration.
        # A declaration is preceded by: `;`, `}`, start-of-class, or a
        # modifier (override/static/async). Calls are preceded by `=`,
        # `await`, `return`, `=>`, `(`, `,`, ` `.
        for m in self._METHOD_RE.finditer(body):
            name = m.group("name")
            if not name or name in seen or name in bad:
                continue
            params = m.group("params")
            if params is None and not m.group("getter"):
                continue
            # Look at up-to-30 chars before the match for the previous
            # non-whitespace token.
            ctx_start = max(0, m.start() - 60)
            ctx = body[ctx_start:m.start()].rstrip()
            if ctx:
                last = ctx[-1]
                # Calls: `(`, `,`, `=`, `>` (arrow `=>`), `.` (chained)
                # Statements that aren't declarations: trailing keyword
                # like `await ` (handled by `bad` already), `return `.
                if last in ("(", ",", "=", ">", ".", "?"):
                    continue
                # Inline string / list / map context.
                if last in ("[", "{") and not ctx.endswith(";\n}"):
                    continue
            # Reject if the captured return-type looks like an argument
            # name (lowercase only, no generics) AND the line indent
            # suggests we're deep inside a body — heuristic, but cheap.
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
        # Compute byte ranges of every class/enum/mixin body so we can
        # skip method matches that live inside them. Without this, methods
        # like `build()` show up as top-level functions.
        class_ranges: list[tuple[int, int]] = []
        for cm in self._CLS_RE.finditer(source):
            body_open = cm.end() - 1  # the `{`
            body_close = self._find_brace_end(source, body_open)
            class_ranges.append((cm.start(), body_close))
        for em in self._ENUM_RE.finditer(source):
            class_ranges.append((em.start(), em.end()))

        def _inside_class(pos: int) -> bool:
            for a, b in class_ranges:
                if a <= pos <= b:
                    return True
            return False

        fns = []
        # Anchor on start-of-line + optional `Future<...>`/`Stream<...>`/
        # plain type. The leading negative-lookahead blocks lines that
        # start with control-flow keywords (`return GoRouter(...) {`-like
        # expressions used to slip through).
        # Only match top-level functions — line must START with a word
        # character (return type), not whitespace. Without `(?P<ret>...)`
        # being allowed to swallow leading spaces, indented `return X(...)`
        # bodies no longer slip through as top-level fns.
        pat = re.compile(
            r"^(?P<ret>[\w<>?,\[\]][\w<>?,\[\] ]*?)\s+(?P<name>[a-zA-Z_]\w*)\s*\((?P<params>[^)]*)\)"
            r"(?:\s+async)?\s*\{",
            re.MULTILINE,
        )
        bad = {
            "class", "if", "while", "for", "return", "enum", "import", "export",
            "throw", "await", "yield", "switch", "case",
        }
        seen: set[str] = set()
        for m in pat.finditer(source):
            if _inside_class(m.start()):
                continue
            # Drop matches that are indented — true top-level Dart
            # declarations sit at column 0. This filters lambda bodies
            # (e.g. `return GoRouter(...) {`) and locally-defined fns.
            line_start = source.rfind("\n", 0, m.start()) + 1
            if source[line_start:m.start()].strip():
                continue
            name = m.group("name")
            if name in seen or name in bad or name in ("return",):
                continue
            # Skip identifiers that start uppercase — they're class names
            # used in expressions like `return GoRouter(...) {`.
            ret_str = (m.group("ret") or "").strip()
            if ret_str and ret_str[0].isupper() and " " not in ret_str:
                # ret looks like a class name and name follows it; only
                # accept if name itself is lower-case (true function).
                if name[0].isupper():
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

    # ── child-widget tree ────────────────────────────────────────────

    # Known Dart core / non-widget identifiers we never want to flag
    # as "child widget references". Helps keep the list signal-heavy.
    _NON_WIDGET_IDENTS = frozenset({
        # Dart core / async types
        "Future", "Stream", "List", "Map", "Set", "Iterable", "Duration",
        "String", "Int", "Double", "Bool", "Object", "Null", "Function",
        "DateTime", "Uri", "RegExp", "Exception", "Error", "Type",
        "Symbol", "Record",
        # Common non-widget Flutter classes that take a constructor call
        "BuildContext", "WidgetRef", "ChangeNotifier", "ValueNotifier",
        "ThemeData", "ColorScheme", "TextStyle", "TextTheme", "EdgeInsets",
        "BorderRadius", "Border", "BorderSide", "BoxShadow", "Decoration",
        "BoxDecoration", "Offset", "Size", "Rect", "Color", "Colors",
        "Icons", "Key", "ValueKey", "GlobalKey", "UniqueKey",
        "MediaQuery", "Navigator", "Scaffold", "Theme", "AlwaysStoppedAnimation",
        "MaterialState", "WidgetState", "VisualDensity",
        # Future / Stream sub-types
        "FutureBuilder", "StreamBuilder",  # actually widgets, but kept above keeps the list small
        # Type literals / casts
        "Map<String,", "List<", "Set<",
    })

    # `Identifier(` — capture the bare name, optional `.named` ctor
    # suffix, and stop at a non-word boundary. Tolerates whitespace.
    _CHILD_WIDGET_RE = re.compile(
        r"(?<![\w$])(?P<name>[A-Z][A-Za-z0-9_]+)\s*\("
    )

    def _extract_child_widgets(self, body: str) -> list[str]:
        """Pull out child-widget references from inside a class's
        `build(...)` body. Best-effort name-scan — won't catch widgets
        constructed via a helper or factory, but covers the 90% case
        of direct `WidgetName(...)` constructor calls.
        """
        build_body = self._find_build_body(body)
        if not build_body:
            return []
        seen: dict[str, None] = {}  # ordered dedup
        for m in self._CHILD_WIDGET_RE.finditer(build_body):
            name = m.group("name")
            if name in self._NON_WIDGET_IDENTS:
                continue
            # Skip ALL_CAPS — usually enum constants or static helpers.
            if name.isupper():
                continue
            seen[name] = None
        # Cap at 60 to keep the per-widget payload bounded.
        return list(seen.keys())[:60]

    def _find_build_body(self, class_body: str) -> str | None:
        """Locate the body of the `build(...)` method inside a class.
        Returns the source text between its `{` and matching `}`, or
        `None` if there's no build method.
        """
        m = re.search(
            r"(?:@override\s+)?Widget\s+build\s*\([^)]*\)\s*\{",
            class_body,
        )
        if not m:
            # Some widgets define `build()` without `Widget` return
            # type (rare but legal); fall back to a looser match.
            m = re.search(r"\bbuild\s*\(\s*BuildContext\b[^)]*\)\s*\{", class_body)
        if not m:
            return None
        open_brace = m.end() - 1
        end = self._find_brace_end(class_body, open_brace)
        return class_body[open_brace + 1:end]

    # ── exports / providers / mixins / extensions / enums ────────────

    def _parse_exports(self, source: str) -> list["DartExport"]:
        out: list[DartExport] = []
        for m in self._EXPORT_RE.finditer(source):
            show = [s.strip() for s in (m.group("show") or "").split(",") if s.strip()]
            hide = [s.strip() for s in (m.group("hide") or "").split(",") if s.strip()]
            out.append(DartExport(
                uri=m.group("uri"),
                show=show,
                hide=hide,
                line=source[:m.start()].count("\n") + 1,
            ))
        return out

    def _parse_providers(self, source: str) -> list["DartProvider"]:
        out: list[DartProvider] = []
        for m in self._PROVIDER_RE.finditer(source):
            mods = m.group("mods") or ""
            out.append(DartProvider(
                name=m.group("name"),
                kind=m.group("kind"),
                generic=(m.group("generic") or "").strip(),
                is_autodispose="autoDispose" in mods,
                is_family="family" in mods or "Family" in mods,
                line=source[:m.start()].count("\n") + 1,
            ))
        # Cap at 200 to bound noise for huge provider libraries.
        return out[:200]

    def _parse_mixins(
        self, source: str, lines: list[str], path: str,
    ) -> list["DartMixin"]:
        out: list[DartMixin] = []
        for m in self._MIXIN_RE.finditer(source):
            line = source[:m.start()].count("\n") + 1
            body_end = self._find_block_end(source, m.end() - 1, lines)
            body = "\n".join(lines[line - 1:body_end])
            on = [s.strip().split("<")[0]
                  for s in (m.group("on") or "").split(",") if s.strip()]
            impl = [s.strip().split("<")[0]
                    for s in (m.group("implements") or "").split(",") if s.strip()]
            methods = self._parse_methods(body, line)
            out.append(DartMixin(
                name=m.group("name"),
                on=on,
                implements=impl,
                methods=methods,
                line=line,
                line_end=body_end,
            ))
        return out

    def _parse_extensions(
        self, source: str, lines: list[str], path: str,
    ) -> list["DartExtension"]:
        out: list[DartExtension] = []
        for m in self._EXTENSION_RE.finditer(source):
            line = source[:m.start()].count("\n") + 1
            body_end = self._find_block_end(source, m.end() - 1, lines)
            body = "\n".join(lines[line - 1:body_end])
            methods = self._parse_methods(body, line)
            out.append(DartExtension(
                name=m.group("name"),
                on=(m.group("on") or "").strip(),
                methods=methods,
                line=line,
                line_end=body_end,
            ))
        return out

    def _parse_enhanced_enums(self, source: str) -> list["DartEnumDecl"]:
        out: list[DartEnumDecl] = []
        for m in self._ENHANCED_ENUM_RE.finditer(source):
            line = source[:m.start()].count("\n") + 1
            # The body may contain a method section after `;` — values
            # always live BEFORE the first `;` (Dart syntax rule).
            body = m.group("body") or ""
            value_text = body.split(";", 1)[0]
            values: list[DartEnumValue] = []
            for vm in self._ENUM_VALUE_RE.finditer(value_text + ","):
                name = vm.group("name").strip()
                if not name or not name[0].isalpha() and name != "_":
                    continue
                # Skip Dart keywords that the loose regex picks up.
                if name in {"const", "static", "final"}:
                    continue
                values.append(DartEnumValue(
                    name=name,
                    args=(vm.group("args") or "").strip(),
                ))
            impl = [s.strip().split("<")[0]
                    for s in (m.group("implements") or "").split(",") if s.strip()]
            out.append(DartEnumDecl(
                name=m.group("name"),
                values=values[:64],
                line=line,
                line_end=line + body.count("\n"),
                bases=impl,
            ))
        return out

    def _find_brace_end(self, source: str, open_pos: int) -> int:
        """Same as _find_paren_end but for `{...}` with string tracking."""
        depth = 0
        i = open_pos
        n = len(source)
        in_str: str | None = None
        while i < n:
            ch = source[i]
            if in_str:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == in_str:
                    in_str = None
                i += 1
                continue
            if ch in ("'", '"'):
                in_str = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
            i += 1
        return n

    # ── Utilities ──────────────────────────────────────────────────────────────

    def _find_paren_end(self, source: str, open_pos: int) -> int:
        """Return the index of the closing `)` matching the `(` at
        `open_pos`. Falls back to len(source) if unbalanced (truncated
        / malformed input). Tracks strings so parens inside literals
        don't throw the count."""
        depth = 0
        i = open_pos
        n = len(source)
        in_str: str | None = None  # the quote char ('|") or None
        while i < n:
            ch = source[i]
            if in_str:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == in_str:
                    in_str = None
                i += 1
                continue
            if ch in ("'", '"'):
                in_str = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return i
            i += 1
        return n

    def _strip_nested_routes(self, body: str) -> str:
        """Remove any nested `GoRoute(...)` substrings from a GoRoute body
        so the parent's path/name/builder regex search doesn't match
        attributes that belong to a child route (common in ShellRoute and
        GoRoute parents that use `routes: [GoRoute(...), ...]`).
        """
        out = []
        i = 0
        n = len(body)
        while i < n:
            m = self._GO_ROUTE_HEAD_RE.search(body, i)
            if not m:
                out.append(body[i:])
                break
            out.append(body[i:m.start()])
            close = self._find_paren_end(body, m.end() - 1)
            i = close + 1
        return "".join(out)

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
