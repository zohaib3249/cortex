from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ArgumentMeta:
    name: str
    type: str | None = None
    default: str | None = None


@dataclass
class ReferenceMeta:
    file: Path
    line: int
    symbol: str
    context: str = ""


@dataclass
class MethodMeta:
    name: str
    file: Path
    class_name: str | None
    line_start: int
    line_end: int
    arguments: list[ArgumentMeta] = field(default_factory=list)
    returns: str | None = None
    docstring: str | None = None
    decorators: list[str] = field(default_factory=list)
    is_async: bool = False
    called_by: list[ReferenceMeta] = field(default_factory=list)
    calls: list[ReferenceMeta] = field(default_factory=list)


@dataclass
class ClassMeta:
    name: str
    file: Path
    line_start: int
    line_end: int
    bases: list[str] = field(default_factory=list)
    docstring: str | None = None
    decorators: list[str] = field(default_factory=list)
    methods: list[MethodMeta] = field(default_factory=list)


@dataclass
class ConstantMeta:
    name: str
    file: Path
    line: int
    value_repr: str | None = None


@dataclass
class ImportMeta:
    name: str
    file: Path
    line: int
    source_module: str | None = None
    alias: str | None = None


@dataclass
class FileMetadata:
    path: Path
    language: str
    classes: list[ClassMeta] = field(default_factory=list)
    functions: list[MethodMeta] = field(default_factory=list)
    imports: list[ImportMeta] = field(default_factory=list)
    constants: list[ConstantMeta] = field(default_factory=list)
    last_indexed: float = 0.0

    def all_methods(self) -> list[MethodMeta]:
        methods = list(self.functions)
        for cls in self.classes:
            methods.extend(cls.methods)
        return methods


@dataclass
class MetadataDiff:
    file: Path
    added_classes: list[ClassMeta] = field(default_factory=list)
    removed_classes: list[ClassMeta] = field(default_factory=list)
    changed_classes: list[ClassMeta] = field(default_factory=list)
    added_methods: list[MethodMeta] = field(default_factory=list)
    removed_methods: list[MethodMeta] = field(default_factory=list)
    changed_methods: list[MethodMeta] = field(default_factory=list)
    added_imports: list[ImportMeta] = field(default_factory=list)
    removed_imports: list[ImportMeta] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return any([
            self.added_classes, self.removed_classes, self.changed_classes,
            self.added_methods, self.removed_methods, self.changed_methods,
            self.added_imports, self.removed_imports,
        ])
