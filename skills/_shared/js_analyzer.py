"""
Deep JS/TS/JSX source analysis — components, hooks, API calls, imports, JSDoc.
Used by react, nextjs, and typescript skills.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any


@dataclass
class ImportInfo:
    module: str
    names: list[str] = field(default_factory=list)
    line: int = 0
    is_type_only: bool = False


@dataclass
class ApiCallInfo:
    url: str
    method: str | None = None
    line: int = 0
    library: str = "fetch"
    symbol_context: str | None = None


@dataclass
class HookInfo:
    name: str
    line: int
    dependencies: list[str] = field(default_factory=list)
    is_custom: bool = False


@dataclass
class PropInfo:
    name: str
    type: str = ""
    optional: bool = False
    default: str | None = None


@dataclass
class ComponentInfo:
    name: str
    file: str
    line_start: int
    line_end: int
    kind: str  # function | arrow | class | memo
    docstring: str | None = None
    props: list[PropInfo] = field(default_factory=list)
    hooks: list[HookInfo] = field(default_factory=list)
    jsx_children: list[str] = field(default_factory=list)
    jsx_usage: list[str] = field(default_factory=list)  # components rendered
    api_calls: list[ApiCallInfo] = field(default_factory=list)
    state_vars: list[str] = field(default_factory=list)
    is_default_export: bool = False
    is_client_component: bool = False
    is_server_component: bool = False


@dataclass
class FileAnalysis:
    path: str
    imports: list[ImportInfo] = field(default_factory=list)
    exports: list[str] = field(default_factory=list)
    components: list[ComponentInfo] = field(default_factory=list)
    hooks: list[HookInfo] = field(default_factory=list)
    api_calls: list[ApiCallInfo] = field(default_factory=list)
    types: list[dict] = field(default_factory=list)
    contexts: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class JavaScriptAnalyzer:
    HOOK_RE = re.compile(
        r"\b(use[A-Z][a-zA-Z0-9]*)\s*\(",
    )
    JSX_COMPONENT_RE = re.compile(r"<([A-Z][a-zA-Z0-9_]*)(?:\s|>|/)")
    FETCH_RE = re.compile(
        r"""(?:fetch)\s*\(\s*['"`]([^'"`]+)['"`]""",
        re.IGNORECASE,
    )
    AXIOS_RE = re.compile(
        r"""axios\.(get|post|put|patch|delete)\s*\(\s*['"`]([^'"`]+)['"`]""",
        re.IGNORECASE,
    )
    API_PATH_RE = re.compile(r"""['"`](/api/[^'"`?]+)['"`]""")
    USE_QUERY_RE = re.compile(
        r"""use(?:Query|Mutation|SWR|InfiniteQuery)\s*\(\s*(?:['"`]([^'"`]+)['"`]|\[)""",
    )
    RTK_QUERY_RE = re.compile(
        r"""\.injectEndpoints\s*\(|(\w+Api)\s*=\s*createApi""",
    )

    def analyze(self, path: Path, source: str) -> FileAnalysis:
        rel = str(path)
        analysis = FileAnalysis(path=rel)
        analysis.imports = self._parse_imports(source)
        analysis.exports = self._parse_exports(source)
        analysis.types = self._parse_types(source)
        analysis.contexts = self._parse_contexts(source, rel)

        is_client = '"use client"' in source or "'use client'" in source
        is_server = '"use server"' in source or "'use server'" in source

        for comp in self._parse_components(path, source):
            comp.is_client_component = is_client
            comp.is_server_component = is_server
            comp.imports_block = None
            block = self._line_range(source, comp.line_start, comp.line_end)
            if not block:
                block = self._function_block(source, comp.line_start) or ""
            if block:
                comp.hooks = self._hooks_in_block(block, comp.line_start)
                comp.jsx_children = self._jsx_children(block)
                comp.jsx_usage = list(set(comp.jsx_children))
                comp.api_calls = self._api_calls_in_block(block, comp.line_start, comp.name)
                comp.state_vars = self._state_vars(block)
                if not comp.docstring:
                    comp.docstring = self._jsdoc_before(source, comp.line_start)
            analysis.components.append(comp)

        file_hooks = self._standalone_hooks(source, rel)
        analysis.hooks = file_hooks
        analysis.api_calls = self._file_api_calls(source, rel)
        self._assign_api_calls_to_components(analysis)
        return analysis

    def _assign_api_calls_to_components(self, analysis: FileAnalysis) -> None:
        comps = sorted(analysis.components, key=lambda c: c.line_start)
        all_calls = list(analysis.api_calls)
        for i, comp in enumerate(comps):
            end = comps[i + 1].line_start if i + 1 < len(comps) else 10**9
            comp.api_calls = [
                c for c in all_calls
                if comp.line_start <= c.line < end
            ]

    def _parse_imports(self, source: str) -> list[ImportInfo]:
        imports = []
        for m in re.finditer(
            r"^import\s+(?:type\s+)?(?:\{([^}]+)\}|(\w+))\s+from\s+['\"]([^'\"]+)['\"]",
            source,
            re.MULTILINE,
        ):
            line = source[: m.start()].count("\n") + 1
            names = []
            if m.group(1):
                names = [n.strip().split(" as ")[0].strip() for n in m.group(1).split(",")]
            elif m.group(2):
                names = [m.group(2)]
            imports.append(
                ImportInfo(
                    module=m.group(3),
                    names=names,
                    line=line,
                    is_type_only="import type" in m.group(0),
                )
            )
        for m in re.finditer(r"^import\s+['\"]([^'\"]+)['\"]", source, re.MULTILINE):
            imports.append(
                ImportInfo(
                    module=m.group(1),
                    line=source[: m.start()].count("\n") + 1,
                )
            )
        return imports

    def _parse_exports(self, source: str) -> list[str]:
        exports = []
        for m in re.finditer(
            r"export\s+(?:default\s+)?(?:async\s+)?(?:function|class|const|let)\s+(\w+)",
            source,
        ):
            exports.append(m.group(1))
        for m in re.finditer(r"export\s+\{([^}]+)\}", source):
            for part in m.group(1).split(","):
                name = part.strip().split(" as ")[0].strip()
                if name:
                    exports.append(name)
        return list(dict.fromkeys(exports))

    def _parse_types(self, source: str) -> list[dict]:
        types = []
        for m in re.finditer(
            r"(?:export\s+)?(?:interface|type)\s+(\w+)(?:<[^>]+>)?(?:\s+extends\s+([\w,\s]+))?\s*\{([^}]*)\}",
            source,
            re.DOTALL,
        ):
            fields = []
            for line in m.group(3).splitlines():
                fm = re.match(r"\s*(\w+)(\?)?:\s*(.+?);?\s*$", line.strip())
                if fm:
                    fields.append({
                        "name": fm.group(1),
                        "type": fm.group(3).strip(),
                        "optional": fm.group(2) == "?",
                    })
            types.append({
                "name": m.group(1),
                "extends": [e.strip() for e in (m.group(2) or "").split(",") if e.strip()],
                "fields": fields,
                "line": source[: m.start()].count("\n") + 1,
            })
        return types

    def _parse_contexts(self, source: str, file: str) -> list[dict]:
        contexts = []
        for m in re.finditer(
            r"(?:const|let)\s+(\w+)\s*=\s*(?:React\.)?createContext\s*\(",
            source,
        ):
            name = m.group(1)
            contexts.append({
                "name": name,
                "file": file,
                "line": source[: m.start()].count("\n") + 1,
                "providers": len(re.findall(rf"<{name}\.Provider", source)),
                "consumers": len(re.findall(rf"useContext\s*\(\s*{name}\s*\)", source)),
            })
        return contexts

    def _parse_components(self, path: Path, source: str) -> list[ComponentInfo]:
        components = []
        seen: set[str] = set()

        patterns = [
            (r"export\s+default\s+function\s+(\w+)", "function", True),
            (r"export\s+function\s+(\w+)", "function", False),
            (r"export\s+const\s+(\w+)\s*=\s*(?:React\.)?(?:memo\s*\()?(?:async\s*)?\([^)]*\)\s*=>", "arrow", False),
            (r"function\s+(\w+)\s*\([^)]*\)\s*\{", "function", False),
            (r"const\s+(\w+)\s*=\s*(?:React\.)?(?:memo\s*\()?(?:async\s*)?\([^)]*\)\s*=>", "arrow", False),
            (r"export\s+default\s+class\s+(\w+)", "class", True),
            (r"class\s+(\w+)\s+extends\s+(?:React\.)?(?:Component|PureComponent)", "class", False),
        ]

        for pat, kind, is_default in patterns:
            for m in re.finditer(pat, source):
                name = m.group(1)
                if not name or not name[0].isupper():
                    if kind != "function" or not self._looks_like_component_name(name):
                        continue
                if name in seen:
                    continue
                seen.add(name)
                line = source[: m.start()].count("\n") + 1
                end = self._estimate_block_end(source, m.end())
                props = self._props_from_signature(source, m.start(), m.end())
                components.append(
                    ComponentInfo(
                        name=name,
                        file=str(path),
                        line_start=line,
                        line_end=end,
                        kind=kind,
                        docstring=self._jsdoc_before(source, line),
                        props=props,
                        is_default_export=is_default,
                    )
                )
        return components

    def _looks_like_component_name(self, name: str) -> bool:
        return bool(name) and name[0].isupper()

    def _props_from_signature(self, source: str, start: int, end: int) -> list[PropInfo]:
        sig = source[start:end]
        m = re.search(r"\{\s*([^}]+)\s*\}\s*:", sig)
        if not m:
            m = re.search(r"\(\s*\{\s*([^}]+)\s*\}", sig)
        if not m:
            return []
        props = []
        for part in m.group(1).split(","):
            part = part.strip()
            if not part:
                continue
            optional = False
            if ":" in part:
                name, typ = part.split(":", 1)
                name = name.strip()
                typ = typ.strip()
            else:
                name = part.split("=")[0].strip()
                typ = ""
            if name.endswith("?"):
                optional = True
                name = name[:-1]
            props.append(PropInfo(name=name, type=typ, optional=optional))
        return props

    def _line_range(self, source: str, start_line: int, end_line: int) -> str:
        lines = source.splitlines()
        if start_line < 1:
            return ""
        s = max(0, start_line - 1)
        e = min(len(lines), end_line)
        return "\n".join(lines[s:e])

    def _function_block(self, source: str, start_line: int) -> str | None:
        lines = source.splitlines()
        if start_line < 1 or start_line > len(lines):
            return None
        idx = start_line - 1
        chunk = "\n".join(lines[idx : idx + 400])
        brace = chunk.find("{")
        if brace < 0:
            return chunk[:2000]
        depth = 0
        for i, ch in enumerate(chunk[brace:]):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return chunk[: brace + i + 1]
        return chunk

    def _estimate_block_end(self, source: str, pos: int) -> int:
        lines = source.splitlines()
        start = source[:pos].count("\n")
        depth = 0
        found = False
        for i in range(start, min(len(lines), start + 300)):
            for ch in lines[i]:
                if ch == "{":
                    depth += 1
                    found = True
                elif ch == "}":
                    depth -= 1
                    if found and depth == 0:
                        return i + 1
        return min(len(lines), start + 120)

    def _hooks_in_block(self, block: str, base_line: int) -> list[HookInfo]:
        hooks = []
        for m in self.HOOK_RE.finditer(block):
            name = m.group(1)
            line = base_line + block[: m.start()].count("\n")
            deps = []
            if name == "useEffect" or name == "useMemo" or name == "useCallback":
                deps = self._extract_hook_deps(block, m.end())
            hooks.append(
                HookInfo(
                    name=name,
                    line=line,
                    dependencies=deps,
                    is_custom=name not in (
                        "useState", "useEffect", "useContext", "useReducer",
                        "useCallback", "useMemo", "useRef", "useLayoutEffect",
                    ),
                )
            )
        return hooks

    def _extract_hook_deps(self, block: str, pos: int) -> list[str]:
        rest = block[pos : pos + 500]
        m = re.search(r"\[([^\]]*)\]", rest)
        if not m:
            return []
        return [d.strip() for d in m.group(1).split(",") if d.strip()]

    def _jsx_children(self, block: str) -> list[str]:
        return list(dict.fromkeys(self.JSX_COMPONENT_RE.findall(block)))

    def _api_calls_in_block(self, block: str, base_line: int, ctx: str) -> list[ApiCallInfo]:
        calls = []
        for m in self.FETCH_RE.finditer(block):
            calls.append(
                ApiCallInfo(
                    url=m.group(1),
                    method=None,
                    line=base_line + block[: m.start()].count("\n"),
                    library="fetch",
                    symbol_context=ctx,
                )
            )
        for m in self.AXIOS_RE.finditer(block):
            calls.append(
                ApiCallInfo(
                    url=m.group(2),
                    method=m.group(1).upper(),
                    line=base_line + block[: m.start()].count("\n"),
                    library="axios",
                    symbol_context=ctx,
                )
            )
        for m in self.API_PATH_RE.finditer(block):
            calls.append(
                ApiCallInfo(
                    url=m.group(1),
                    line=base_line + block[: m.start()].count("\n"),
                    library="inline",
                    symbol_context=ctx,
                )
            )
        for m in self.USE_QUERY_RE.finditer(block):
            calls.append(
                ApiCallInfo(
                    url=m.group(1),
                    line=base_line + block[: m.start()].count("\n"),
                    library="react-query",
                    symbol_context=ctx,
                )
            )
        return calls

    def _state_vars(self, block: str) -> list[str]:
        return list(dict.fromkeys(re.findall(r"useState\s*\(\s*[^)]*\)", block)[:20]))[:10]

    def _standalone_hooks(self, source: str, file: str) -> list[HookInfo]:
        hooks = []
        for m in re.finditer(
            r"export\s+(?:const|function)\s+(use[A-Z][a-zA-Z0-9]*)\s*[=(:]",
            source,
        ):
            hooks.append(
                HookInfo(
                    name=m.group(1),
                    line=source[: m.start()].count("\n") + 1,
                    is_custom=True,
                )
            )
        return hooks

    def _file_api_calls(self, source: str, file: str) -> list[ApiCallInfo]:
        return self._api_calls_in_block(source, 1, Path(file).stem)

    def _jsdoc_before(self, source: str, line: int) -> str | None:
        lines = source.splitlines()
        idx = line - 2
        if idx < 0:
            return None
        if "*/" in lines[idx]:
            end = idx
            start = idx
            while start >= 0 and "/**" not in lines[start]:
                start -= 1
            if start >= 0:
                return "\n".join(lines[start : end + 1]).strip()
        return None
