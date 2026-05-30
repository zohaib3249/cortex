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
class ModelMethod:
    """A method declared on a Django model. Captures the decorators so
    callers can spot `@property`, `@cached_property`, `@classmethod`,
    `@staticmethod`, and Django-specific markers like `@action` /
    `@receiver`."""
    name: str
    line: int
    is_async: bool = False
    is_property: bool = False
    is_classmethod: bool = False
    is_staticmethod: bool = False
    decorators: list[str] = field(default_factory=list)
    docstring: str | None = None


@dataclass
class ModelManager:
    """`objects = MyManager()` or `objects = MyManager.from_queryset(...)`
    style declarations on a model. Custom managers and querysets are a
    common 'extension point' that downstream tools need to navigate."""
    name: str            # attribute name, usually `objects`
    manager_type: str    # class being instantiated, e.g. `SoftDeleteManager`
    line: int


@dataclass
class DjangoModel:
    name: str
    file: Path
    line: int
    fields: list[ModelField] = field(default_factory=list)
    relationships: list[ModelRelationship] = field(default_factory=list)
    bases: list[str] = field(default_factory=list)
    meta_options: dict = field(default_factory=dict)
    managers: list[ModelManager] = field(default_factory=list)
    methods: list[ModelMethod] = field(default_factory=list)
    is_abstract: bool = False        # Meta.abstract = True
    is_proxy: bool = False           # Meta.proxy = True
    db_table: str | None = None
    docstring: str | None = None


# Direct relation field names; we match by suffix so `models.ForeignKey`
# / `OneToOneField` both work.
RELATION_FIELDS = {"ForeignKey", "ManyToManyField", "OneToOneField"}

# Class names that "look like" a Django model regardless of base:
#   - Anything that ends in `Model` (Django convention)
#   - `models.Model` / `Model` directly
#   - Abstract / base / mixin classes that downstream models inherit from
# We additionally do a structural check (class body defines at least one
# field-like assignment via `models.SomethingField(...)` or has a `Meta`
# inner class) so we don't pick up unrelated classes that happen to end
# in `Model`.
_MODEL_NAME_SUFFIXES = (
    "Model",
    "Base",
    "Abstract",
    "Mixin",
)


class ModelParser:
    """Detect Django model classes.

    Recognition is layered (each rule is independent — any one is enough):
      1. A base name matches `models.Model` or ends in one of
         `_MODEL_NAME_SUFFIXES`. Catches `BaseModel`, `AbstractTenantModel`,
         `SoftDeleteMixin`, etc. without needing a hard-coded allowlist.
      2. The class body has a `class Meta` inner class. Strong signal —
         only Django (and SQLAlchemy via different syntax) uses this.
      3. The class body declares at least one `models.XxxField(...)` —
         catches concrete models that inherit from a project-specific
         base whose name we don't recognize at all.
    """

    def parse(self, tree: ast.Module, file: Path) -> list[DjangoModel]:
        models = []
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.ClassDef) and self._is_model(node):
                models.append(self._extract(node, file))
        return models

    def _is_model(self, node: ast.ClassDef) -> bool:
        # Rule 1: base-name heuristic
        for base in node.bases:
            name = self._base_name(base) or ""
            if not name:
                continue
            short = name.rsplit(".", 1)[-1]
            if short == "Model" or short.endswith(_MODEL_NAME_SUFFIXES):
                return True
        # Rule 2 + 3: structural — inner Meta class OR models.Field call.
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef) and child.name == "Meta":
                return True
            if isinstance(child, ast.Assign) and isinstance(child.value, ast.Call):
                fname = self._call_name(child.value) or ""
                if fname.endswith("Field") or fname in RELATION_FIELDS:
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
                # Promote a handful of well-known Meta options to top-level
                # fields so callers don't have to dig into the dict.
                model.is_abstract = bool(model.meta_options.get("abstract"))
                model.is_proxy = bool(model.meta_options.get("proxy"))
                tbl = model.meta_options.get("db_table")
                if isinstance(tbl, str):
                    model.db_table = tbl
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                m = self._extract_method(child)
                if m:
                    model.methods.append(m)
        return model

    def _extract_method(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef
    ) -> ModelMethod | None:
        # Skip dunders other than the ones that meaningfully change
        # behavior — __str__, __repr__ are useful; __init_subclass__ etc.
        # rarely are.
        keep_dunders = {"__str__", "__repr__", "__init__", "__eq__"}
        if node.name.startswith("__") and node.name not in keep_dunders:
            return None
        decs = []
        is_property = False
        is_classmethod = False
        is_staticmethod = False
        for dec in node.decorator_list:
            dname = self._dec_name(dec) or ""
            decs.append(dname)
            short = dname.rsplit(".", 1)[-1]
            if short in ("property", "cached_property"):
                is_property = True
            elif short == "classmethod":
                is_classmethod = True
            elif short == "staticmethod":
                is_staticmethod = True
        return ModelMethod(
            name=node.name,
            line=node.lineno,
            is_async=isinstance(node, ast.AsyncFunctionDef),
            is_property=is_property,
            is_classmethod=is_classmethod,
            is_staticmethod=is_staticmethod,
            decorators=decs,
            docstring=ast.get_docstring(node),
        )

    def _dec_name(self, dec: ast.expr) -> str | None:
        if isinstance(dec, ast.Name):
            return dec.id
        if isinstance(dec, ast.Attribute):
            base = self._base_name(dec)
            return base
        if isinstance(dec, ast.Call):
            return self._dec_name(dec.func)
        return None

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

        # Short name for suffix matching — `models.ForeignKey` and
        # `ForeignKey` both reduce to `ForeignKey`.
        short = field_type.rsplit(".", 1)[-1]

        # Manager declaration: `objects = MyManager()` /
        # `objects = MyManager.from_queryset(...)()`. Detect by either
        # the class name ending in 'Manager' or the call chain mentioning
        # `from_queryset` / `as_manager`.
        unparsed = ""
        try:
            unparsed = ast.unparse(call)
        except Exception:
            unparsed = ""
        looks_like_manager = (
            short.endswith("Manager")
            or "from_queryset" in unparsed
            or ".as_manager(" in unparsed
        )
        if looks_like_manager:
            model.managers.append(ModelManager(
                name=field_name,
                manager_type=field_type,
                line=node.lineno,
            ))
            return

        kwargs = self._extract_kwargs(call)

        if short in RELATION_FIELDS:
            to_model = self._extract_to_model(call)
            model.relationships.append(ModelRelationship(
                name=field_name,
                relation_type=short,
                to_model=to_model,
                kwargs=kwargs,
            ))
        elif short.endswith("Field"):
            # Concrete field (CharField, JSONField, custom *Field, …).
            # Anything else (a property assignment, a function call, …)
            # is dropped — we'd rather under-report than show garbage.
            model.fields.append(ModelField(
                name=field_name, field_type=field_type, kwargs=kwargs,
            ))

    def _extract_to_model(self, call: ast.Call) -> str:
        """Resolve a relation field's target model into a string.

        Handles:
          - ForeignKey(User)              -> 'User'
          - ForeignKey('products.Product') -> 'products.Product'
          - ForeignKey('self')             -> 'self'
          - ForeignKey(settings.AUTH_USER_MODEL) -> 'settings.AUTH_USER_MODEL'
          - Inline lambda / call expressions: ast.unparse fallback.
        """
        if not call.args:
            return ""
        arg = call.args[0]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return arg.value
        if isinstance(arg, ast.Name):
            return arg.id
        if isinstance(arg, ast.Attribute):
            return self._base_name(arg) or arg.attr
        try:
            return ast.unparse(arg)
        except Exception:
            return ""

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
