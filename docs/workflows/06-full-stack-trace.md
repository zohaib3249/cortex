Trace the complete flow for this action end-to-end across every layer of the stack:

  ACTION: <DESCRIBE THE USER ACTION OR API CALL>
  e.g. "User clicks Place Order on the checkout page"
  e.g. "Mobile app calls POST /api/orders/"
  e.g. "Cron job triggers nightly report"

Work through every layer below. Use Cortex MCP tools at every step — do not read raw files directly.

---

**LAYER 1 — Frontend: where does it start?**

Next.js/React:
- Run `get_route_tree()` — find the page segment
- Run `find_symbol("<PAGE_OR_COMPONENT>")` — locate the component
- Run `trace_component_tree("<COMPONENT>")` — find the child that owns the button or form
- Run `find_api_calls(name="<COMPONENT>")` — what URL does it call, what method, what payload?

Flutter:
- Run `list_flutter_routes()` — find the screen
- Run `get_widget_details("<SCREEN>")` — understand the widget
- Run `list_flutter_api_calls(widget="<WIDGET>")` — URL, method, request body

Record: URL called, HTTP method, request body shape, auth headers.

---

**LAYER 2 — API gateway (Next.js BFF only — skip if direct backend call)**

Run `list_next_api_routes()` — is there a `/api/<path>` route handler in between?
Run `trace_data_fetching(page="<PAGE>")` — what fetch() calls does the page make?

---

**LAYER 3 — Backend: which handler receives it?**

Django:
- Run `trace_request_flow(url="<URL>", method="<METHOD>")`
- Reports: URL pattern → ViewSet → action → serializer → model → permissions

FastAPI:
- Run `get_route_handler(path="<PATH>")`
- Run `get_pydantic_model("<REQUEST_MODEL>")`

Go:
- Run `list_go_routes(method="<METHOD>", prefix="<PREFIX>")`
- Run `list_go_handlers(query="<HANDLER_NAME>")`
- Run `get_go_struct("<REQUEST_STRUCT>")`

C#:
- Run `list_aspnet_routes(method="<METHOD>", controller="<CONTROLLER>")`
- Run `get_csharp_class("<CONTROLLER>")`

---

**LAYER 4 — Business logic: what does the handler call?**

Run `find_symbol("<SERVICE_CLASS>")`.
Run `get_code(path="<SERVICE_FILE>", symbol="<SERVICE_METHOD>")`.
Run `trace_symbol_calls(name="<SERVICE_METHOD>", file="<SERVICE_FILE>", depth=3)`.

Tell me what the business logic does and what it calls downstream.

---

**LAYER 5 — Database: what is read or written?**

Django → `get_model_fields("<MODEL>")`
Go → `get_go_struct("<ENTITY_STRUCT>")`
C# → `get_csharp_class("<ENTITY_OR_DBCONTEXT>")`

Tell me:
- What fields are written?
- What fields are read?
- Any N+1 risk (query inside a loop)?

---

**LAYER 6 — Async: is any background task triggered?**

Run `list_celery_tasks()` — does this flow trigger a background task?
Run `find_symbol_usages("<TASK_NAME>.delay")` — where is .delay() called in the flow above?
Run `get_celery_task("<TASK>")` — queue, retry policy, what it does.

---

**STEP 7 — Flow diagram**

Produce this exact diagram filled in:

```
[Browser / App]
    │  <METHOD> <URL>  { <PAYLOAD_SHAPE> }
    ▼
[Next.js Route Handler / BFF]     ← skip if direct
    │  fetch("<BACKEND_URL>")
    ▼
[<FRAMEWORK> handler: <HANDLER_NAME>]
    │  validates with <SERIALIZER_OR_MODEL>
    ▼
[<SERVICE_CLASS>.<METHOD>()]
    │  queries <MODEL_OR_TABLE>
    ▼
[Database: writes <TABLE> — fields: <FIELDS>]
    │  on success →
    ▼
[Celery: <TASK>.delay(<ARGS>)]    ← omit if no async task
    │
    ▼
[Response: <STATUS> { <RESPONSE_SHAPE> }]
    │
    ▼
[Frontend: updates <STATE_OR_COMPONENT>]
```

---

**STEP 8 — Risk flags**

Check for each of these and flag if found:

🔴 Auth check missing at any layer
🔴 Input not validated before DB write
🔴 N+1 query in handler
🟡 Error from downstream not surfaced to frontend
🟡 Async task failure silent (no retry, no dead-letter queue)
🟡 Response leaks a write-only field
🔵 Caching opportunity (same data fetched multiple times in one request)
