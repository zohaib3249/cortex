"""Go source parser — regex-based, no cgo/tree-sitter required.

Extracts: packages, structs, interfaces, functions, methods,
          HTTP handlers (net/http, gin, echo, fiber, chi),
          routes, middleware, imports.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class GoImport:
    path: str
    alias: str | None = None
    line: int = 0


@dataclass
class GoField:
    name: str
    type: str
    tag: str | None = None
    line: int = 0


@dataclass
class GoMethod:
    name: str
    receiver: str | None = None
    params: str = ""
    returns: str = ""
    is_exported: bool = False
    is_test: bool = False
    is_handler: bool = False
    line: int = 0
    line_end: int = 0
    docstring: str | None = None


@dataclass
class GoStruct:
    name: str
    fields: list[GoField] = field(default_factory=list)
    embeds: list[str] = field(default_factory=list)
    implements: list[str] = field(default_factory=list)
    is_exported: bool = False
    docstring: str | None = None
    line: int = 0
    line_end: int = 0


@dataclass
class GoInterface:
    name: str
    methods: list[str] = field(default_factory=list)
    is_exported: bool = False
    docstring: str | None = None
    line: int = 0


@dataclass
class RouteInfo:
    method: str
    path: str
    handler: str
    framework: str
    line: int = 0


@dataclass
class GoFileAnalysis:
    path: str
    package: str = ""
    imports: list[GoImport] = field(default_factory=list)
    structs: list[GoStruct] = field(default_factory=list)
    interfaces: list[GoInterface] = field(default_factory=list)
    functions: list[GoMethod] = field(default_factory=list)
    routes: list[RouteInfo] = field(default_factory=list)
    has_main: bool = False
    framework: str | None = None

    def to_dict(self) -> dict:
        import dataclasses
        return dataclasses.asdict(self)


class GoParser:
    _PKG_RE = re.compile(r"^package\s+(\w+)", re.MULTILINE)
    _IMPORT_BLOCK_RE = re.compile(r'import\s*\(([^)]+)\)', re.DOTALL)
    _IMPORT_SINGLE_RE = re.compile(r'^import\s+"([^"]+)"', re.MULTILINE)
    _STRUCT_RE = re.compile(
        r"(?P<doc>(?://[^\n]*\n)*)?"
        r"type\s+(?P<name>[A-Z]\w*)\s+struct\s*\{"
    )
    _IFACE_RE = re.compile(
        r"(?P<doc>(?://[^\n]*\n)*)?"
        r"type\s+(?P<name>[A-Z]\w*)\s+interface\s*\{"
    )
    _FUNC_RE = re.compile(
        r"^func\s+"
        r"(?:\((?P<recv>[^)]+)\)\s+)?"
        r"(?P<name>\w+)"
        r"\s*\((?P<params>[^)]*)\)"
        r"\s*(?P<returns>[^{]*)"
        r"\s*\{",
        re.MULTILINE,
    )
    _FIELD_RE = re.compile(
        r"^\s+(?P<name>[A-Z]\w*(?:,\s*[A-Z]\w*)*)\s+(?P<type>[\w.*\[\]{}]+)"
        r"(?:\s+`(?P<tag>[^`]+)`)?\s*$",
        re.MULTILINE,
    )
    _EMBED_RE = re.compile(r"^\s+(?P<embed>[A-Z]\w*)\s*$", re.MULTILINE)

    # HTTP route patterns for gin/echo/fiber/chi/net-http
    _ROUTE_PATTERNS = [
        (re.compile(
            r'(?:r|router|e|app|g|v\d+|api)\.'
            r'(?P<method>GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD|Handle|Any)'
            r'\s*\(\s*"(?P<path>[^"]+)"\s*,\s*(?P<handler>[\w.]+)',
        ), "gin/echo/fiber/chi"),
        (re.compile(
            r'http\.Handle(?:Func)?\s*\(\s*"(?P<path>[^"]+)"\s*,\s*(?P<handler>[\w.]+)',
        ), "net/http"),
        (re.compile(
            r'mux\.(?P<method>HandleFunc|Handle)\s*\(\s*"(?P<path>[^"]+)"\s*,\s*(?P<handler>[\w.]+)',
        ), "gorilla/mux"),
    ]

    def parse(self, path: Path, source: str) -> GoFileAnalysis:
        lines = source.splitlines()
        analysis = GoFileAnalysis(path=str(path))

        # Package
        pkg_m = self._PKG_RE.search(source)
        if pkg_m:
            analysis.package = pkg_m.group(1)
        analysis.has_main = analysis.package == "main" and "func main()" in source

        # Imports
        analysis.imports = self._parse_imports(source)
        analysis.framework = self._detect_framework(analysis.imports)

        # Structs
        for m in self._STRUCT_RE.finditer(source):
            s = self._build_struct(m, source, lines)
            analysis.structs.append(s)

        # Interfaces
        for m in self._IFACE_RE.finditer(source):
            line = source[: m.start()].count("\n") + 1
            body_start = m.end()
            body_end = self._find_block_end(source, body_start, lines)
            body = "\n".join(lines[line - 1:body_end])
            methods = re.findall(r"^\s+(\w+)\s*\(", body, re.MULTILINE)
            analysis.interfaces.append(GoInterface(
                name=m.group("name"),
                methods=methods,
                is_exported=m.group("name")[0].isupper(),
                docstring=self._extract_doc(m.group("doc")),
                line=line,
            ))

        # Functions & methods
        for m in self._FUNC_RE.finditer(source):
            line = source[: m.start()].count("\n") + 1
            name = m.group("name")
            recv = (m.group("recv") or "").strip()
            params = (m.group("params") or "").strip()
            returns = (m.group("returns") or "").strip()
            is_handler = self._is_handler(params, returns, analysis.framework)
            doc = self._extract_doc_before(source, m.start())
            fn = GoMethod(
                name=name,
                receiver=recv or None,
                params=params[:120],
                returns=returns[:80],
                is_exported=name[0].isupper() if name else False,
                is_test=name.startswith("Test") or name.startswith("Benchmark"),
                is_handler=is_handler,
                line=line,
                docstring=doc,
            )
            analysis.functions.append(fn)

        # Routes
        for pat, framework in self._ROUTE_PATTERNS:
            for m in pat.finditer(source):
                line = source[: m.start()].count("\n") + 1
                analysis.routes.append(RouteInfo(
                    method=m.groupdict().get("method", "GET"),
                    path=m.groupdict().get("path", ""),
                    handler=m.groupdict().get("handler", ""),
                    framework=framework,
                    line=line,
                ))

        return analysis

    def _parse_imports(self, source: str) -> list[GoImport]:
        imports = []
        # Block imports
        for block_m in self._IMPORT_BLOCK_RE.finditer(source):
            for line_m in re.finditer(
                r'(?:(?P<alias>\w+)\s+)?"(?P<path>[^"]+)"',
                block_m.group(1),
            ):
                line = source[: block_m.start() + line_m.start()].count("\n") + 1
                imports.append(GoImport(
                    path=line_m.group("path"),
                    alias=line_m.group("alias"),
                    line=line,
                ))
        # Single imports
        for m in self._IMPORT_SINGLE_RE.finditer(source):
            line = source[: m.start()].count("\n") + 1
            imports.append(GoImport(path=m.group(1), line=line))
        return imports

    def _detect_framework(self, imports: list[GoImport]) -> str | None:
        paths = {i.path for i in imports}
        if any("gin-gonic/gin" in p for p in paths):
            return "gin"
        if any("labstack/echo" in p for p in paths):
            return "echo"
        if any("gofiber/fiber" in p for p in paths):
            return "fiber"
        if any("go-chi/chi" in p for p in paths):
            return "chi"
        if any("gorilla/mux" in p for p in paths):
            return "gorilla"
        if "net/http" in paths:
            return "net/http"
        return None

    def _build_struct(self, m: re.Match, source: str, lines: list[str]) -> GoStruct:
        name = m.group("name")
        line = source[: m.start()].count("\n") + 1
        body_end = self._find_block_end(source, m.end(), lines)
        body = "\n".join(lines[line:body_end])
        fields = []
        embeds = []
        for fm in self._FIELD_RE.finditer(body):
            for n in fm.group("name").split(","):
                n = n.strip()
                if n:
                    fields.append(GoField(
                        name=n,
                        type=fm.group("type"),
                        tag=fm.group("tag"),
                        line=line + body[: fm.start()].count("\n"),
                    ))
        for em in self._EMBED_RE.finditer(body):
            e = em.group("embed")
            if e and e not in ("struct", "interface"):
                embeds.append(e)
        return GoStruct(
            name=name,
            fields=fields[:50],
            embeds=embeds,
            is_exported=name[0].isupper(),
            docstring=self._extract_doc(m.group("doc") if "doc" in m.groupdict() else ""),
            line=line,
            line_end=body_end,
        )

    def _is_handler(self, params: str, returns: str, framework: str | None) -> bool:
        # net/http handler: (w http.ResponseWriter, r *http.Request)
        if "ResponseWriter" in params and "Request" in params:
            return True
        # gin: (*gin.Context) / c *gin.Context
        if "gin.Context" in params:
            return True
        # echo: (echo.Context) / (c echo.Context)
        if "echo.Context" in params:
            return True
        # fiber: (*fiber.Ctx)
        if "fiber.Ctx" in params:
            return True
        return False

    def _find_block_end(self, source: str, pos: int, lines: list[str]) -> int:
        start_line = source[:pos].count("\n")
        depth = 0
        found = False
        for i in range(start_line, min(len(lines), start_line + 600)):
            for ch in lines[i]:
                if ch == "{":
                    depth += 1
                    found = True
                elif ch == "}":
                    depth -= 1
                    if found and depth == 0:
                        return i + 1
        return min(len(lines), start_line + 100)

    def _extract_doc(self, raw: str | None) -> str | None:
        if not raw:
            return None
        lines = [l.lstrip("/ ").strip() for l in raw.strip().splitlines()]
        return " ".join(l for l in lines if l) or None

    def _extract_doc_before(self, source: str, pos: int) -> str | None:
        preceding = source[max(0, pos - 400):pos]
        lines = preceding.splitlines()
        doc_lines = []
        for line in reversed(lines):
            s = line.strip()
            if s.startswith("//"):
                doc_lines.insert(0, s[2:].strip())
            else:
                break
        return " ".join(doc_lines).strip() or None
