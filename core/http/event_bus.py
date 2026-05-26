import asyncio
from dataclasses import dataclass, field
from typing import Any
import time


@dataclass
class Event:
    type: str
    data: Any = None
    timestamp: float = field(default_factory=time.time)


class EventBus:
    def __init__(self):
        self._subscribers: list[asyncio.Queue] = []

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers = [s for s in self._subscribers if s is not q]

    def publish(self, event_type: str, data: Any = None) -> None:
        event = Event(type=event_type, data=data)
        for q in list(self._subscribers):
            if not q.full():
                q.put_nowait(event)


_bus = EventBus()


def get_bus() -> EventBus:
    return _bus
