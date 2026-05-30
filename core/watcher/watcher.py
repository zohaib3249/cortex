import asyncio
import logging
from pathlib import Path

from watchdog.events import FileSystemEventHandler, FileSystemEvent
from watchdog.observers import Observer

from .change_event import ChangeType
from .change_event import ChangeEvent
from .debouncer import Debouncer
from .ignore_rules import IgnoreRules
from .dispatcher import Dispatcher

logger = logging.getLogger(__name__)


class _Handler(FileSystemEventHandler):
    """Filesystem event router.

    Note: cortexignore changes are NOT handled here. The config-watch poller
    in core.config_reload already detects edits to cortex.toml and cortexignore,
    and routes the reload through FileWatcher.reload_with_diff().
    """

    def __init__(self, debouncer: Debouncer, ignore: IgnoreRules):
        self._debouncer = debouncer
        self._ignore = ignore

    def _handle(self, path: str, change_type: ChangeType) -> None:
        p = Path(path)
        if self._ignore.should_ignore(p):
            return
        self._debouncer.push(p, change_type)

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._handle(event.src_path, ChangeType.MODIFIED)

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._handle(event.src_path, ChangeType.CREATED)

    def on_deleted(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._handle(event.src_path, ChangeType.DELETED)

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._handle(event.src_path, ChangeType.DELETED)
            self._handle(event.dest_path, ChangeType.CREATED)


class FileWatcher:
    def __init__(
        self,
        repo_path: Path,
        debounce_ms: int,
        ignore_patterns: list[str],
        dispatcher: Dispatcher,
        storage=None,
        active_skills: list[str] | None = None,
    ):
        self._repo_path = repo_path
        self._debouncer = Debouncer(debounce_ms)
        self._ignore = IgnoreRules(ignore_patterns, repo_path, active_skills=active_skills)
        self._dispatcher = dispatcher
        self._storage = storage
        self._observer: Observer | None = None
        self._stopped = False
        self._loop: asyncio.AbstractEventLoop | None = None

    def apply_watcher_config(self, ignore_patterns: list[str]) -> None:
        """Reload TOML watcher patterns and recompile rules. No reindex."""
        self._ignore.set_toml_patterns(ignore_patterns)
        self._ignore.reload()
        logger.info("watcher ignore rules reloaded")

    async def reload_with_diff(self, ignore_patterns: list[str] | None = None) -> None:
        """Reload ignore rules and diff-reindex against the database.

        Called by the config-watch poller whenever cortex.toml or cortexignore
        changes. Files newly matched by the rules are purged, files newly
        allowed are indexed.
        """
        logger.info("ignore rules changed — diff-reindexing")
        before: set[Path] = set()
        if self._storage is not None:
            try:
                before = {p.resolve() for p in self._storage.files.all_paths()}
            except Exception as e:
                logger.warning(f"could not snapshot indexed files: {e}")

        if ignore_patterns is not None:
            self._ignore.set_toml_patterns(ignore_patterns)
        self._ignore.reload()

        after = {p.resolve() for p in self._ignore.iter_indexable_files()}

        removed = before - after
        added = after - before
        for path in removed:
            await self._dispatcher.dispatch(
                ChangeEvent(path=path, type=ChangeType.DELETED)
            )
        for path in added:
            await self._dispatcher.dispatch(
                ChangeEvent(path=path, type=ChangeType.CREATED)
            )
        logger.info("ignore diff applied: -%d +%d", len(removed), len(added))

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._debouncer.bind(self._loop)
        handler = _Handler(self._debouncer, self._ignore)
        self._observer = Observer()
        self._observer.schedule(handler, str(self._repo_path), recursive=True)
        self._observer.start()
        logger.info(f"watching: {self._repo_path}")
        # Run the initial sweep on a separate task so the watcher's event
        # loop (`await self._debouncer.get()` below) is reachable
        # immediately — dashboard / MCP requests can interleave with the
        # sweep instead of waiting for it to finish. Without this, a large
        # repo's initial index could delay live file-change handling by
        # tens of seconds.
        asyncio.create_task(self._process_existing_files(),
                            name="cortex-initial-sweep")

        try:
            while not self._stopped:
                event = await self._debouncer.get()
                if event is None or self._stopped:
                    self._debouncer.task_done()
                    break
                await self._dispatcher.dispatch(event)
                self._debouncer.task_done()
        finally:
            if self._observer.is_alive():
                self._observer.stop()
                self._observer.join()

    def stop(self) -> None:
        self._stopped = True
        self._debouncer.wake()
        if self._observer and self._observer.is_alive():
            self._observer.stop()

    async def _process_existing_files(self) -> None:
        """Initial sweep of every indexable file under repo_path.

        Runs as a background asyncio task so HTTP / MCP requests are not
        blocked. Yields explicitly every batch so live file changes that
        arrive during the sweep can interleave fairly.
        """
        count = 0
        logger.info(
            f"initial index starting (background): {self._repo_path}"
        )
        BATCH = 25
        for path in self._ignore.iter_indexable_files():
            if self._stopped:
                break
            await self._dispatcher.dispatch(
                ChangeEvent(path=path, type=ChangeType.CREATED)
            )
            count += 1
            # Periodic yield so the event loop can service incoming HTTP
            # requests, WebSocket events, and watcher debouncer pushes
            # even on huge repos where the sweep takes tens of seconds.
            if count % BATCH == 0:
                await asyncio.sleep(0)

        logger.info(f"initial index complete: {count} files")
