import asyncio
import logging
from dataclasses import dataclass
from typing import Callable, Awaitable

logger = logging.getLogger(__name__)


@dataclass
class SupervisedTask:
    name: str
    factory: Callable[[], Awaitable]
    restart_delay: float = 2.0
    max_restarts: int = 5


class Supervisor:
    def __init__(self):
        self._tasks: list[SupervisedTask] = []
        self._running: dict[str, asyncio.Task] = {}
        self._restart_counts: dict[str, int] = {}
        self._stopped = False

    def add(self, name: str, factory: Callable[[], Awaitable], restart_delay: float = 2.0) -> None:
        self._tasks.append(SupervisedTask(name=name, factory=factory, restart_delay=restart_delay))

    async def start_all(self) -> None:
        for task in self._tasks:
            self._restart_counts[task.name] = 0
            self._running[task.name] = asyncio.create_task(
                self._supervise(task), name=task.name
            )

    async def _supervise(self, task: SupervisedTask) -> None:
        while not self._stopped:
            try:
                logger.info(f"Starting subsystem: {task.name}")
                await task.factory()
                if not self._stopped:
                    logger.warning(f"Subsystem exited unexpectedly: {task.name}")
            except asyncio.CancelledError:
                return
            except Exception as e:
                count = self._restart_counts[task.name] + 1
                self._restart_counts[task.name] = count
                logger.error(f"Subsystem {task.name} crashed (restart {count}): {e}")
                if count >= task.max_restarts:
                    logger.critical(f"Subsystem {task.name} exceeded max restarts — giving up")
                    return
            if not self._stopped:
                await asyncio.sleep(task.restart_delay)

    def stop(self) -> None:
        self._stopped = True
        for t in self._running.values():
            t.cancel()

    async def wait(self) -> None:
        if self._running:
            await asyncio.gather(*self._running.values(), return_exceptions=True)
