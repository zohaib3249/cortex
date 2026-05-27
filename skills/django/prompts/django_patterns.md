# Cortex django — Django patterns

**MCP tools:**
`list_django_urls`, `trace_request_flow`, `get_model_fields`,
`get_serializer_fields`, `get_viewset_actions`, `list_api_chains`,
`get_django_project_map`

---

## Complete end-to-end API tracing

Django Cortex skill indexes **full API chains**: URL → View/ViewSet → Serializer → Model.
Use this to answer "what happens when a client calls POST /api/orders/":

```
trace_request_flow(url="/api/orders/", method="POST")
```

Returns:
- URL pattern matched, regex or path converter
- ViewSet/View class + action method called
- Serializer used for input validation
- Model being created/updated/queried
- Permission classes and authentication

---

## Tool-by-tool guide

| Goal | Tool |
|------|------|
| All URLs in the project | `list_django_urls` |
| Full stack trace for one endpoint | `trace_request_flow(url="...", method="...")` |
| Fields on a Django model | `get_model_fields("Order")` |
| Fields on a serializer | `get_serializer_fields("OrderSerializer")` |
| Actions on a ViewSet | `get_viewset_actions("OrderViewSet")` |
| All indexed API chains | `list_api_chains(limit=50)` |
| Project overview | `get_django_project_map` |

---

## URL patterns — what's captured

- `path()` and `re_path()` entries with resolved URL pattern
- `include()` namespaces — prefix propagated to child routes
- `router.register()` — DRF DefaultRouter and SimpleRouter
- Custom router URLs
- Each URL entry shows: `pattern`, `view`, `name`, `namespace`, `methods`

**Tip:** `list_django_urls(method="POST")` filters to write endpoints only.

---

## Models

- All Django models, including abstract and proxy
- Every field: `name`, `type` (CharField, ForeignKey, etc.), `null`, `blank`, `default`, `choices`
- Related models via ForeignKey / ManyToMany / OneToOne
- `Meta.ordering`, `Meta.unique_together`, `Meta.indexes`
- `__str__`, `save`, `clean`, and custom manager methods

**Tip:** `get_model_fields("User")` — use exact model name or fuzzy match.

---

## Serializers

- DRF `ModelSerializer`, `Serializer`, `HyperlinkedModelSerializer`
- All fields with `read_only`, `write_only`, `required`, `source`, `validators`
- `validate_<field>` and `validate()` methods
- `create()` and `update()` overrides
- Nested serializers identified by name

---

## ViewSets and Views

- `ModelViewSet`, `ReadOnlyModelViewSet`, `ViewSet`, `APIView`, `GenericAPIView`
- Actions: `list`, `create`, `retrieve`, `update`, `partial_update`, `destroy` + custom `@action`
- `permission_classes`, `authentication_classes`, `queryset`, `serializer_class`
- Throttling and filter backends
- `get_queryset()`, `get_serializer_class()` override detection

---

## API chains — full end-to-end view

```
list_api_chains(limit=20)
```

Each chain entry:
```json
{
  "url": "/api/orders/",
  "method": "POST",
  "view": "OrderViewSet",
  "action": "create",
  "serializer": "OrderSerializer",
  "model": "Order",
  "permissions": ["IsAuthenticated"],
  "file": "orders/views.py",
  "line": 42
}
```

---

## Pairing with frontend tools

- Django `trace_request_flow` + Flutter `list_flutter_api_calls` → match backend route to mobile call.
- Django `get_model_fields` + React `find_api_calls` → confirm field names match frontend form fields.
- Django `list_django_urls` + Next.js `list_next_api_routes` → compare BFF and direct API calls.
