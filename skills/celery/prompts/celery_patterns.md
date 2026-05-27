# Cortex celery — Celery patterns

**MCP tools:**
`list_celery_tasks`, `get_celery_task`, `find_tasks_by_queue`, `list_celery_apps`

---

## What's indexed

Every `@task`, `@shared_task`, and `@app.task` decorated function:
- Task name (module-qualified, e.g. `orders.tasks.send_confirmation_email`)
- Queue name (from `queue=` kwarg)
- Bind flag (`bind=True` — task receives itself as first arg)
- Retry policy: `max_retries`, `default_retry_delay`, `retry_backoff`
- Docstring
- File and line number
- All decorator arguments

---

## Tool guide

| Goal | Tool |
|------|------|
| See all Celery tasks | `list_celery_tasks` |
| Inspect one task's retry policy and queue | `get_celery_task("send_confirmation_email")` |
| Find all tasks on a specific queue | `find_tasks_by_queue("high_priority")` |
| See all Celery app instances | `list_celery_apps` |

---

## Workflow patterns

### Before changing an API endpoint
```
list_celery_tasks
```
Always check if the endpoint triggers a background task. If so, changing the endpoint's
payload shape may break the task's arguments.

### Queue audit
```
find_tasks_by_queue("default")
find_tasks_by_queue("high_priority")
```
Understand which work is on which queue before changing worker configuration.

### Retry policy audit
```
list_celery_tasks
```
Look at `retry` field — tasks with `max_retries: 0` or no retry policy are fire-and-forget.
Tasks with `retry_backoff: true` use exponential backoff.

### Finding orphan tasks (tasks nobody calls)
1. `list_celery_tasks` — get all task names.
2. `find_symbol_usages("<task_name>.delay")` or `find_symbol_usages("<task_name>.apply_async")`.
3. Tasks with no usages may be dead code.

---

## Naming conventions

Celery task names default to `{module}.{function}` unless `name=` is overridden.
Example: task in `orders/tasks.py` named `send_email` → `orders.tasks.send_email`.

The skill stores both the Python function name (for code navigation) and the Celery task name (for runtime lookup).

---

## Pairing with other skills

- `list_celery_tasks` + Django `list_django_urls` — map API endpoints to triggered tasks.
- `find_tasks_by_queue` + Django `trace_request_flow` — full async flow from HTTP request to task.
- `get_celery_task` + `find_symbol_usages` — confirm callers use `.delay()` / `.apply_async()`.
