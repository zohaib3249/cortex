# Cortex nextjs — Next.js App Router patterns

**MCP tools:**
`get_route_tree`, `find_server_actions`, `list_next_api_routes`, `trace_data_fetching`

---

## App Router structure

The App Router uses file-system routing under `app/`. Always use `get_route_tree` before
adding new pages — it shows the full route hierarchy and prevents duplicate page creation.

---

## Tool guide

| Goal | Tool |
|------|------|
| See all pages and layouts | `get_route_tree` |
| Find Server Actions | `find_server_actions` |
| List API routes (Route Handlers) | `list_next_api_routes` |
| Trace data fetching for a page | `trace_data_fetching(page="/orders")` |

---

## Route tree

```
get_route_tree
```

Returns the full `app/` directory tree with:
- Page segments: `page.tsx`, `layout.tsx`, `loading.tsx`, `error.tsx`
- Route groups: `(auth)`, `(marketing)`, `[locale]`
- Dynamic segments: `[id]`, `[...slug]`
- Parallel routes: `@modal`, `@sidebar`
- Intercepting routes: `(.)photo`

**Rule:** always run this before adding a page under `app/` so you pick the right segment.

---

## Server Actions

```
find_server_actions
find_server_actions(query="order")
```

Returns all `"use server"` functions and `use server` files with:
- Function name, file, line
- Input parameters
- Bound form vs. direct action

**Use case:** When debugging a form submission that isn't saving, find the action with
`find_server_actions(query="submit")` and trace backwards.

---

## API Route Handlers

```
list_next_api_routes
```

Returns all `route.ts` / `route.js` files with:
- HTTP methods exported (GET, POST, PUT, DELETE)
- Path (e.g. `/api/orders/[id]`)
- Whether it uses `NextRequest` or standard `Request`

---

## Data fetching trace

```
trace_data_fetching(page="/checkout")
```

Shows:
- `fetch()` calls with URLs and cache settings (`cache: "no-store"`, `next: { revalidate: 60 }`)
- `use client` vs `use server` boundary
- `cookies()` / `headers()` access (marks dynamic rendering)

**Pair with:** Django `trace_request_flow` or FastAPI `get_route_handler` for full-stack data flow.

---

## Common patterns

### Before adding a page
1. `get_route_tree` — confirm the segment doesn't exist.
2. Check parent `layout.tsx` — does it wrap the auth check you need?
3. Add `page.tsx` in the right segment.

### Debugging a mutation (form / server action)
1. `find_server_actions(query="<keyword>")` — find the action.
2. `trace_data_fetching` on the page that holds the form.
3. Django `trace_request_flow` on the URL the action calls.

### Route Handler vs Server Action
- **Route Handler** (`route.ts`): called by external clients (mobile, partner APIs).
- **Server Action**: called from React components in the same app; not directly accessible externally.
- `list_next_api_routes` shows Route Handlers; `find_server_actions` shows Server Actions.

---

## Pairing with other skills

| Scenario | Tools |
|----------|-------|
| Full-stack data trace | `trace_data_fetching` + Django `trace_request_flow` |
| React component in a page | `get_route_tree` + React `trace_component_tree` |
| TypeScript types for page props | `get_typescript_interface("PageProps")` |
| API route to backend | `list_next_api_routes` + FastAPI `list_api_routes` |
