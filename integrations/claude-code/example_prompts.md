# Cortex — ready-to-paste prompts

Fill in `<PLACEHOLDERS>` and paste directly into chat.

---

## Understand this codebase

```
Run get_repo_overview(budget=6000) then get_architecture_summary().
Tell me what each top-level folder owns in one sentence.
List the 5 most important files and what they control.
Identify the primary framework, core domain models, and entry points.
Use Cortex MCP tools only — do not read raw files.
```

---

## Add a feature

```
I want to add: <DESCRIBE FEATURE>

Before writing any code:
1. search_codebase("<KEYWORD>") — does this already exist?
2. find_symbol("<NEW_CLASS_OR_FUNCTION_NAME>") — would this be a duplicate?
3. get_file_metadata("<HUB_FILE>") — which file should I extend?

Then list every file that changes and what changes in each one.
Wait for my approval before implementing.
After implementing: get_code_issues(path="<EACH_FILE>", limit=30) on every modified file.
```

---

## Debug an issue

```
Bug: <PASTE ERROR OR DESCRIBE SYMPTOM>
Where: <URL, component, or command where it happens>

1. find_symbol("<SYMBOL_FROM_STACK_TRACE>") — locate it exactly
2. get_code(path="...", symbol="...") — read only the failing function
3. trace_request_flow(url="...", method="...") — if it is an API bug
4. find_symbol_usages("<FAILING_SYMBOL>") — blast radius

State the root cause in one sentence before writing any fix.
After fixing: get_code_issues(path="<FIXED_FILE>", limit=30).
```

---

## Trace a request end-to-end

```
Trace the full flow when: <USER ACTION OR API CALL>

Cover every layer:
- Frontend: which component calls the API? (find_api_calls / list_flutter_api_calls)
- Backend: which route handles it? (trace_request_flow / get_route_handler)
- Service layer: what business logic runs? (trace_symbol_calls)
- Database: what model/table is written? (get_model_fields)
- Async: any background task triggered? (list_celery_tasks)

End with a plain-text flow diagram:
[Browser] → [Handler] → [Service] → [DB] → [Response]
```

---

## Refactor or rename

```
Rename <OLD_NAME> to <NEW_NAME> in <FILE_OR_MODULE>.

1. find_symbol_usages("<OLD_NAME>") — full blast radius first
2. find_dependencies("<FILE>") — who imports it?
3. Implement: change definition → update all callers → update all importers
4. search_codebase("<OLD_NAME>") — must return 0 results after
5. get_code_issues(path="<EACH_TOUCHED_FILE>", limit=30) on every touched file
```

---

## Review this code

```
Review <FILE_OR_FEATURE> for correctness, security, and maintainability.

1. get_file_metadata("<FILE>") — skeleton first
2. get_code_issues(path="<FILE>", limit=50) — automated issues
3. find_dependencies("<FILE>") — coupling check
4. get_code(path="...", symbol="...") — logic review per method

Report findings as:
🔴 Errors (must fix)
🟡 Warnings (should fix)
🔵 Suggestions (optional)
✅ Looks good

End with: APPROVE / REQUEST CHANGES / NEEDS DISCUSSION
```

---

## Deep search

```
Search for: <WHAT YOU ARE LOOKING FOR>

Use the search tool with filters:
- kind: class / function / method / constant
- path_filter: limit to a folder (e.g. "skills/django")
- decorator: find by decorator name (e.g. "dataclass", "property")
- returns: find by return type (e.g. "dict", "QuerySet")
- is_async: true / false
- base_class: find subclasses (e.g. "BaseModel")
- page / per_page: paginate large result sets

Example: search(query="order", kind="class", path_filter="apps/orders")
```

---

## Full workflow prompts

For complete step-by-step agent prompts: `docs/workflows/`

| Goal | File |
|------|------|
| Understand codebase | `docs/workflows/01-understand-codebase.md` |
| Add a feature | `docs/workflows/02-add-feature.md` |
| Debug an issue | `docs/workflows/03-debug-issue.md` |
| Refactor / rename | `docs/workflows/04-refactor.md` |
| Review code / PR | `docs/workflows/05-review-code.md` |
| Trace request end-to-end | `docs/workflows/06-full-stack-trace.md` |
