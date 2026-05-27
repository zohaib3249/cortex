# Cortex csharp — C# / ASP.NET Core patterns

**MCP tools:**
`list_csharp_classes`, `get_csharp_class`, `list_aspnet_routes`,
`list_di_registrations`, `get_csharp_project_map`

---

## Project types supported

- **ASP.NET Core Web API** — controller-based and minimal API
- **Blazor** — component classes detected
- **Console / Worker** — service classes, `IHostedService`
- **Class libraries** — interfaces, records, enums

---

## Classes

```
list_csharp_classes
list_csharp_classes(kind="controller")
list_csharp_classes(query="Order")
get_csharp_class("OrderController")
```

Kinds:
- `class` — standard class
- `interface` — interface (prefixed `I` by convention)
- `record` — C# 9+ record type
- `enum` — enum definition
- `controller` — inherits Controller/ControllerBase
- `minimal_api` — app.Map… handler class

Each class entry:
- `name`, `namespace`, `kind`, `file`, `line`
- `bases` — all base classes and implemented interfaces
- `properties` — name, type, accessors (get/set/init), attributes
- `methods` — name, return type, params, attributes (`[HttpGet]`, `[Authorize]`, etc.)
- `fields` — private/public fields
- `attributes` — class-level attributes (`[ApiController]`, `[Route]`, `[Authorize]`)
- `using_statements` — all imports/namespaces used
- `docstring` — XML doc comment summary

---

## ASP.NET Core routes

```
list_aspnet_routes
list_aspnet_routes(method="POST")
list_aspnet_routes(controller="OrderController")
```

**Controller-based:**
- Attribute routing: `[Route("api/[controller]")]` + `[HttpGet("{id}")]`
- Conventional routing: `MapControllerRoute`
- Each entry: `method`, `path`, `controller`, `action`, `return_type`, `params`, `authorize`

**Minimal API:**
- `app.MapGet("/path", handler)`
- `app.MapPost("/path", handler)`
- Includes inline lambda or method group handlers

---

## Dependency injection

```
list_di_registrations
list_di_registrations(lifetime="scoped")
list_di_registrations(query="Order")
```

Captures all `services.Add…(…)` calls from `Program.cs` / `Startup.cs` / extension methods:
- `AddSingleton<IService, Implementation>()`
- `AddScoped<T>()`
- `AddTransient<IRepo, ConcreteRepo>()`
- `AddDbContext<AppDbContext>()`
- Custom extension method registrations

Each entry: `lifetime`, `service_type`, `implementation_type`, `file`, `line`.

---

## Project map

```
get_csharp_project_map
```

Returns:
- Total classes, interfaces, records, enums
- Total routes (controller + minimal API)
- DI registrations by lifetime
- Controllers list with route prefix
- Key namespaces
- Sample routes

---

## Common patterns

### Repository / Unit of Work
1. `list_csharp_classes(kind="interface", query="Repository")` — find repo interfaces.
2. `get_csharp_class("OrderRepository")` — see implementation and methods.
3. `list_di_registrations(query="Repository")` — confirm DI wiring.

### Authorization
- Routes with `[Authorize]` attribute appear with `authorize: true` in `list_aspnet_routes`.
- `get_csharp_class("AuthController")` — find login / token endpoints.
- `list_di_registrations(query="Authentication")` — find JWT / cookie auth setup.

### Entity Framework models
- `list_csharp_classes(query="Context")` — find DbContext.
- `get_csharp_class("AppDbContext")` — see `DbSet<T>` properties (entity list).
- `list_csharp_classes(query="Entity")` or suffix-based discovery for model classes.

### Records and DTOs
- `list_csharp_classes(kind="record")` — all record types (often DTOs / value objects).
- `get_csharp_class("CreateOrderRequest")` — see all properties and their types.

---

## Pairing with other skills

- C# `list_aspnet_routes` + Flutter `list_flutter_api_calls` → mobile ↔ backend mapping.
- C# `get_csharp_class("CreateOrderRequest")` + TypeScript `get_typescript_interface("CreateOrderRequest")` → DTO alignment.
- C# `list_di_registrations` → understand service layer structure before adding new features.
