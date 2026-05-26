from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
import time


class ChangeType(str, Enum):
    MODIFIED = "modified"
    CREATED = "created"
    DELETED = "deleted"


@dataclass
class ChangeEvent:
    path: Path
    type: ChangeType
    timestamp: float = field(default_factory=time.time)

    def __str__(self) -> str:
        return f"ChangeEvent({self.type.value}: {self.path})"
