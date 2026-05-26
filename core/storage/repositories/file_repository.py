import time
from pathlib import Path
from core.storage.adapters.sqlite_adapter import SqliteAdapter


class FileRepository:
    def __init__(self, db: SqliteAdapter):
        self._db = db

    def upsert(self, path: Path, language: str) -> int:
        self._db.execute(
            "INSERT INTO files (path, language, last_indexed) VALUES (?,?,?)"
            " ON CONFLICT(path) DO UPDATE SET last_indexed=excluded.last_indexed",
            (str(path), language, time.time()),
        )
        self._db.commit()
        return self._db.execute("SELECT id FROM files WHERE path=?", (str(path),)).fetchone()[0]

    def get(self, path: Path) -> dict | None:
        row = self._db.execute("SELECT * FROM files WHERE path=?", (str(path),)).fetchone()
        return dict(row) if row else None

    def delete(self, path: Path) -> None:
        self._db.execute("DELETE FROM files WHERE path=?", (str(path),))
        self._db.commit()

    def all_paths(self) -> list[Path]:
        rows = self._db.execute("SELECT path FROM files").fetchall()
        return [Path(r["path"]) for r in rows]

    def count(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
