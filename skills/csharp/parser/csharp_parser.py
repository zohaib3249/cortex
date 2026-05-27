"""C# source parser — regex-based, no Roslyn required.

Extracts: namespaces, classes, interfaces, enums, records,
          methods, properties, fields, attributes,
          ASP.NET Core routes (controllers, minimal APIs),
          dependency injection registrations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class CSharpUsing:
    namespace: str
    alias: str | None = None
    is_static: bool = False
    line: int = 0


@dataclass
class CSharpAttribute:
    name: str
    args: str = ""


@dataclass
class CSharpProperty:
    name: str
    type: str
    accessors: list[str] = field(default_factory=list)  # get, set, init
    attributes: list[str] = field(default_factory=list)
    is_static: bool = False
    is_abstract: bool = False
    line: int = 0


@dataclass
class CSharpMethod:
    name: str
    return_type: str
    params: str
    attributes: list[str] = field(default_factory=list)
    is_async: bool = False
    is_static: bool = False
    is_abstract: bool = False
    is_override: bool = False
    is_virtual: bool = False
    http_method: str | None = None  # GET, POST, etc.
    route: str | None = None
    line: int = 0
    line_end: int = 0
    docstring: str | None = None


@dataclass
class CSharpClass:
    name: str
    kind: str  # class|interface|enum|record|struct
    namespace: str | None = None
    bases: list[str] = field(default_factory=list)
    interfaces: list[str] = field(default_factory=list)
    attributes: list[str] = field(default_factory=list)
    properties: list[CSharpProperty] = field(default_factory=list)
    methods: list[CSharpMethod] = field(default_factory=list)
    is_abstract: bool = False
    is_static: bool = False
    is_controller: bool = False
    is_minimal_api: bool = False
    route_prefix: str | None = None
    docstring: str | None = None
    line: int = 0
    line_end: int = 0
    file: str = ""


@dataclass
class DiEndpoint:
    """Dependency injection registration."""
    lifetime: str  # Singleton, Scoped, Transient
    service: str
    implementation: str | None = None
    line: int = 0


@dataclass
class CSharpFileAnalysis:
    path: str
    usings: list[CSharpUsing] = field(default_factory=list)
    namespace: str = ""
    classes: list[CSharpClass] = field(default_factory=list)
    di_registrations: list[DiEndpoint] = field(default_factory=list)
    minimal_api_routes: list[dict] = field(default_factory=list)
    has_program_cs: bool = False

    def to_dict(self) -> dict:
        import dataclasses
        return dataclasses.asdict(self)


class CSharpParser:
    _USING_RE = re.compile(
        r"^using\s+(?P<static>static\s+)?(?:(?P<alias>\w+)\s*=\s*)?(?P<ns>[\w.]+)\s*;",
        re.MULTILINE,
    )
    _NS_RE = re.compile(r"namespace\s+([\w.]+)", re.MULTILINE)
    _CLASS_RE = re.compile(
        r"(?P<doc>(?:\s*///[^\n]*\n)*)?"
        r"(?P<attrs>(?:\s*\[[^\]]+\]\s*\n)+)?"
        r"(?P<mods>(?:public|private|protected|internal|abstract|static|sealed|partial|readonly)\s+)*"
        r"(?P<kind>class|interface|enum|record|struct)\s+"
        r"(?P<name>\w+)"
        r"(?:<[^>]+>)?"
        r"(?:\s*:\s*(?P<bases>[^{]+?))?"
        r"\s*\{"
    )
    _METHOD_RE = re.compile(
        r"(?P<attrs>(?:\s*\[[^\]]+\]\s*\n)+)?"
        r"(?P<mods>(?:public|private|protected|internal|static|virtual|override|abstract|async|new|sealed)\s+)*"
        r"(?P<ret>[\w<>?,\[\] .?]+?)\s+"
        r"(?P<name>[A-Z]\w*)\s*"
        r"(?:<[^>]+>)?"
        r"\s*\((?P<params>[^)]*)\)"
        r"\s*(?:\{|=>|;)",
    )
    _PROP_RE = re.compile(
        r"(?P<mods>(?:public|private|protected|internal|static|virtual|override|abstract|required)\s+)*"
        r"(?P<type>[\w<>?,\[\] .?]+?)\s+"
        r"(?P<name>[A-Z]\w*)\s*"
        r"\{(?P<body>[^}]*)\}",
    )
    _ATTR_RE = re.compile(r"\[(?P<attr>[^\]]+)\]")
    _HTTP_METHOD_ATTRS = {
        "HttpGet": "GET", "HttpPost": "POST", "HttpPut": "PUT",
        "HttpPatch": "PATCH", "HttpDelete": "DELETE",
        "Route": None,
    }
    _DI_RE = re.compile(
        r"\.Add(?P<lifetime>Singleton|Scoped|Transient)"
        r"\s*<\s*(?P<service>[\w.]+)"
        r"(?:\s*,\s*(?P<impl>[\w.]+))?\s*>"
        r"|\.Add(?P<lifetime2>Singleton|Scoped|Transient)"
        r"\s*\(\s*typeof\s*\(\s*(?P<service2>[\w.]+)\s*\)"
    )
    _MINIMAL_API_RE = re.compile(
        r"app\.Map(?P<method>Get|Post|Put|Patch|Delete|)\s*"
        r'\(\s*"(?P<path>[^"]+)"',
    )

    def parse(self, path: Path, source: str) -> CSharpFileAnalysis:
        lines = source.splitlines()
        analysis = CSharpFileAnalysis(path=str(path))
        analysis.has_program_cs = path.name in ("Program.cs", "Startup.cs")

        # Usings
        analysis.usings = self._parse_usings(source)

        # Namespace
        ns_m = self._NS_RE.search(source)
        if ns_m:
            analysis.namespace = ns_m.group(1)

        # Classes
        for m in self._CLASS_RE.finditer(source):
            cls = self._build_class(m, source, lines, str(path), analysis.namespace)
            analysis.classes.append(cls)

        # DI registrations
        for m in self._DI_RE.finditer(source):
            line = source[: m.start()].count("\n") + 1
            lifetime = m.group("lifetime") or m.group("lifetime2") or ""
            service = m.group("service") or m.group("service2") or ""
            impl = m.group("impl")
            analysis.di_registrations.append(DiEndpoint(
                lifetime=lifetime, service=service, implementation=impl, line=line
            ))

        # Minimal API routes
        for m in self._MINIMAL_API_RE.finditer(source):
            line = source[: m.start()].count("\n") + 1
            method = m.group("method").upper() or "MAP"
            analysis.minimal_api_routes.append({
                "method": method,
                "path": m.group("path"),
                "line": line,
            })

        return analysis

    def _parse_usings(self, source: str) -> list[CSharpUsing]:
        out = []
        for m in self._USING_RE.finditer(source):
            line = source[: m.start()].count("\n") + 1
            out.append(CSharpUsing(
                namespace=m.group("ns"),
                alias=m.group("alias"),
                is_static=bool(m.group("static")),
                line=line,
            ))
        return out

    def _build_class(self, m: re.Match, source: str, lines: list[str], path: str, ns: str) -> CSharpClass:
        name = m.group("name")
        kind = m.group("kind")
        mods = (m.group("mods") or "").lower()
        bases_raw = (m.group("bases") or "").strip()
        bases = [b.strip().split("<")[0] for b in bases_raw.split(",") if b.strip()]
        attrs_raw = m.group("attrs") or ""
        attributes = [a.strip() for a in self._ATTR_RE.findall(attrs_raw)]
        doc = self._extract_doc(m.group("doc") or "")

        # Controller detection
        is_controller = (
            any("Controller" in a for a in attributes)
            or any("Controller" in b for b in bases)
            or name.endswith("Controller")
        )

        # Route prefix
        route_prefix = None
        for attr in attributes:
            rm = re.search(r'Route\s*\(\s*"([^"]+)"', attr)
            if rm:
                route_prefix = rm.group(1)

        line = source[: m.start()].count("\n") + 1
        body_end = self._find_block_end(source, m.end(), lines)
        body = "\n".join(lines[line:body_end])

        cls = CSharpClass(
            name=name,
            kind=kind,
            namespace=ns,
            bases=[b for b in bases if not b.endswith("Controller")],
            interfaces=[b for b in bases if b.startswith("I") and b[1:2].isupper()],
            attributes=attributes,
            is_abstract="abstract" in mods,
            is_static="static" in mods,
            is_controller=is_controller,
            route_prefix=route_prefix,
            docstring=doc,
            line=line,
            line_end=body_end,
            file=path,
        )
        cls.methods = self._parse_methods(body, line, route_prefix)
        cls.properties = self._parse_properties(body, line)
        return cls

    def _parse_methods(self, body: str, base_line: int, route_prefix: str | None) -> list[CSharpMethod]:
        methods = []
        seen: set[str] = set()
        for m in self._METHOD_RE.finditer(body):
            name = m.group("name")
            if name in seen or name in ("If", "For", "While", "Return", "New"):
                continue
            seen.add(name)
            mods = (m.group("mods") or "").lower()
            attrs_raw = m.group("attrs") or ""
            attributes = [a.strip() for a in self._ATTR_RE.findall(attrs_raw)]
            line = base_line + body[: m.start()].count("\n")

            # HTTP method detection
            http_method = None
            route = None
            for attr in attributes:
                for attr_name, hm in self._HTTP_METHOD_ATTRS.items():
                    if attr_name in attr:
                        http_method = hm
                        rm = re.search(r'"([^"]+)"', attr)
                        if rm:
                            route = rm.group(1)
                        break

            methods.append(CSharpMethod(
                name=name,
                return_type=m.group("ret").strip(),
                params=m.group("params").strip()[:120],
                attributes=attributes,
                is_async="async" in mods,
                is_static="static" in mods,
                is_abstract="abstract" in mods,
                is_override="override" in mods,
                is_virtual="virtual" in mods,
                http_method=http_method,
                route=f"{route_prefix or ''}/{route or ''}".strip("/") or None,
                line=line,
            ))
        return methods[:80]

    def _parse_properties(self, body: str, base_line: int) -> list[CSharpProperty]:
        props = []
        seen: set[str] = set()
        for m in self._PROP_RE.finditer(body):
            name = m.group("name")
            if name in seen:
                continue
            seen.add(name)
            mods = (m.group("mods") or "").lower()
            body_inner = m.group("body")
            accessors = re.findall(r"\b(get|set|init)\b", body_inner)
            line = base_line + body[: m.start()].count("\n")
            props.append(CSharpProperty(
                name=name,
                type=m.group("type").strip(),
                accessors=accessors,
                is_static="static" in mods,
                is_abstract="abstract" in mods,
                line=line,
            ))
        return props[:50]

    def _extract_doc(self, raw: str) -> str | None:
        lines = [l.strip().lstrip("/").strip() for l in raw.strip().splitlines()]
        text = " ".join(l for l in lines if l and not l.startswith("<"))
        return text.strip() or None

    def _find_block_end(self, source: str, pos: int, lines: list[str]) -> int:
        start_line = source[:pos].count("\n")
        depth = 0
        found = False
        for i in range(start_line, min(len(lines), start_line + 800)):
            for ch in lines[i]:
                if ch == "{":
                    depth += 1
                    found = True
                elif ch == "}":
                    depth -= 1
                    if found and depth == 0:
                        return i + 1
        return min(len(lines), start_line + 200)
