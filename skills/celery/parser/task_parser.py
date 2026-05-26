import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class CeleryTask:
    name: str
    file: Path
    line: int
    queue: str | None = None
    bind: bool = False
    retry: bool = False
    decorators: list[str] = field(default_factory=list)
    docstring: str | None = None


class TaskParser:
    """Extracts @shared_task / @app.task decorated functions."""

    def parse(self, tree: ast.Module, file: Path) -> tuple[list[CeleryTask], list[str]]:
        tasks: list[CeleryTask] = []
        apps: list[str] = []

        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in ("app", "celery_app"):
                        if isinstance(node.value, ast.Call):
                            apps.append(target.id)

        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            celery_decs = []
            queue = None
            bind = False
            retry = False
            for dec in node.decorator_list:
                name = self._dec_name(dec)
                if not name:
                    continue
                if "task" in name or "periodic_task" in name:
                    celery_decs.append(name)
                    if isinstance(dec, ast.Call):
                        for kw in dec.keywords:
                            if kw.arg == "queue" and isinstance(kw.value, ast.Constant):
                                queue = str(kw.value.value)
                            if kw.arg == "bind" and isinstance(kw.value, ast.Constant):
                                bind = bool(kw.value.value)
                            if kw.arg == "autoretry_for":
                                retry = True

            if not celery_decs:
                continue

            doc = ast.get_docstring(node)
            tasks.append(
                CeleryTask(
                    name=node.name,
                    file=file,
                    line=node.lineno,
                    queue=queue,
                    bind=bind,
                    retry=retry,
                    decorators=celery_decs,
                    docstring=doc,
                )
            )
        return tasks, apps

    def _dec_name(self, dec: ast.expr) -> str | None:
        if isinstance(dec, ast.Name):
            return dec.id
        if isinstance(dec, ast.Attribute):
            return dec.attr
        if isinstance(dec, ast.Call):
            return self._dec_name(dec.func)
        return None
