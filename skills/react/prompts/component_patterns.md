# Cortex react — React component patterns

**MCP tools:**
`list_react_components`, `get_component_props`, `trace_component_tree`,
`find_api_calls`

---

## What's indexed

- All React components (function components, class components, arrow function components)
- Props interfaces and types (inline and imported)
- Custom hooks (`useXxx` functions)
- API calls: `fetch`, `axios`, `useSWR`, `useQuery`, RTK Query endpoints
- Context providers and consumers
- Render children and parent components (component tree)

---

## Tool guide

| Goal | Tool |
|------|------|
| List all components | `list_react_components(limit=100)` |
| See a component's props | `get_component_props("OrderCard")` |
| See component render hierarchy | `trace_component_tree("OrderPage")` |
| Find all API calls in the project | `find_api_calls` |
| Find API calls for one component | `find_api_calls(name="OrderList")` |

---

## Component listing

```
list_react_components(limit=50)
list_react_components(limit=50, with_api_calls=true)
```

Each entry:
- `name`, `file`, `line`
- `props` — prop names and types
- `hooks` — custom hooks used (`useQuery`, `useSelector`, `useDispatch`, etc.)
- `api_calls` — HTTP calls made (if `with_api_calls=true`)
- `children_components` — components rendered inside this one

---

## Props inspection

```
get_component_props("CheckoutForm")
```

Returns:
- All props with TypeScript types
- Required vs optional props
- Default values
- Callback prop signatures (`onSubmit: (data: FormData) => void`)

**Tip:** Run this before changing a component's interface to see who passes what.

---

## Component tree tracing

```
trace_component_tree("App")
trace_component_tree("OrdersPage")
```

Returns the render tree: which components are rendered inside the target, their children, and so on. Use this to:
- Understand layout hierarchy before changing structure
- Find where a specific component is used
- Identify deeply nested state

---

## API call audit

```
find_api_calls
find_api_calls(name="useOrdersQuery")
```

Each entry:
- `url` — endpoint called (literal or template)
- `method` — GET / POST / PUT / DELETE
- `component` — component or hook making the call
- `file`, `line`

**Full API audit workflow:**
1. `find_api_calls` — all frontend HTTP calls
2. Match to backend: Django `trace_request_flow(url=...)` or FastAPI `get_route_handler(path=...)`
3. Compare request/response shapes: `get_component_props` (frontend) vs `get_serializer_fields` (backend)

---

## RTK Query / React Query patterns

- `useQuery` hooks appear in the `hooks` list of each component.
- RTK Query endpoint definitions are detected and appear as API calls.
- Look for components using `useSWR` — URL argument captured.

---

## Pairing with other skills

| Scenario | Tools |
|----------|-------|
| Frontend ↔ backend data flow | `find_api_calls` + Django `trace_request_flow` |
| Prop type alignment | `get_component_props` + TypeScript `get_typescript_interface` |
| Form data alignment | `get_component_props` + Django `get_serializer_fields` |
| Mobile ↔ web shared model | Flutter `get_widget_details` + React `get_component_props` |
