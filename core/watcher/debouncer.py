import asyncio
from pathlib import Path
from .change_event import ChangeEvent, ChangeType


class Debouncer:
    """Batches rapid file-save events and emits one ChangeEvent per file after quiet period."""

    def __init__(self, delay_ms: int = 300):
        self._delay = delay_ms / 1000.0
        self._pending: dict[Path, tuple[ChangeType, asyncio.TimerHandle]] = {}
        self._queue: asyncio.Queue[ChangeEvent | None] = asyncio.Queue()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def push(self, path: Path, change_type: ChangeType) -> None:
        if self._loop is None:
            raise RuntimeError("Debouncer must be bound to an event loop before use")
        self._loop.call_soon_threadsafe(self._schedule, path, change_type)

    def _schedule(self, path: Path, change_type: ChangeType) -> None:
        if self._loop is None:
            raise RuntimeError("Debouncer must be bound to an event loop before use")
        if path in self._pending:
            _, handle = self._pending[path]
            handle.cancel()
        handle = self._loop.call_later(self._delay, self._emit, path, change_type)
        self._pending[path] = (change_type, handle)

    def _emit(self, path: Path, change_type: ChangeType) -> None:
        self._pending.pop(path, None)
        self._queue.put_nowait(ChangeEvent(path=path, type=change_type))

    async def get(self) -> ChangeEvent | None:
        return await self._queue.get()

    def task_done(self) -> None:
        self._queue.task_done()

    def wake(self) -> None:
        if self._loop is None:
            return
        self._loop.call_soon_threadsafe(self._queue.put_nowait, None)
