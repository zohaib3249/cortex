import asyncio
import logging
from collections import deque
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
        # Ring buffer of recent LOG events so new dashboard connections can
        # backfill what happened before they opened the socket.
        self._log_backlog: deque[Event] = deque(maxlen=500)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers = [s for s in self._subscribers if s is not q]

    def publish(self, event_type: str, data: Any = None) -> None:
        event = Event(type=event_type, data=data)
        if event_type == "LOG":
            self._log_backlog.append(event)
        for q in list(self._subscribers):
            if not q.full():
                q.put_nowait(event)

    def recent_logs(self, limit: int = 200) -> list[Event]:
        if limit >= len(self._log_backlog):
            return list(self._log_backlog)
        return list(self._log_backlog)[-limit:]


_bus = EventBus()


def get_bus() -> EventBus:
    return _bus


class BusLogHandler(logging.Handler):
    """Logging handler that fans out records as LOG events on the event bus.

    Lets the dashboard live-stream `cortex start` / `cortex serve` logs over
    the existing /ws WebSocket. Used in addition to the stderr handler — never
    a replacement — so terminal output stays intact.
    """

    def __init__(self, level: int = logging.INFO):
        super().__init__(level=level)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
        except Exception:
            # Never let a logging failure raise into application code.
            return
        try:
            get_bus().publish("LOG", {
                "level": record.levelname,
                "logger": record.name,
                "message": msg,
            })
        except Exception:
            # Swallow bus errors — logging must never break the app.
            pass
