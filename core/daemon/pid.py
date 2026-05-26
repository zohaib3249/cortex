import os
import signal
from pathlib import Path


class PidFile:
    def __init__(self, path: str):
        self.path = Path(path)

    def write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(str(os.getpid()))

    def read(self) -> int | None:
        if not self.path.exists():
            return None
        try:
            return int(self.path.read_text().strip())
        except (ValueError, OSError):
            return None

    def is_running(self) -> bool:
        pid = self.read()
        if pid is None:
            return False
        try:
            os.kill(pid, 0)
            return True
        except (ProcessLookupError, PermissionError):
            return False

    def remove(self) -> None:
        if self.path.exists():
            self.path.unlink()
