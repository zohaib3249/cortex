import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class SerializerField:
    name: str
    field_type: str
    read_only: bool = False
    write_only: bool = False
    required: bool = True
    source: str | None = None


@dataclass
class DjangoSerializer:
    name: str
    file: Path
    line: int
    model: str | None = None
    fields_declaration: str = ""   # "__all__" or list repr
    fields: list[SerializerField] = field(default_factory=list)
    validators: list[str] = field(default_factory=list)
    nested: list[str] = field(default_factory=list)   # nested serializer names


SERIALIZER_BASES = {"Serializer", "ModelSerializer", "HyperlinkedModelSerializer",
                    "ListSerializer", "BaseSerializer"}


class SerializerParser:
    def parse(self, tree: ast.Module, file: Path) -> list[DjangoSerializer]:
        results = []
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.ClassDef) and self._is_serializer(node):
                results.append(self._extract(node, file))
        return results

    def _is_serializer(self, node: ast.ClassDef) -> bool:
        for base in node.bases:
            name = self._base_name(base)
            if name and any(name.endswith(b) for b in SERIALIZER_BASES):
                return True
        return False

    def _extract(self, node: ast.ClassDef, file: Path) -> DjangoSerializer:
        ser = DjangoSerializer(name=node.name, file=file, line=node.lineno)
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Assign):
                self._extract_field(child, ser)
            elif isinstance(child, ast.ClassDef) and child.name == "Meta":
                self._extract_meta(child, ser)
        return ser

    def _extract_field(self, node: ast.Assign, ser: DjangoSerializer) -> None:
        if not (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            return
        fname = node.targets[0].id
        if fname.startswith("_") or not isinstance(node.value, ast.Call):
            return

        call = node.value
        ftype = self._call_name(call)
        if not ftype:
            return

        kwargs = {}
        for kw in call.keywords:
            if kw.arg:
                try:
                    kwargs[kw.arg] = ast.literal_eval(kw.value)
                except Exception:
                    try:
                        kwargs[kw.arg] = ast.unparse(kw.value)
                    except Exception:
                        pass

        if ftype.endswith("Serializer"):
            ser.nested.append(ftype)

        ser.fields.append(SerializerField(
            name=fname,
            field_type=ftype,
            read_only=bool(kwargs.get("read_only", False)),
            write_only=bool(kwargs.get("write_only", False)),
            required=bool(kwargs.get("required", True)),
            source=kwargs.get("source"),
        ))

    def _extract_meta(self, meta: ast.ClassDef, ser: DjangoSerializer) -> None:
        for child in ast.iter_child_nodes(meta):
            if isinstance(child, ast.Assign):
                for target in child.targets:
                    if not isinstance(target, ast.Name):
                        continue
                    if target.id == "model":
                        if isinstance(child.value, ast.Name):
                            ser.model = child.value.id
                        elif isinstance(child.value, ast.Attribute):
                            ser.model = child.value.attr
                    elif target.id == "fields":
                        try:
                            ser.fields_declaration = ast.literal_eval(child.value)
                        except Exception:
                            try:
                                ser.fields_declaration = ast.unparse(child.value)
                            except Exception:
                                pass
                    elif target.id == "validators":
                        if isinstance(child.value, (ast.List, ast.Tuple)):
                            for elt in child.value.elts:
                                if isinstance(elt, ast.Call):
                                    fn = elt.func
                                    name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
                                    if name:
                                        ser.validators.append(name)

    def _base_name(self, node) -> str | None:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return f"{node.value.id}.{node.attr}" if isinstance(node.value, ast.Name) else node.attr
        return None

    def _call_name(self, call: ast.Call) -> str | None:
        func = call.func
        if isinstance(func, ast.Name):
            return func.id
        if isinstance(func, ast.Attribute):
            return func.attr
        return None
