import json
import logging
import time
from dataclasses import asdict
from pathlib import Path

from core.metadata.models import (
    FileMetadata, ClassMeta, MethodMeta, ImportMeta, ArgumentMeta, ConstantMeta
)
from core.storage.adapters.sqlite_adapter import SqliteAdapter

logger = logging.getLogger(__name__)


class SymbolRepository:
    def __init__(self, db: SqliteAdapter):
        self._db = db
        self._defer_commit = False

    def begin_batch(self) -> None:
        self._defer_commit = True

    def end_batch(self) -> None:
        if self._defer_commit:
            self._defer_commit = False
            self._db.commit()

    def _maybe_commit(self) -> None:
        if not self._defer_commit:
            self._db.commit()

    def upsert_file_metadata(self, meta: FileMetadata) -> None:
        path_str = str(meta.path)

        self._db.execute(
            "INSERT INTO files (path, language, last_indexed) VALUES (?, ?, ?)"
            " ON CONFLICT(path) DO UPDATE SET language=excluded.language, last_indexed=excluded.last_indexed",
            (path_str, meta.language, meta.last_indexed or time.time()),
        )

        row = self._db.execute("SELECT id FROM files WHERE path=?", (path_str,)).fetchone()
        file_id = row["id"]

        self._db.execute("DELETE FROM classes WHERE file_id=?", (file_id,))
        self._db.execute("DELETE FROM methods WHERE file_id=?", (file_id,))
        self._db.execute("DELETE FROM imports WHERE file_id=?", (file_id,))
        self._db.execute("DELETE FROM constants WHERE file_id=?", (file_id,))

        for cls in meta.classes:
            cur = self._db.execute(
                "INSERT INTO classes (file_id, name, line_start, line_end, bases, docstring, decorators)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    file_id, cls.name, cls.line_start, cls.line_end,
                    json.dumps(cls.bases), cls.docstring, json.dumps(cls.decorators),
                ),
            )
            class_id = cur.lastrowid

            for method in cls.methods:
                self._insert_method(file_id, class_id, cls.name, method)

        for func in meta.functions:
            self._insert_method(file_id, None, None, func)

        self._db.executemany(
            "INSERT INTO imports (file_id, name, source_module, alias, line) VALUES (?,?,?,?,?)",
            [(file_id, i.name, i.source_module, i.alias, i.line) for i in meta.imports],
        )
        self._db.executemany(
            "INSERT INTO constants (file_id, name, line, value_repr) VALUES (?,?,?,?)",
            [(file_id, c.name, c.line, c.value_repr) for c in meta.constants],
        )
        self._maybe_commit()

    def _insert_method(self, file_id: int, class_id: int | None, class_name: str | None, method: MethodMeta) -> None:
        self._db.execute(
            "INSERT INTO methods"
            " (file_id, class_id, name, class_name, line_start, line_end, returns, docstring,"
            "  decorators, arguments, is_async)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                file_id, class_id, method.name, class_name,
                method.line_start, method.line_end,
                method.returns, method.docstring,
                json.dumps(method.decorators),
                json.dumps([{"name": a.name, "type": a.type, "default": a.default} for a in method.arguments]),
                int(method.is_async),
            ),
        )

    def delete_file(self, path: Path) -> None:
        path_str = str(path.resolve())
        self._db.execute(
            "DELETE FROM refs WHERE from_file=? OR to_file=?",
            (path_str, path_str),
        )
        self._db.execute("DELETE FROM files WHERE path=?", (path_str,))
        self._maybe_commit()

    def sync_refs(self, meta: FileMetadata) -> None:
        path_str = str(meta.path)
        self._db.execute("DELETE FROM refs WHERE from_file=?", (path_str,))
        rows = []
        for method in meta.all_methods():
            from_symbol = f"{method.class_name}.{method.name}" if method.class_name else method.name
            for call in method.calls:
                rows.append((
                    path_str,
                    from_symbol,
                    str(call.file),
                    call.symbol,
                    call.line,
                ))
        if rows:
            self._db.executemany(
                "INSERT INTO refs (from_file, from_symbol, to_file, to_symbol, line)"
                " VALUES (?, ?, ?, ?, ?)",
                rows,
            )
        self._maybe_commit()

    def find_symbol(self, name: str, file_path: str | None = None) -> list[dict]:
        results = []
        if file_path:
            rows = self._db.execute(
                "SELECT m.*, f.path as file_path FROM methods m"
                " JOIN files f ON f.id = m.file_id"
                " WHERE m.name=? AND f.path=?",
                (name, file_path),
            ).fetchall()
        else:
            rows = self._db.execute(
                "SELECT m.*, f.path as file_path FROM methods m"
                " JOIN files f ON f.id = m.file_id WHERE m.name=?",
                (name,),
            ).fetchall()

        for row in rows:
            results.append(self._method_row_to_dict(row))

        class_rows = self._db.execute(
            "SELECT c.*, f.path as file_path FROM classes c"
            " JOIN files f ON f.id = c.file_id WHERE c.name=?",
            (name,),
        ).fetchall()
        for row in class_rows:
            results.append({
                "type": "class",
                "name": row["name"],
                "file": row["file_path"],
                "line_start": row["line_start"],
                "line_end": row["line_end"],
                "bases": json.loads(row["bases"]),
                "decorators": json.loads(row["decorators"]),
                "docstring": row["docstring"],
            })

        return results

    def find_usages(self, name: str) -> list[dict]:
        results = []
        seen: set[tuple] = set()

        for r in self._db.execute(
            "SELECT * FROM refs WHERE to_symbol=?", (name,)
        ).fetchall():
            key = (r["from_file"], r["from_symbol"], r["line"])
            if key not in seen:
                seen.add(key)
                results.append({
                    "from_file": r["from_file"],
                    "from_symbol": r["from_symbol"],
                    "to_symbol": r["to_symbol"],
                    "line": r["line"],
                    "kind": "call",
                })

        for r in self._db.execute(
            "SELECT f.path, i.name, i.source_module, i.line"
            " FROM imports i JOIN files f ON f.id = i.file_id"
            " WHERE i.name=?",
            (name,),
        ).fetchall():
            key = (r["path"], "import", r["line"])
            if key not in seen:
                seen.add(key)
                results.append({
                    "from_file": r["path"],
                    "from_symbol": "import",
                    "to_symbol": name,
                    "line": r["line"],
                    "source_module": r["source_module"],
                    "kind": "import",
                })

        return results

    def get_file_metadata(self, path: str) -> dict | None:
        row = self._db.execute(
            "SELECT * FROM files WHERE path=?", (path,)
        ).fetchone()
        if not row:
            # Try resolving as absolute path
            try:
                abs_path = str(Path(path).resolve())
                if abs_path != path:
                    row = self._db.execute(
                        "SELECT * FROM files WHERE path=?", (abs_path,)
                    ).fetchone()
            except Exception:
                pass
        if not row:
            # Suffix match against all stored paths
            norm = path.replace("\\", "/")
            for stored in self.all_file_paths():
                if stored.replace("\\", "/").endswith(norm):
                    row = self._db.execute(
                        "SELECT * FROM files WHERE path=?", (stored,)
                    ).fetchone()
                    if row:
                        break
        if not row:
            return None

        file_id = row["id"]
        classes = self._db.execute(
            "SELECT * FROM classes WHERE file_id=?", (file_id,)
        ).fetchall()
        methods = self._db.execute(
            "SELECT * FROM methods WHERE file_id=? AND class_id IS NULL", (file_id,)
        ).fetchall()
        imports = self._db.execute(
            "SELECT * FROM imports WHERE file_id=?", (file_id,)
        ).fetchall()
        constants = self._db.execute(
            "SELECT * FROM constants WHERE file_id=?", (file_id,)
        ).fetchall()

        return {
            "path": row["path"],
            "language": row["language"],
            "last_indexed": row["last_indexed"],
            "classes": [self._class_row_to_dict(c, file_id) for c in classes],
            "functions": [self._method_row_to_dict(m) for m in methods],
            "imports": [
                {"name": i["name"], "source_module": i["source_module"], "line": i["line"]}
                for i in imports
            ],
            "constants": [
                {"name": c["name"], "line": c["line"], "value": c["value_repr"]}
                for c in constants
            ],
        }

    def _class_row_to_dict(self, row, file_id: int) -> dict:
        methods = self._db.execute(
            "SELECT * FROM methods WHERE class_id=?", (row["id"],)
        ).fetchall()
        return {
            "type": "class",
            "name": row["name"],
            "line_start": row["line_start"],
            "line_end": row["line_end"],
            "bases": json.loads(row["bases"]),
            "decorators": json.loads(row["decorators"]),
            "docstring": row["docstring"],
            "methods": [self._method_row_to_dict(m) for m in methods],
        }

    def _method_row_to_dict(self, row) -> dict:
        return {
            "type": "method" if row["class_name"] else "function",
            "name": row["name"],
            "class_name": row["class_name"],
            "file": row["file_path"] if "file_path" in row.keys() else None,
            "line_start": row["line_start"],
            "line_end": row["line_end"],
            "returns": row["returns"],
            "docstring": row["docstring"],
            "decorators": json.loads(row["decorators"]),
            "arguments": json.loads(row["arguments"]),
            "is_async": bool(row["is_async"]),
        }

    def count_symbols(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM methods").fetchone()[0]

    def count_files(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM files").fetchone()[0]

    def all_file_paths(self) -> list[str]:
        rows = self._db.execute("SELECT path FROM files").fetchall()
        return [r["path"] for r in rows]

    # --- Graph node details (uses indexed metadata + graph edges from watcher) ---

    def build_agent_file_view(
        self,
        path: str,
        graph_storage=None,
        repo_path: Path | str | None = None,
        depth: int = 2,
    ) -> dict:
        """Structured agent view: metadata + connection graph for one file."""
        file_id = f"file:{path}"
        meta = self.get_file_metadata(path)
        connections = {"root": file_id, "nodes": [], "edges": []}
        if graph_storage:
            result = graph_storage.neighbors(file_id, depth=depth)
            data = result.to_dict()
            connections["nodes"] = data.get("nodes", [])
            connections["edges"] = data.get("edges", [])
        return {
            "path": path,
            "path_relative": self._relative_path(path, repo_path),
            "summary": self.describe_graph_node(file_id, graph_storage, repo_path),
            "metadata": meta,
            "connections": connections,
        }

    def describe_graph_node(
        self,
        node_id: str,
        graph_storage=None,
        repo_path: Path | str | None = None,
    ) -> dict:
        """Resolve a graph node id to indexed metadata (same store the watcher writes)."""
        if node_id.startswith("file:"):
            return self._describe_graph_file(node_id[5:], repo_path, graph_storage)
        if node_id.startswith("class::"):
            return self._graph_external(node_id, "class", "External / unresolved class")
        if node_id.startswith("class:"):
            parsed = self._parse_graph_node_id(node_id, "class:")
            if parsed:
                return self._describe_graph_class(parsed[0], parsed[1], repo_path, graph_storage)
        if node_id.startswith("method::"):
            return self._graph_external(node_id, "method", "External / unresolved call target")
        if node_id.startswith("method:"):
            parsed = self._parse_graph_node_id(node_id, "method:")
            if parsed:
                return self._describe_graph_method(parsed[0], parsed[1], repo_path, graph_storage)
        if node_id.startswith("function::"):
            return self._graph_external(node_id, "function", "External / unresolved call target")
        if node_id.startswith("function:"):
            parsed = self._parse_graph_node_id(node_id, "function:")
            if parsed:
                return self._describe_graph_function(parsed[0], parsed[1], repo_path, graph_storage)
        if node_id.startswith("module:"):
            return self._describe_graph_module(node_id[7:], repo_path, graph_storage)
        if node_id.startswith("exec:"):
            return self._describe_graph_exec(node_id[5:], repo_path, graph_storage)
        return self._graph_detail(node_id, "unknown", node_id, what="Unknown graph node")

    def _parse_graph_node_id(self, node_id: str, prefix: str) -> tuple[str, str] | None:
        if not node_id.startswith(prefix):
            return None
        rest = node_id[len(prefix):]
        sep = rest.rfind(":")
        if sep <= 0:
            return None
        return rest[:sep], rest[sep + 1:]

    def _relative_path(self, path: str | None, repo_path: Path | str | None) -> str | None:
        if not path:
            return None
        p = Path(path)
        if repo_path:
            try:
                return str(p.resolve().relative_to(Path(repo_path).resolve()))
            except ValueError:
                pass
        return p.name

    def _truncate_doc(self, text: str | None, limit: int = 200) -> str | None:
        if not text:
            return None
        text = " ".join(text.split())
        return text if len(text) <= limit else text[: limit - 1] + "…"

    def _graph_detail(
        self,
        node_id: str,
        kind: str,
        name: str,
        *,
        what: str,
        file: str | None = None,
        line: int | None = None,
        docstring: str | None = None,
        repo_path=None,
        callers: list | None = None,
        imports: list | None = None,
        calls: list | None = None,
        extra: dict | None = None,
    ) -> dict:
        data = {
            "id": node_id,
            "kind": kind,
            "name": name,
            "what": what,
            "file": file,
            "file_relative": self._relative_path(file, repo_path),
            "line": line,
            "docstring": self._truncate_doc(docstring),
            "callers": callers or [],
            "imports": imports or [],
            "calls": calls or [],
        }
        if extra:
            data.update(extra)
        return data

    def _describe_graph_file(self, path: str, repo_path, graph_storage) -> dict:
        meta = self.get_file_metadata(path)
        imports = self._graph_file_imports(path)
        return self._graph_detail(
            f"file:{path}", "file", Path(path).name,
            what="Python source file", file=path, repo_path=repo_path, imports=imports,
            extra={
                "language": (meta or {}).get("language"),
                "class_count": len((meta or {}).get("classes", [])),
                "function_count": len((meta or {}).get("functions", [])),
            },
        )

    def _describe_graph_class(self, path: str, name: str, repo_path, graph_storage) -> dict:
        meta = self.get_file_metadata(path)
        cls = next((c for c in (meta or {}).get("classes", []) if c["name"] == name), None)
        if not cls:
            return self._graph_detail(f"class:{path}:{name}", "class", name, what="Class", file=path, repo_path=repo_path)
        nid = f"class:{path}:{name}"
        return self._graph_detail(
            nid, "class", name, what="Class definition", file=path, repo_path=repo_path,
            line=cls.get("line_start"), docstring=cls.get("docstring"),
            callers=self._graph_callers(name, path, repo_path, name),
            imports=self._graph_file_imports(path),
            calls=self._graph_outgoing(nid, graph_storage),
            extra={"bases": cls.get("bases", []), "decorators": cls.get("decorators", [])},
        )

    def _describe_graph_method(self, path: str, qual: str, repo_path, graph_storage) -> dict:
        if "." in qual:
            class_name, method_name = qual.rsplit(".", 1)
        else:
            class_name, method_name = None, qual
        meta = self.get_file_metadata(path)
        method = None
        if meta and class_name:
            cls = next((c for c in meta.get("classes", []) if c["name"] == class_name), None)
            if cls:
                method = next((m for m in cls.get("methods", []) if m["name"] == method_name), None)
        return self._graph_method_detail(f"method:{path}:{qual}", method_name, class_name, path, method, qual, repo_path, graph_storage)

    def _describe_graph_function(self, path: str, name: str, repo_path, graph_storage) -> dict:
        meta = self.get_file_metadata(path)
        fn = next((f for f in (meta or {}).get("functions", []) if f["name"] == name), None)
        return self._graph_method_detail(f"function:{path}:{name}", name, None, path, fn, name, repo_path, graph_storage)

    def _graph_method_detail(self, node_id, name, class_name, path, method, qualified, repo_path, graph_storage):
        kind = "method" if class_name else "function"
        what = "Class method" if class_name else "Module-level function"
        display = f"{class_name}.{name}" if class_name else name
        if not method:
            return self._graph_detail(node_id, kind, display, what=what, file=path, repo_path=repo_path)
        return self._graph_detail(
            node_id, kind, display, what=what, file=path, repo_path=repo_path,
            line=method.get("line_start"), docstring=method.get("docstring"),
            callers=self._graph_callers(name, path, repo_path, qualified),
            imports=self._graph_file_imports(path),
            calls=self._graph_outgoing(node_id, graph_storage),
            extra={"returns": method.get("returns"), "decorators": method.get("decorators", []), "is_async": method.get("is_async")},
        )

    def _describe_graph_module(self, module: str, repo_path, graph_storage) -> dict:
        from core.graph.graph_models import EdgeType
        imported_by = []
        if graph_storage:
            for edge in graph_storage.all_edges():
                if edge.to_id == f"module:{module}" and edge.type == EdgeType.IMPORTS:
                    fp = edge.from_id.replace("file:", "", 1)
                    imported_by.append({"file": fp, "file_relative": self._relative_path(fp, repo_path)})
        return self._graph_detail(
            f"module:{module}", "module", module, what="Imported module / package",
            repo_path=repo_path, extra={"imported_by": imported_by[:20]},
        )

    def _describe_graph_exec(self, rest: str, repo_path, graph_storage) -> dict:
        sep = rest.rfind(":")
        if sep <= 0:
            return self._graph_detail(f"exec:{rest}", "execution", rest, what="Execution graph node", repo_path=repo_path)
        path, symbol = rest[:sep], rest[sep + 1:]
        return self._graph_detail(
            f"exec:{rest}", "execution", symbol, what="Callable in execution trace",
            file=path, repo_path=repo_path,
            callers=self._graph_callers(symbol.split(".")[-1], path, repo_path, symbol),
            calls=self._graph_outgoing(f"exec:{rest}", graph_storage),
        )

    def _graph_external(self, node_id: str, kind: str, what: str) -> dict:
        return self._graph_detail(node_id, kind, node_id.split("::", 1)[-1], what=what)

    def _graph_file_imports(self, path: str) -> list[dict]:
        meta = self.get_file_metadata(path)
        if not meta:
            return []
        return [
            {"module": i.get("source_module") or i.get("name"), "name": i.get("name"), "line": i.get("line")}
            for i in meta.get("imports", [])
        ]

    def _graph_callers(self, name: str, file_path: str, repo_path, qualified: str | None = None) -> list[dict]:
        seen: set[tuple] = set()
        results: list[dict] = []
        for row in self.find_usages(name):
            entry = {
                "from_file": row["from_file"],
                "from_file_relative": self._relative_path(row["from_file"], repo_path),
                "from_symbol": row["from_symbol"],
                "line": row["line"],
            }
            key = (entry["from_file"], entry["from_symbol"], entry["line"])
            if key not in seen:
                seen.add(key)
                results.append(entry)
        if qualified and "." in qualified:
            short = qualified.split(".")[-1]
            if short != name:
                for row in self.find_usages(short):
                    entry = {
                        "from_file": row["from_file"],
                        "from_file_relative": self._relative_path(row["from_file"], repo_path),
                        "from_symbol": row["from_symbol"],
                        "line": row["line"],
                    }
                    key = (entry["from_file"], entry["from_symbol"], entry["line"])
                    if key not in seen:
                        seen.add(key)
                        results.append(entry)
        return results[:15]

    def _graph_outgoing(self, node_id: str, graph_storage) -> list[dict]:
        if not graph_storage:
            return []
        from core.graph.graph_models import EdgeType
        calls = []
        for edge in graph_storage.all_edges():
            if edge.from_id != node_id or edge.type != EdgeType.CALLS:
                continue
            target = graph_storage._nodes.get(edge.to_id)
            calls.append({
                "target_id": edge.to_id,
                "target_label": target.label if target else edge.to_id.split("::")[-1],
                "edge_type": edge.type.value,
            })
        return calls[:15]
