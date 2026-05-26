from .models import FileMetadata, MetadataDiff, ClassMeta, MethodMeta, ImportMeta


class DiffEngine:
    """Compares old FileMetadata with new, returns a MetadataDiff of only what changed."""

    def diff(self, old: FileMetadata | None, new: FileMetadata) -> MetadataDiff:
        d = MetadataDiff(file=new.path)

        if old is None:
            d.added_classes = list(new.classes)
            d.added_methods = list(new.functions)
            d.added_imports = list(new.imports)
            return d

        old_classes = {c.name: c for c in old.classes}
        new_classes = {c.name: c for c in new.classes}

        d.added_classes = [c for n, c in new_classes.items() if n not in old_classes]
        d.removed_classes = [c for n, c in old_classes.items() if n not in new_classes]
        d.changed_classes = [
            c for n, c in new_classes.items()
            if n in old_classes and not self._classes_equal(old_classes[n], c)
        ]

        def _all_methods(meta: FileMetadata) -> list[MethodMeta]:
            methods = list(meta.functions)
            for cls in meta.classes:
                methods.extend(cls.methods)
            return methods

        old_funcs = {self._method_key(m): m for m in _all_methods(old)}
        new_funcs = {self._method_key(m): m for m in _all_methods(new)}

        d.added_methods = [m for k, m in new_funcs.items() if k not in old_funcs]
        d.removed_methods = [m for k, m in old_funcs.items() if k not in new_funcs]
        d.changed_methods = [
            m for k, m in new_funcs.items()
            if k in old_funcs and not self._methods_equal(old_funcs[k], m)
        ]

        old_imports = {self._import_key(i): i for i in old.imports}
        new_imports = {self._import_key(i): i for i in new.imports}

        d.added_imports = [i for k, i in new_imports.items() if k not in old_imports]
        d.removed_imports = [i for k, i in old_imports.items() if k not in new_imports]

        return d

    def _method_key(self, m: MethodMeta) -> str:
        return f"{m.class_name or ''}::{m.name}"

    def _import_key(self, i: ImportMeta) -> str:
        return f"{i.source_module}:{i.name}"

    def _classes_equal(self, a: ClassMeta, b: ClassMeta) -> bool:
        return (
            a.line_start == b.line_start
            and a.line_end == b.line_end
            and a.bases == b.bases
            and a.decorators == b.decorators
            and len(a.methods) == len(b.methods)
        )

    def _methods_equal(self, a: MethodMeta, b: MethodMeta) -> bool:
        return (
            a.line_start == b.line_start
            and a.line_end == b.line_end
            and a.returns == b.returns
            and a.decorators == b.decorators
            and len(a.arguments) == len(b.arguments)
        )
