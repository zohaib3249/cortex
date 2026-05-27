# Cortex golang — Go patterns

**MCP tools:**
`list_go_structs`, `get_go_struct`, `list_go_routes`,
`list_go_interfaces`, `list_go_handlers`, `get_go_project_map`

---

## Framework detection

The skill auto-detects the HTTP framework from imports:
- **gin** — `github.com/gin-gonic/gin`
- **echo** — `github.com/labstack/echo`
- **fiber** — `github.com/gofiber/fiber`
- **chi** — `github.com/go-chi/chi`
- **gorilla** — `github.com/gorilla/mux`
- **stdlib** — `net/http` with `http.HandleFunc` / `ServeMux`

`get_go_project_map` returns `framework` and `framework_version`.

---

## Structs

```
list_go_structs
list_go_structs(query="Order")
get_go_struct("OrderService")
```

Each struct entry:
- `name`, `package`, `file`, `line`
- `fields` — each with name, type, JSON tag, BSON tag, `db:` tag, `validate:` tag
- `methods` — all methods on the type with receiver, params, return types
- `implements` — interfaces this struct satisfies (detected by method set)
- `docstring`

**Tip:** Field tags are fully parsed — `json:"order_id,omitempty"` → `json_name: "order_id"`, `omitempty: true`.

---

## HTTP routes

```
list_go_routes
list_go_routes(method="POST")
list_go_routes(prefix="/api/v1")
```

Each route entry:
- `method` — GET / POST / PUT / PATCH / DELETE
- `path` — full route path with params (e.g. `/users/:id/orders`)
- `handler` — function or method name
- `middleware` — middleware functions chained before handler
- `router_var` — variable name of the router/engine/mux
- `file` / `line`

**Grouped by prefix:** Use `prefix` filter to see all routes under `/api/v1/`.

---

## HTTP handlers

```
list_go_handlers
list_go_handlers(query="Order")
```

Returns all functions/methods that receive `*gin.Context` / `echo.Context` / `http.ResponseWriter` as parameters. Each entry:
- `name`, `receiver` (struct method or standalone)
- `params` — full parameter list with types
- `file`, `line`, `docstring`

---

## Interfaces

```
list_go_interfaces
list_go_interfaces(query="Repository")
```

Each interface:
- `name`, `package`, `file`, `line`
- `methods` — all interface methods with signatures
- `implementors` — structs that implement this interface (detected statically)

---

## Project map

```
get_go_project_map
```

Returns:
- Framework and detected packages
- Total structs, interfaces, routes, handlers
- Package breakdown (which packages contain what)
- Sample routes and main struct list
- Key dependencies from imports

---

## Common patterns

### Repository pattern
1. `list_go_interfaces(query="Repository")` — find Repository interfaces.
2. `get_go_struct("UserRepository")` — see struct implementation.
3. Cross-reference methods with `list_go_handlers` to find which handlers call which repos.

### Middleware chain
- `list_go_routes` — each route shows `middleware` array.
- Common middleware: `AuthMiddleware`, `LoggingMiddleware`, `CORSMiddleware`.

### Configuration structs
- `list_go_structs(query="Config")` — find config structs.
- Check `env:` tags on fields for environment variable bindings.

### Dependency injection
- Structs with constructor functions (`NewXxx(deps...)`) form the DI graph.
- `list_go_structs` → look for structs whose fields are all interface types.

---

## Pairing with other skills

- Go `list_go_routes` + Flutter `list_flutter_api_calls` → full mobile ↔ backend mapping.
- Go `list_go_structs(query="Request")` + TypeScript `get_typescript_interface` → DTO alignment.
- Go `list_go_handlers` + Celery `list_celery_tasks` → async work triggered by HTTP handlers.
