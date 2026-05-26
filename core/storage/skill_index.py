"""Persist rich skill metadata under .cortex/skill_index/."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class SkillIndexStore:
    def __init__(self, project_root: Path):
        self._dir = project_root / ".cortex" / "skill_index"
        self._dir.mkdir(parents=True, exist_ok=True)

    def save(self, skill: str, data: dict) -> None:
        path = self._dir / f"{skill}.json"
        payload = {"skill": skill, "updated_at": time.time(), "data": data}
        path.write_text(json.dumps(payload, indent=2, default=str))

    def load(self, skill: str) -> dict | None:
        path = self._dir / f"{skill}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text()).get("data")
        except Exception as e:
            logger.warning(f"skill index read {skill}: {e}")
            return None

    def load_all(self) -> dict[str, dict]:
        out = {}
        for p in self._dir.glob("*.json"):
            skill = p.stem
            data = self.load(skill)
            if data is not None:
                out[skill] = data
        return out

    def remove_file(self, skill: str, file_path: str | Path) -> bool:
        """Drop one file entry from a skill index (on delete). Returns True if changed."""
        data = self.load(skill)
        if not data or "files" not in data:
            return False
        files = data["files"]
        resolved = str(Path(file_path).resolve())
        removed = False
        for key in list(files.keys()):
            if key == resolved or key.endswith(str(file_path)) or resolved in key:
                del files[key]
                removed = True
        if removed:
            self.save(skill, data)
        return removed

    def merge_file(self, skill: str, file_key: str, file_data: dict) -> None:
        current = self.load(skill) or {"files": {}, "summary": {}}
        files = current.setdefault("files", {})
        files[file_key] = file_data
        self.save(skill, current)
