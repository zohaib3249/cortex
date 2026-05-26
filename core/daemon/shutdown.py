import asyncio
import logging
import signal

logger = logging.getLogger(__name__)


class ShutdownHandler:
    def __init__(self):
        self._event = asyncio.Event()
        self._subsystems: list[tuple[str, object]] = []

    def register(self, name: str, subsystem) -> None:
        self._subsystems.append((name, subsystem))

    def install_signal_handlers(self, loop: asyncio.AbstractEventLoop) -> None:
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, self._trigger)

    def _trigger(self) -> None:
        logger.info("Shutdown signal received")
        self._event.set()

    async def wait(self) -> None:
        await self._event.wait()

    async def run(self) -> None:
        await self._event.wait()
        await self._shutdown_all()

    async def _shutdown_all(self) -> None:
        logger.info("Shutting down subsystems...")
        for name, subsystem in reversed(self._subsystems):
            try:
                stop = getattr(subsystem, "stop", None)
                if stop:
                    result = stop()
                    if asyncio.iscoroutine(result):
                        await result
                logger.info(f"  stopped: {name}")
            except Exception as e:
                logger.warning(f"  error stopping {name}: {e}")
