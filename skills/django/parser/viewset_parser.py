import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ViewSetAction:
    name: str
    methods: list[str]
    url_path: str = ""
    detail: bool = False


@dataclass
class DjangoViewSet:
    name: str
    file: Path
    line: int
    bases: list[str] = field(default_factory=list)
    queryset: str = ""
    serializer_class: str = ""
    permission_classes: list[str] = field(default_factory=list)
    filter_backends: list[str] = field(default_factory=list)
    actions: list[ViewSetAction] = field(default_factory=list)
    docstring: str | None = None


VIEWSET_BASES = {
    "ViewSet", "ModelViewSet", "ReadOnlyModelViewSet",
    "GenericViewSet", "APIView", "GenericAPIView",
    "ListAPIView", "CreateAPIView", "RetrieveAPIView",
    "UpdateAPIView", "DestroyAPIView", "ListCreateAPIView",
    "RetrieveUpdateAPIView", "RetrieveDestroyAPIView",
    "RetrieveUpdateDestroyAPIView",
}


class ViewSetParser:
    def parse(self, tree: ast.Module, file: Path) -> list[DjangoViewSet]:
        results = []
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.ClassDef) and self._is_viewset(node):
                results.append(self._extract(node, file))
        return results

    def _is_viewset(self, node: ast.ClassDef) -> bool:
        for base in node.bases:
            name = self._base_name(base)
            if name and any(name.endswith(b) for b in VIEWSET_BASES):
                return True
        return False

    def _extract(self, node: ast.ClassDef, file: Path) -> DjangoViewSet:
        vs = DjangoViewSet(
            name=node.name,
            file=file,
            line=node.lineno,
            bases=[self._base_name(b) for b in node.bases if self._base_name(b)],
            docstring=ast.get_docstring(node),
        )
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Assign):
                self._extract_class_attr(child, vs)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                action = self._extract_action(child)
                if action:
                    vs.actions.append(action)
        return vs

    def _extract_class_attr(self, node: ast.Assign, vs: DjangoViewSet) -> None:
        if not (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            return
        attr = node.targets[0].id
        val = node.value

        if attr == "queryset":
            try:
                vs.queryset = ast.unparse(val)
            except Exception:
                pass
        elif attr == "serializer_class":
            if isinstance(val, ast.Name):
                vs.serializer_class = val.id
            elif isinstance(val, ast.Attribute):
                vs.serializer_class = val.attr
        elif attr == "permission_classes":
            vs.permission_classes = self._extract_name_list(val)
        elif attr == "filter_backends":
            vs.filter_backends = self._extract_name_list(val)

    def _extract_action(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> ViewSetAction | None:
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call):
                func = dec.func
                dec_name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")
                if dec_name == "action":
                    kwargs = {}
                    for kw in dec.keywords:
                        if kw.arg:
                            try:
                                kwargs[kw.arg] = ast.literal_eval(kw.value)
                            except Exception:
                                try:
                                    kwargs[kw.arg] = ast.unparse(kw.value)
                                except Exception:
                                    pass
                    methods = kwargs.get("methods", ["get"])
                    if isinstance(methods, str):
                        methods = [methods]
                    return ViewSetAction(
                        name=node.name,
                        methods=[m.lower() for m in methods],
                        url_path=kwargs.get("url_path", node.name),
                        detail=bool(kwargs.get("detail", False)),
                    )
            elif isinstance(dec, ast.Name) and dec.id in ("list", "create", "retrieve", "update", "partial_update", "destroy"):
                return ViewSetAction(name=node.name, methods=["get"])
        return None

    def _extract_name_list(self, node: ast.expr) -> list[str]:
        names = []
        if isinstance(node, (ast.List, ast.Tuple)):
            for elt in node.elts:
                name = self._base_name(elt)
                if name:
                    names.append(name)
        return names

    def _base_name(self, node) -> str | None:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return f"{node.value.id}.{node.attr}" if isinstance(node.value, ast.Name) else node.attr
        return None
