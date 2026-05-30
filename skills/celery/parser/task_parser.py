"""Parse Celery task declarations and beat schedules from a Python AST.

What's recognized:

  Task decorators (any name containing 'task' or 'periodic_task',
  including project-specific wrappers like @db_transactional_task):

    @shared_task                              -> bare
    @shared_task(name='...', queue='...',
                 max_retries=5, bind=True,
                 retry_backoff=True, ...)
    @app.task / @celery_app.task
    @periodic_task(run_every=...)              -> beat schedule inferred

  Celery app instantiations:

    app = Celery('proj', broker='...', backend='...')

  Beat schedules:

    app.conf.beat_schedule = { 'name': { 'task': '...',
                                         'schedule': crontab(...) }, ... }
    @app.on_after_configure.connect / @app.on_after_finalize.connect
        # body containing sender.add_periodic_task(...)

The retry / time-limit / rate-limit kwargs are surfaced as structured
fields on `CeleryTask` so the dashboard and MCP query tools can answer
"what's the retry policy of `send_emails`?" without re-parsing.
"""

import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class CeleryRetryPolicy:
    """Retry knobs declared on a task decorator. Every field is optional
    because most tasks set only one or two."""
    max_retries: int | None = None
    default_retry_delay: int | None = None
    retry_backoff: bool | int | None = None
    retry_backoff_max: int | None = None
    retry_jitter: bool | None = None
    # Comma-joined exception class names from `autoretry_for=(A, B)`.
    autoretry_for: str | None = None


@dataclass
class CeleryTask:
    name: str                          # Python function name
    file: Path
    line: int
    canonical_name: str | None = None  # Celery `name=...` kwarg (registry key)
    queue: str | None = None
    bind: bool = False
    retry: bool = False                # legacy convenience: any retry knob set
    retry_policy: CeleryRetryPolicy = field(default_factory=CeleryRetryPolicy)
    time_limit: int | None = None
    soft_time_limit: int | None = None
    rate_limit: str | None = None
    acks_late: bool | None = None
    priority: int | None = None
    is_periodic: bool = False          # @periodic_task or registered via beat
    schedule: str | None = None        # human-readable schedule expression
    decorators: list[str] = field(default_factory=list)
    docstring: str | None = None


@dataclass
class CeleryApp:
    """A `Celery(...)` instantiation."""
    var_name: str                  # `app` / `celery_app`
    project_name: str | None = None
    broker: str | None = None
    backend: str | None = None
    file: Path | None = None
    line: int = 0


@dataclass
class BeatScheduleEntry:
    name: str                # dict key, e.g. 'cleanup-every-hour'
    task: str | None         # task canonical name
    schedule: str | None     # crontab(...)/timedelta(...) unparsed
    args: str | None = None
    kwargs_repr: str | None = None
    file: Path | None = None
    line: int = 0


class TaskParser:
    """Extracts Celery tasks, app instantiations, and beat schedules."""

    def parse(
        self, tree: ast.Module, file: Path
    ) -> tuple[list[CeleryTask], list[CeleryApp], list[BeatScheduleEntry]]:
        tasks: list[CeleryTask] = []
        apps: list[CeleryApp] = []
        schedules: list[BeatScheduleEntry] = []

        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                ap = self._extract_celery_app(node, file)
                if ap:
                    apps.append(ap)
                schedules.extend(self._extract_beat_schedule_assign(node, file))

            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                t = self._extract_task(node, file)
                if t:
                    tasks.append(t)
                schedules.extend(self._extract_beat_in_on_after(node, file))

        return tasks, apps, schedules

    # ── celery app -----------------------------------------------------

    @staticmethod
    def _extract_celery_app(node: ast.Assign, file: Path) -> CeleryApp | None:
        if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            return None
        var = node.targets[0].id
        if var not in ("app", "celery_app", "celery"):
            return None
        if not isinstance(node.value, ast.Call):
            return None
        func_name = ""
        f = node.value.func
        if isinstance(f, ast.Name):
            func_name = f.id
        elif isinstance(f, ast.Attribute):
            func_name = f.attr
        if func_name != "Celery":
            return None

        proj = None
        if node.value.args and isinstance(node.value.args[0], ast.Constant):
            proj = str(node.value.args[0].value)

        broker = backend = None
        for kw in node.value.keywords:
            if kw.arg == "broker" and isinstance(kw.value, ast.Constant):
                broker = str(kw.value.value)
            elif kw.arg == "backend" and isinstance(kw.value, ast.Constant):
                backend = str(kw.value.value)

        return CeleryApp(
            var_name=var,
            project_name=proj,
            broker=broker,
            backend=backend,
            file=file,
            line=node.lineno,
        )

    # ── task decorator -------------------------------------------------

    def _extract_task(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        file: Path,
    ) -> CeleryTask | None:
        celery_decs: list[str] = []
        kwargs: dict = {}
        is_periodic = False
        for dec in node.decorator_list:
            dname = self._dec_name(dec) or ""
            if not dname:
                continue
            short = dname.rsplit(".", 1)[-1]
            if "task" not in short.lower() and short != "periodic_task":
                continue
            celery_decs.append(dname)
            if short == "periodic_task":
                is_periodic = True
            if isinstance(dec, ast.Call):
                for kw in dec.keywords:
                    if not kw.arg:
                        continue
                    try:
                        kwargs[kw.arg] = ast.literal_eval(kw.value)
                    except Exception:
                        try:
                            kwargs[kw.arg] = ast.unparse(kw.value)
                        except Exception:
                            pass

        if not celery_decs:
            return None

        rp = CeleryRetryPolicy(
            max_retries=_as_int(kwargs.get("max_retries")),
            default_retry_delay=_as_int(kwargs.get("default_retry_delay")),
            retry_backoff=kwargs.get("retry_backoff"),
            retry_backoff_max=_as_int(kwargs.get("retry_backoff_max")),
            retry_jitter=kwargs.get("retry_jitter") if isinstance(
                kwargs.get("retry_jitter"), bool
            ) else None,
            autoretry_for=_stringify_exception_tuple(kwargs.get("autoretry_for")),
        )
        any_retry = any(getattr(rp, k) is not None for k in rp.__dataclass_fields__)

        schedule = None
        if "run_every" in kwargs:
            schedule = _stringify(kwargs.get("run_every"))
        elif "schedule" in kwargs:
            schedule = _stringify(kwargs.get("schedule"))

        return CeleryTask(
            name=node.name,
            file=file,
            line=node.lineno,
            canonical_name=kwargs.get("name") if isinstance(kwargs.get("name"), str) else None,
            queue=kwargs.get("queue") if isinstance(kwargs.get("queue"), str) else None,
            bind=bool(kwargs.get("bind")) if "bind" in kwargs else False,
            retry=any_retry,
            retry_policy=rp,
            time_limit=_as_int(kwargs.get("time_limit")),
            soft_time_limit=_as_int(kwargs.get("soft_time_limit")),
            rate_limit=kwargs.get("rate_limit") if isinstance(kwargs.get("rate_limit"), str) else None,
            acks_late=kwargs.get("acks_late") if isinstance(kwargs.get("acks_late"), bool) else None,
            priority=_as_int(kwargs.get("priority")),
            is_periodic=is_periodic,
            schedule=schedule,
            decorators=celery_decs,
            docstring=ast.get_docstring(node),
        )

    # ── beat schedule -- dict literal ---------------------------------

    def _extract_beat_schedule_assign(
        self, node: ast.Assign, file: Path
    ) -> list[BeatScheduleEntry]:
        # Matches `app.conf.beat_schedule = { ... }`.
        if len(node.targets) != 1:
            return []
        target = node.targets[0]
        if not isinstance(target, ast.Attribute):
            return []
        if target.attr != "beat_schedule":
            return []
        if not isinstance(node.value, ast.Dict):
            return []
        out: list[BeatScheduleEntry] = []
        for k, v in zip(node.value.keys, node.value.values):
            entry_name = ""
            if isinstance(k, ast.Constant):
                entry_name = str(k.value)
            if not isinstance(v, ast.Dict):
                continue
            out.append(self._build_beat_entry(entry_name, v, file, node.lineno))
        return out

    # ── beat schedule -- @app.on_after_configure.connect body ---------

    def _extract_beat_in_on_after(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        file: Path,
    ) -> list[BeatScheduleEntry]:
        out: list[BeatScheduleEntry] = []
        decorated_for_after = any(
            ("on_after_configure" in (self._dec_name(d) or ""))
            or ("on_after_finalize" in (self._dec_name(d) or ""))
            for d in node.decorator_list
        )
        if not decorated_for_after:
            return []
        for inner in ast.walk(node):
            if not isinstance(inner, ast.Call):
                continue
            if not isinstance(inner.func, ast.Attribute):
                continue
            if inner.func.attr != "add_periodic_task":
                continue
            schedule = task = name = None
            args = list(inner.args)
            if args:
                schedule = _stringify(args[0])
            if len(args) >= 2:
                task = _stringify(args[1])
            for kw in inner.keywords:
                if kw.arg == "name" and isinstance(kw.value, ast.Constant):
                    name = str(kw.value.value)
            out.append(BeatScheduleEntry(
                name=name or task or "(unnamed)",
                task=task,
                schedule=schedule,
                file=file,
                line=inner.lineno,
            ))
        return out

    # ── helpers --------------------------------------------------------

    def _build_beat_entry(
        self, entry_name: str, val: ast.Dict, file: Path, line: int
    ) -> BeatScheduleEntry:
        task = schedule = args = kw_repr = None
        for k, v in zip(val.keys, val.values):
            if not isinstance(k, ast.Constant):
                continue
            key = str(k.value)
            if key == "task" and isinstance(v, ast.Constant):
                task = str(v.value)
            elif key == "schedule":
                schedule = _stringify(v)
            elif key == "args":
                args = _stringify(v)
            elif key == "kwargs":
                kw_repr = _stringify(v)
        return BeatScheduleEntry(
            name=entry_name,
            task=task,
            schedule=schedule,
            args=args,
            kwargs_repr=kw_repr,
            file=file,
            line=line,
        )

    def _dec_name(self, dec: ast.expr) -> str | None:
        if isinstance(dec, ast.Name):
            return dec.id
        if isinstance(dec, ast.Attribute):
            # Build dotted path so callers can substring-match on
            # `on_after_configure` even when the source is
            # `@app.on_after_configure.connect`.
            chunks: list[str] = []
            cur: ast.expr | None = dec
            while isinstance(cur, ast.Attribute):
                chunks.append(cur.attr)
                cur = cur.value
            if isinstance(cur, ast.Name):
                chunks.append(cur.id)
            return ".".join(reversed(chunks)) if chunks else None
        if isinstance(dec, ast.Call):
            return self._dec_name(dec.func)
        return None


# ── module helpers ---------------------------------------------------


def _as_int(v) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        try:
            return int(v)
        except ValueError:
            return None
    return None


def _stringify(node_or_value) -> str | None:
    """Best-effort stringify of an AST node OR an already-literal value.

    For fields like `schedule` where the source might be
    `crontab(minute=0, hour='*/2')` and we want the user to see exactly
    that text rather than a Python repr of a partial parse.
    """
    if node_or_value is None:
        return None
    if isinstance(node_or_value, ast.AST):
        try:
            return ast.unparse(node_or_value)
        except Exception:
            return None
    return str(node_or_value)


def _stringify_exception_tuple(v) -> str | None:
    """`autoretry_for=(IOError, ValueError)` arrives as a tuple of class
    names after `ast.literal_eval`; before, as a string from `unparse`."""
    if v is None:
        return None
    if isinstance(v, (list, tuple)):
        return ",".join(str(x) for x in v)
    return str(v)
