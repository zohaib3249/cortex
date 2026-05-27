# Cortex fastapi — FastAPI / Flask / Starlette patterns

**MCP tools:**
`list_api_routes`, `get_route_handler`, `list_pydantic_models`,
`get_pydantic_model`, `list_api_routers`, `get_fastapi_project_map`

---

## Framework detection

The skill auto-detects: **FastAPI**, **Flask**, and **Starlette**.
`get_fastapi_project_map` returns `framework` key with the detected framework.

---

## Complete API surface

```
list_api_routes
```

Every route entry includes:
- `method` — GET / POST / PUT / PATCH / DELETE
- `path` — full URL path with path params (e.g. `/users/{user_id}/orders`)
- `handler` — function name
- `router` — APIRouter / Blueprint variable name
- `response_model` — Pydantic model returned
- `status_code` — default or explicit
- `tags` — OpenAPI tags
- `summary` — docstring or explicit summary param
- `file` / `line` — exact location

**Filter options:**
```
list_api_routes(method="POST")
list_api_routes(tag="orders")
list_api_routes(method="GET", limit=50)
```

---

## Path parameter inspection

```
get_route_handler(handler="create_order")
get_route_handler(path="/orders/{order_id}")
```

Returns full handler detail including:
- All parameters: `path`, `query`, `body`, `header`, `cookie`, `dependency`
- Each param: name, type annotation, required/optional, default value
- `Depends(...)` dependencies resolved by name
- Response model and status code

---

## Pydantic models

```
list_pydantic_models
list_pydantic_models(query="Order")
get_pydantic_model("OrderCreateRequest")
```

Each model entry:
- All fields: name, type, default, `Optional` flag, `Field(...)` metadata
- Validators: `@validator` and `@field_validator` names
- `Config` class settings (orm_mode, etc.)
- Base classes (BaseModel / BaseSettings / SQLModel)
- `docstring`

**BaseSettings models** — these contain configuration/env var bindings. Look for classes with `BaseSettings` base.

---

## Router structure

```
list_api_routers
```

Each APIRouter / Blueprint entry:
- `var_name` — Python variable (e.g. `router`, `orders_router`)
- `prefix` — e.g. `/api/v1/orders`
- `tags` — OpenAPI tags
- `dependencies` — global router-level Depends
- `file` / `line`

**Pattern:** In large FastAPI apps, each domain has its own router with prefix. `list_api_routers` shows the full routing structure without reading every file.

---

## Middleware

Middleware registered via `app.add_middleware(...)` is captured:
- Middleware class name
- Constructor arguments (CORS origins, timeout values, etc.)
- Order of registration

---

## Env vars and settings

FastAPI projects typically use Pydantic `BaseSettings` for configuration.

1. `list_pydantic_models` — find classes with `BaseSettings` in bases.
2. `get_pydantic_model("Settings")` — see all env var field names and types.
3. Search constants for hardcoded URLs: `search_codebase("BASE_URL")`.

---

## End-to-end API audit workflow

1. `get_fastapi_project_map` — total routes, models, routers, framework.
2. `list_api_routers` — understand domain/prefix grouping.
3. `list_api_routes(method="POST")` — all write endpoints.
4. `get_route_handler(path="/orders")` — inspect parameters and response.
5. `get_pydantic_model("OrderCreateRequest")` — validate request schema.
6. `list_pydantic_models(query="Settings")` — check env/config model.

---

## Flask-specific patterns

- `@app.route("/path", methods=["GET","POST"])` → single entry with method list
- `Blueprint` → appears in `list_api_routers` with `type: blueprint`
- `before_request`, `after_request` → middleware list
- `g`, `current_app` usage not tracked (dynamic context)

---

## Pairing with other skills

- FastAPI + Django: compare which layer owns each resource.
- FastAPI `list_api_routes` + Flutter `list_flutter_api_calls` → match mobile calls to backend routes.
- FastAPI `get_pydantic_model` + TypeScript `get_typescript_interface` → validate DTO alignment.
- FastAPI `list_api_routes` + Celery `list_celery_tasks` → identify which endpoints trigger background tasks.
