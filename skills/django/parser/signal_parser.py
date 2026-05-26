import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class SignalConnection:
    signal: str
    receiver: str
    sender: str | None = None
    file: Path = None
    line: int = 0


@dataclass
class SignalDefinition:
    name: str
    file: Path
    line: int


class SignalParser:
    """Parses Django signal connections and definitions."""

    BUILT_IN_SIGNALS = {
        "post_save", "pre_save", "post_delete", "pre_delete",
        "m2m_changed", "post_migrate", "pre_migrate",
        "request_started", "request_finished",
    }

    def parse(self, tree: ast.Module, file: Path) -> tuple[list[SignalConnection], list[SignalDefinition]]:
        connections: list[SignalConnection] = []
        definitions: list[SignalDefinition] = []
        self._walk(tree, file, connections, definitions)
        return connections, definitions

    def _walk(self, node: ast.AST, file: Path, connections: list, definitions: list) -> None:
        for child in ast.iter_child_nodes(node):
            # @receiver(signal, sender=Model)
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in child.decorator_list:
                    if isinstance(dec, ast.Call):
                        func = dec.func
                        dec_name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")
                        if dec_name == "receiver":
                            signal_name = self._signal_name(dec.args[0]) if dec.args else "unknown"
                            sender = None
                            for kw in dec.keywords:
                                if kw.arg == "sender":
                                    sender = ast.unparse(kw.value) if hasattr(ast, "unparse") else "?"
                            connections.append(SignalConnection(
                                signal=signal_name,
                                receiver=child.name,
                                sender=sender,
                                file=file,
                                line=child.lineno,
                            ))

            # signal.connect(receiver, sender=Model)
            elif isinstance(child, ast.Expr) and isinstance(child.value, ast.Call):
                call = child.value
                func = call.func
                if isinstance(func, ast.Attribute) and func.attr == "connect":
                    signal_name = self._attr_name(func.value)
                    receiver_name = ""
                    if call.args and isinstance(call.args[0], ast.Name):
                        receiver_name = call.args[0].id
                    sender = None
                    for kw in call.keywords:
                        if kw.arg == "sender":
                            try:
                                sender = ast.unparse(kw.value)
                            except Exception:
                                pass
                    if signal_name:
                        connections.append(SignalConnection(
                            signal=signal_name,
                            receiver=receiver_name,
                            sender=sender,
                            file=file,
                            line=child.lineno,
                        ))

            # Signal() definitions
            elif isinstance(child, ast.Assign):
                for target in child.targets:
                    if isinstance(target, ast.Name) and isinstance(child.value, ast.Call):
                        call_name = self._call_name(child.value)
                        if call_name and "Signal" in call_name:
                            definitions.append(SignalDefinition(
                                name=target.id, file=file, line=child.lineno
                            ))

            self._walk(child, file, connections, definitions)

    def _signal_name(self, node: ast.expr) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return node.attr
        return "unknown"

    def _attr_name(self, node: ast.expr) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return node.attr
        return ""

    def _call_name(self, call: ast.Call) -> str | None:
        func = call.func
        if isinstance(func, ast.Name):
            return func.id
        if isinstance(func, ast.Attribute):
            return func.attr
        return None
