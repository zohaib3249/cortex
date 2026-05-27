# Cortex typescript — TypeScript patterns

**MCP tools:**
`list_typescript_exports`, `get_typescript_interface`,
`find_type_references`, `get_typescript_issues`

---

## What's indexed

- All TypeScript interfaces, types, enums, and type aliases
- Exported functions, classes, and constants
- Generic type parameters and constraints
- Utility type usages (Partial, Required, Pick, Omit, Record, etc.)
- Import/export graph (which files re-export which types)

---

## Tool guide

| Goal | Tool |
|------|------|
| See all exported types/interfaces | `list_typescript_exports` |
| Get a specific interface's fields | `get_typescript_interface("OrderResponse")` |
| Find all usages of a type | `find_type_references("UserId")` |
| Check type errors in a file | `get_typescript_issues(path="src/services/order.ts")` |

---

## Interface inspection

```
get_typescript_interface("OrderCreateRequest")
```

Returns:
- All fields with TypeScript types
- Optional (`?`) vs required fields
- Readonly fields
- Generic parameters (e.g. `interface ApiResponse<T>`)
- Extends chain
- JSDoc comment

**Before renaming a shared interface:**
1. `find_type_references("OldName")` — find all files using it.
2. Check for re-exports: `list_typescript_exports` filtered by name.

---

## Export listing

```
list_typescript_exports
list_typescript_exports(path="src/types/")
list_typescript_exports(kind="interface")
```

Kinds: `interface` | `type` | `enum` | `class` | `function` | `const`

Shows which file exports what — essential for understanding the type surface before adding new types.

---

## Type reference tracking

```
find_type_references("CartItem")
```

Returns all files and line numbers where `CartItem` is used as a type annotation.
Use this to:
- Assess blast radius before changing an interface
- Find dead types nobody references
- Trace where a DTO is used across layers

---

## Type checking

```
get_typescript_issues(path="src/api/ordersApi.ts")
```

Runs TypeScript diagnostics on the file and returns:
- Error code and message
- File and line
- Severity (error / warning)

**After any interface change**, run `get_typescript_issues` on every file that imported it.

---

## DTO alignment patterns

### Frontend ↔ Backend
1. `get_typescript_interface("OrderCreateRequest")` — frontend DTO.
2. Django `get_serializer_fields("OrderSerializer")` — backend serializer.
3. Compare field names, types, required/optional alignment.

### Generic API responses
```
get_typescript_interface("ApiResponse")
```
If the project uses `ApiResponse<T>`, find the generic type and confirm `data`, `error`, `status` field names match backend conventions.

---

## Enum patterns

```
get_typescript_interface("OrderStatus")
```
Enums are returned with all values. Check backend: Django model `choices` or C# enum must match.

---

## Pairing with other skills

| Scenario | Tools |
|----------|-------|
| Validate DTO shape | `get_typescript_interface` + Django `get_serializer_fields` |
| Type rename blast radius | `find_type_references` + `get_code_issues` |
| New type: check for duplicates | `list_typescript_exports` + `search_codebase` |
| Mobile ↔ web DTOs | `get_typescript_interface` + Flutter `get_widget_details` (model class) |
| C# ↔ TypeScript | `get_typescript_interface` + C# `get_csharp_class` |
