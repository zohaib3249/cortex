import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ModelField:
    name: str
    field_type: str
    kwargs: dict = field(default_factory=dict)


@dataclass
class ModelRelationship:
    name: str
    relation_type: str   # "ForeignKey", "ManyToManyField", "OneToOneField"
    to_model: str
    kwargs: dict = field(default_factory=dict)


@dataclass
class DjangoModel:
    name: str
    file: Path
    line: int
    fields: list[ModelField] = field(default_factory=list)
    relationships: list[ModelRelationship] = field(default_factory=list)
    bases: list[str] = field(default_factory=list)
    meta_options: dict = field(default_factory=dict)
    managers: list[str] = field(default_factory=list)
    docstring: str | None = None


RELATION_FIELDS = {"ForeignKey", "ManyToManyField", "OneToOneField"}
MODEL_BASES = {"Model", "models.Model", "AbstractModel", "TimeStampedModel"}


class ModelParser:
    def parse(self, tree: ast.Module, file: Path) -> list[DjangoModel]:
        models = []
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.ClassDef) and self._is_model(node):
                models.append(self._extract(node, file))
        return models

    def _is_model(self, node: ast.ClassDef) -> bool:
        for base in node.bases:
            name = self._base_name(base)
            if name and any(name.endswith(b) for b in MODEL_BASES):
                return True
        return False

    def _extract(self, node: ast.ClassDef, file: Path) -> DjangoModel:
        model = DjangoModel(
            name=node.name,
            file=file,
            line=node.lineno,
            bases=[self._base_name(b) for b in node.bases if self._base_name(b)],
            docstring=ast.get_docstring(node),
        )
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Assign):
                self._extract_field_assign(child, model)
            elif isinstance(child, ast.ClassDef) and child.name == "Meta":
                model.meta_options = self._extract_meta(child)
        return model

    def _extract_field_assign(self, node: ast.Assign, model: DjangoModel) -> None:
        if not (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            return
        field_name = node.targets[0].id
        if field_name.startswith("_") or not isinstance(node.value, ast.Call):
            return

        call = node.value
        field_type = self._call_name(call)
        if not field_type:
            return

        kwargs = self._extract_kwargs(call)

        if field_type in RELATION_FIELDS:
            to_model = ""
            if call.args:
                arg = call.args[0]
                if isinstance(arg, ast.Name):
                    to_model = arg.id
                elif isinstance(arg, ast.Constant):
                    to_model = str(arg.value)
                elif isinstance(arg, ast.Attribute):
                    to_model = f"{arg.value.id}.{arg.attr}" if isinstance(arg.value, ast.Name) else arg.attr
            model.relationships.append(ModelRelationship(
                name=field_name,
                relation_type=field_type,
                to_model=to_model,
                kwargs=kwargs,
            ))
        else:
            model.fields.append(ModelField(name=field_name, field_type=field_type, kwargs=kwargs))

    def _extract_meta(self, meta_node: ast.ClassDef) -> dict:
        opts = {}
        for child in ast.iter_child_nodes(meta_node):
            if isinstance(child, ast.Assign):
                for target in child.targets:
                    if isinstance(target, ast.Name):
                        try:
                            opts[target.id] = ast.literal_eval(child.value)
                        except Exception:
                            try:
                                opts[target.id] = ast.unparse(child.value)
                            except Exception:
                                pass
        return opts

    def _extract_kwargs(self, call: ast.Call) -> dict:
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
        return kwargs

    def _base_name(self, node: ast.expr) -> str | None:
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
            return f"{func.value.id}.{func.attr}" if isinstance(func.value, ast.Name) else func.attr
        return None
