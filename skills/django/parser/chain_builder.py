"""Build resolved URL → view → serializer → model chains with HTTP methods."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

# Default DRF ModelViewSet routes
_MVS_ROUTES = [
    ("list", "GET", "", False),
    ("create", "POST", "", False),
    ("retrieve", "GET", "{pk}", True),
    ("update", "PUT", "{pk}", True),
    ("partial_update", "PATCH", "{pk}", True),
    ("destroy", "DELETE", "{pk}", True),
]

_RO_ROUTES = [
    ("list", "GET", "", False),
    ("retrieve", "GET", "{pk}", True),
]


def build_api_chains(
    url_configs: list,
    viewsets: dict,
    serializers: dict,
    models: dict,
    apiviews: list | None = None,
    function_views: list | None = None,
) -> list[dict]:
    chains: list[dict] = []

    for config in url_configs:
        for pattern in config.patterns:
            chains.append(_pattern_chain(pattern, viewsets, serializers, models))

        for router in config.routers:
            vs = viewsets.get(router.viewset)
            prefix = router.prefix.strip("/")
            routes = _routes_for_viewset(vs)
            for action, method, suffix, detail in routes:
                url = f"/{prefix}/" + (f"{suffix}/" if suffix else "")
                chains.append({
                    "url": url.replace("//", "/"),
                    "method": method,
                    "viewset": router.viewset,
                    "action": action,
                    "type": "router",
                    "basename": router.basename,
                    **_viewset_payload(vs, serializers, models),
                })

    for av in apiviews or []:
        for method in av.http_methods:
            chains.append({
                "url": f"(apiview:{av.name})",
                "method": method,
                "view": av.name,
                "type": "apiview",
                "permissions": av.permission_classes,
                "authentication": av.authentication_classes,
                "methods": av.methods_detail,
                "file": str(av.file),
            })

    for fv in function_views or []:
        chains.append({
            "url": f"(function:{fv.name})",
            "methods": fv.methods,
            "view": fv.name,
            "type": "function_view",
            "decorators": fv.decorators,
            "docstring": fv.docstring,
            "file": str(fv.file),
        })

    return chains


def _pattern_chain(pattern, viewsets, serializers, models) -> dict:
    vs_name = pattern.view_name.split(".")[-1] if pattern.view_name else ""
    vs = viewsets.get(vs_name)
    return {
        "url": pattern.pattern,
        "name": pattern.name,
        "view": pattern.view_name,
        "file": str(pattern.file) if pattern.file else None,
        "type": "urlpattern",
        **_viewset_payload(vs, serializers, models),
    }


def _routes_for_viewset(vs) -> list[tuple]:
    if not vs:
        return _MVS_ROUTES
    bases = " ".join(vs.bases)
    if "ReadOnlyModelViewSet" in bases:
        return _RO_ROUTES
    if "ModelViewSet" in bases:
        return _MVS_ROUTES
    if vs.actions:
        return [
            (a.name, m.upper(), a.url_path, a.detail)
            for a in vs.actions
            for m in a.methods
        ]
    return _MVS_ROUTES


def _viewset_payload(vs, serializers, models) -> dict:
    if not vs:
        return {}
    ser = serializers.get(vs.serializer_class) if vs.serializer_class else None
    model = models.get(ser.model) if ser and ser.model else None
    payload: dict[str, Any] = {
        "viewset": vs.name,
        "queryset": vs.queryset,
        "permissions": vs.permission_classes,
        "filter_backends": vs.filter_backends,
        "serializer": vs.serializer_class,
        "viewset_file": str(vs.file),
        "viewset_line": vs.line,
        "actions": [asdict(a) for a in vs.actions],
    }
    if ser:
        payload["serializer_fields"] = [
            {"name": f.name, "type": f.field_type, "read_only": f.read_only, "write_only": f.write_only}
            for f in ser.fields
        ]
        payload["serializer_meta"] = ser.fields_declaration
        payload["nested_serializers"] = ser.nested
    if model:
        payload["model"] = model.name
        payload["model_docstring"] = getattr(model, "docstring", None)
        payload["model_fields"] = [{"name": f.name, "type": f.field_type} for f in model.fields]
        payload["model_relationships"] = [
            {"name": r.name, "type": r.relation_type, "to": r.to_model}
            for r in model.relationships
        ]
    return payload


def summarize_django_index(
    models: dict,
    serializers: dict,
    viewsets: dict,
    chains: list[dict],
    signals: list,
) -> dict:
    return {
        "counts": {
            "models": len(models),
            "serializers": len(serializers),
            "viewsets": len(viewsets),
            "api_routes": len(chains),
            "signals": len(signals),
        },
        "models": list(models.keys())[:100],
        "viewsets": list(viewsets.keys())[:100],
        "api_routes_sample": chains[:40],
    }
