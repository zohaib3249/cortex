from typing import Callable, Awaitable
from .change_event import ChangeEvent


WatcherCallback = Callable[[ChangeEvent], Awaitable[None]]


class WatcherRegistry:
    """Skills register custom file-change callbacks here."""

    def __init__(self):
        self._callbacks: list[WatcherCallback] = []

    def register(self, callback: WatcherCallback) -> None:
        self._callbacks.append(callback)

    def unregister(self, callback: WatcherCallback) -> None:
        self._callbacks = [c for c in self._callbacks if c is not callback]

    async def dispatch(self, event: ChangeEvent) -> None:
        for cb in self._callbacks:
            await cb(event)

    @property
    def callbacks(self) -> list[WatcherCallback]:
        return list(self._callbacks)
