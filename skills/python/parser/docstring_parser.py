import ast
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ParsedDocstring:
    symbol: str
    file: Path
    line: int
    summary: str = ""
    params: dict[str, str] = field(default_factory=dict)
    returns: str = ""
    raises: list[str] = field(default_factory=list)
    style: str = "unknown"  # "google", "numpy", "rest", "plain"


class DocstringParser:
    """Parses Google, NumPy, and reST docstrings into structured form."""

    def parse(self, tree: ast.Module, file: Path) -> list[ParsedDocstring]:
        results: list[ParsedDocstring] = []
        self._walk(tree, file, results, prefix="")
        return results

    def _walk(self, node: ast.AST, file: Path, results: list, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                name = f"{prefix}{child.name}" if prefix else child.name
                raw = ast.get_docstring(child)
                if raw:
                    results.append(self._parse_raw(raw, name, file, child.lineno))
                self._walk(child, file, results, prefix=f"{name}.")

            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{child.name}" if prefix else child.name
                raw = ast.get_docstring(child)
                if raw:
                    results.append(self._parse_raw(raw, name, file, child.lineno))
                self._walk(child, file, results, prefix=prefix)

            else:
                self._walk(child, file, results, prefix=prefix)

    def _parse_raw(self, raw: str, symbol: str, file: Path, line: int) -> ParsedDocstring:
        style = self._detect_style(raw)
        if style == "google":
            return self._parse_google(raw, symbol, file, line)
        if style == "numpy":
            return self._parse_numpy(raw, symbol, file, line)
        if style == "rest":
            return self._parse_rest(raw, symbol, file, line)
        return ParsedDocstring(symbol=symbol, file=file, line=line, summary=raw.strip().splitlines()[0], style="plain")

    def _detect_style(self, raw: str) -> str:
        if re.search(r"\n\s*(Args|Returns|Raises|Note|Example):", raw):
            return "google"
        if re.search(r"\n\s*(Parameters|Returns|Raises)\n\s*[-—]+", raw):
            return "numpy"
        if re.search(r":param |:type |:returns:|:rtype:", raw):
            return "rest"
        return "plain"

    def _parse_google(self, raw: str, symbol: str, file: Path, line: int) -> ParsedDocstring:
        lines = raw.splitlines()
        summary = lines[0].strip()
        params: dict[str, str] = {}
        returns = ""
        raises: list[str] = []
        section = None

        for ln in lines[1:]:
            stripped = ln.strip()
            if stripped in ("Args:", "Arguments:"):
                section = "args"
            elif stripped == "Returns:":
                section = "returns"
            elif stripped in ("Raises:", "Raise:"):
                section = "raises"
            elif section == "args":
                m = re.match(r"(\w+)\s*(?:\(.*?\))?\s*:\s*(.*)", stripped)
                if m:
                    params[m.group(1)] = m.group(2)
            elif section == "returns":
                returns += stripped + " "
            elif section == "raises":
                raises.append(stripped)

        return ParsedDocstring(symbol=symbol, file=file, line=line, summary=summary,
                               params=params, returns=returns.strip(), raises=raises, style="google")

    def _parse_numpy(self, raw: str, symbol: str, file: Path, line: int) -> ParsedDocstring:
        lines = raw.splitlines()
        summary = lines[0].strip()
        params: dict[str, str] = {}
        returns = ""
        section = None

        i = 0
        while i < len(lines):
            stripped = lines[i].strip()
            if stripped in ("Parameters", "Returns", "Raises"):
                section = stripped.lower()
                i += 2
                continue
            if section == "parameters":
                m = re.match(r"(\w+)\s*:.*", stripped)
                if m and i + 1 < len(lines):
                    params[m.group(1)] = lines[i + 1].strip()
            elif section == "returns":
                returns += stripped + " "
            i += 1

        return ParsedDocstring(symbol=symbol, file=file, line=line, summary=summary,
                               params=params, returns=returns.strip(), style="numpy")

    def _parse_rest(self, raw: str, symbol: str, file: Path, line: int) -> ParsedDocstring:
        lines = raw.splitlines()
        summary = lines[0].strip()
        params: dict[str, str] = {}
        returns = ""

        for ln in lines:
            m = re.match(r":param\s+(\w+):\s*(.*)", ln.strip())
            if m:
                params[m.group(1)] = m.group(2)
            m = re.match(r":returns?:\s*(.*)", ln.strip())
            if m:
                returns = m.group(1)

        return ParsedDocstring(symbol=symbol, file=file, line=line, summary=summary,
                               params=params, returns=returns, style="rest")
