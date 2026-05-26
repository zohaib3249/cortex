import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ImportDetail:
    file: Path
    line: int
    source_module: str
    names: list[str] = field(default_factory=list)
    aliases: dict[str, str] = field(default_factory=dict)
    is_star: bool = False
    is_relative: bool = False
    level: int = 0


class ImportParser:
    """Deep import analysis — star imports, relative imports, aliases, re-exports."""

    def parse(self, tree: ast.Module, file: Path) -> list[ImportDetail]:
        results: list[ImportDetail] = []
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    results.append(ImportDetail(
                        file=file,
                        line=node.lineno,
                        source_module=alias.name,
                        names=[alias.asname or alias.name],
                        aliases={alias.asname: alias.name} if alias.asname else {},
                    ))
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                names = []
                aliases = {}
                is_star = False

                for alias in node.names:
                    if alias.name == "*":
                        is_star = True
                    else:
                        names.append(alias.asname or alias.name)
                        if alias.asname:
                            aliases[alias.asname] = alias.name

                results.append(ImportDetail(
                    file=file,
                    line=node.lineno,
                    source_module=module,
                    names=names,
                    aliases=aliases,
                    is_star=is_star,
                    is_relative=node.level > 0,
                    level=node.level,
                ))
        return results

    def find_star_imports(self, results: list[ImportDetail]) -> list[ImportDetail]:
        return [r for r in results if r.is_star]

    def find_re_exports(self, tree: ast.Module, file: Path) -> list[str]:
        """Names assigned in __all__ = [...]"""
        for node in ast.iter_child_nodes(tree):
            if (isinstance(node, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets)):
                if isinstance(node.value, (ast.List, ast.Tuple)):
                    return [
                        elt.s for elt in node.value.elts
                        if isinstance(elt, ast.Constant) and isinstance(elt.s, str)
                    ]
        return []
