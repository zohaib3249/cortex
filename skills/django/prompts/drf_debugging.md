# Django REST Framework — Debugging Patterns

## 403 Forbidden on an endpoint

1. `trace_request_flow("/api/path/")` — get the ViewSet
2. Check `permission_classes` in the result
3. `find_symbol(PermissionClassName)` — get the permission class definition
4. Check `has_permission` and `has_object_permission` methods
5. `find_symbol_usages(PermissionClassName)` — confirm it's applied to the right views

## Serializer validation error (400)

1. `get_serializer_fields(SerializerName)` — check required fields and types
2. Check `validators` in the result for custom validators
3. `get_function_signature("validate_<field>")` — look for field-level validators
4. `get_function_signature("validate")` — look for object-level validator

## Unexpected queryset results

1. `trace_request_flow("/api/path/")` — get ViewSet
2. Check `queryset` and `filter_backends`
3. `find_symbol_usages(FilterBackendName)` — see how filter is implemented
4. `get_function_signature("get_queryset")` — check for custom queryset override

## Missing field in API response

1. `get_serializer_fields(SerializerName)` — check `fields` in Meta
2. If `fields = "__all__"`, check model with `get_model_fields(ModelName)`
3. Check if field is `write_only: true` (excluded from response)
4. Check for nested serializer that may be returning partial data

## Signal not firing

1. `find_signal_receivers("post_save")` — list all receivers
2. Check `sender` filter — if set, signal only fires for that model
3. Verify `AppConfig.ready()` calls `connect()` or uses `@receiver`
