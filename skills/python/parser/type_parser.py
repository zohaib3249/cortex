import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TypeAnnotation:
    symbol: str
    type_str: str
    file: Path
    line: int
    context: str = ""   # "argument", "return", "attribute", "variable"


@dataclass
class TypedDictDef:
    name: str
    file: Path
    line: int
    fields: list[tuple[str, str]] = field(default_factory=list)


class TypeParser:
    """Extracts type annotations and TypedDict definitions from Python source."""

    def parse(self, tree: ast.Module, file: Path) -> tuple[list[TypeAnnotation], list[TypedDictDef]]:
        annotations: list[TypeAnnotation] = []
        typed_dicts: list[TypedDictDef] = []
        self._walk(tree, file, annotations, typed_dicts, class_name=None)
        return annotations, typed_dicts

    def _walk(self, node: ast.AST, file: Path, annotations: list, typed_dicts: list, class_name: str | None) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                if self._is_typed_dict(child):
                    typed_dicts.append(self._extract_typed_dict(child, file))
                self._walk(child, file, annotations, typed_dicts, class_name=child.name)

            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                context = f"{class_name}.{child.name}" if class_name else child.name
                for arg in child.args.args:
                    if arg.annotation:
                        try:
                            annotations.append(TypeAnnotation(
                                symbol=f"{context}.{arg.arg}",
                                type_str=ast.unparse(arg.annotation),
                                file=file,
                                line=arg.col_offset,
                                context="argument",
                            ))
                        except Exception:
                            pass
                if child.returns:
                    try:
                        annotations.append(TypeAnnotation(
                            symbol=context,
                            type_str=ast.unparse(child.returns),
                            file=file,
                            line=child.lineno,
                            context="return",
                        ))
                    except Exception:
                        pass
                self._walk(child, file, annotations, typed_dicts, class_name=class_name)

            elif isinstance(child, ast.AnnAssign):
                if isinstance(child.target, ast.Name) and child.annotation:
                    try:
                        context = f"{class_name}.{child.target.id}" if class_name else child.target.id
                        annotations.append(TypeAnnotation(
                            symbol=context,
                            type_str=ast.unparse(child.annotation),
                            file=file,
                            line=child.lineno,
                            context="attribute" if class_name else "variable",
                        ))
                    except Exception:
                        pass
            else:
                self._walk(child, file, annotations, typed_dicts, class_name=class_name)

    def _is_typed_dict(self, node: ast.ClassDef) -> bool:
        for base in node.bases:
            if isinstance(base, ast.Name) and base.id == "TypedDict":
                return True
            if isinstance(base, ast.Attribute) and base.attr == "TypedDict":
                return True
        return False

    def _extract_typed_dict(self, node: ast.ClassDef, file: Path) -> TypedDictDef:
        fields = []
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
                try:
                    fields.append((child.target.id, ast.unparse(child.annotation)))
                except Exception:
                    fields.append((child.target.id, "?"))
        return TypedDictDef(name=node.name, file=file, line=node.lineno, fields=fields)
