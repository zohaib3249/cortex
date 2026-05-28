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

    # Build a `module name → UrlConfig` index so include() resolution can
    # find the included file's UrlConfig. Module names are derived from the
    # file path (apps/users/urls.py → "apps.users.urls", "users.urls",
    # "urls" — we record every progressive suffix to match how Django
    # imports them).
    config_by_module = _index_configs_by_module(url_configs)

    for config in url_configs:
        for pattern in config.patterns:
            target = getattr(pattern, "include_target", None)
            if pattern.view_name == "include" and target:
                # Resolve the include: stitch each child pattern's URL onto
                # this parent's URL prefix and emit one chain per child.
                sub_chains = _resolve_include(
                    parent_prefix=pattern.pattern,
                    target_module=target,
                    config_by_module=config_by_module,
                    viewsets=viewsets,
                    serializers=serializers,
                    models=models,
                    visited=set(),
                )
                if sub_chains:
                    chains.extend(sub_chains)
                    continue
                # Fall through to a placeholder if we couldn't resolve.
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


def _index_configs_by_module(url_configs: list) -> dict:
    """Map every dotted module name (and suffix) → UrlConfig.

    e.g. file `/.../apps/users/urls.py` → keys
        "apps.users.urls", "users.urls", "urls" all point at the same config.
    Allows `include("apps.users.urls")` AND `include("users.urls")` to both
    resolve, which matches how Django itself imports them based on the
    project's `INSTALLED_APPS` / `sys.path`.
    """
    from pathlib import Path
    out: dict[str, object] = {}
    for cfg in url_configs:
        try:
            path = Path(cfg.file)
        except Exception:
            continue
        # Strip the .py extension and split on /
        parts = list(path.with_suffix("").parts)
        # Trim path components that look like absolute-path noise (drive root)
        # We keep the last 6 components — plenty for the longest realistic
        # include module path, and avoids absurd indexes for long abs paths.
        parts = parts[-6:]
        for start in range(len(parts)):
            module = ".".join(parts[start:])
            if module and module not in out:
                out[module] = cfg
    return out


def _resolve_include(
    *, parent_prefix: str, target_module: str, config_by_module: dict,
    viewsets: dict, serializers: dict, models: dict, visited: set,
) -> list[dict]:
    """Follow an include() to its UrlConfig and produce chains for every
    child pattern with the parent prefix prepended. Handles transitive
    includes (a.urls → b.urls → c.urls) up to a small depth, with cycle
    guarding."""
    if target_module in visited or len(visited) > 5:
        return []
    sub = config_by_module.get(target_module)
    if sub is None:
        return []
    visited = visited | {target_module}

    out: list[dict] = []
    prefix = (parent_prefix or "").rstrip("/")

    for child in getattr(sub, "patterns", []):
        child_target = getattr(child, "include_target", None)
        if child.view_name == "include" and child_target:
            # Transitive include — recurse with the combined prefix.
            combined = (prefix + "/" + (child.pattern or "").lstrip("/")).strip("/")
            out.extend(_resolve_include(
                parent_prefix=combined + "/",
                target_module=child_target,
                config_by_module=config_by_module,
                viewsets=viewsets, serializers=serializers, models=models,
                visited=visited,
            ))
            continue
        # Compose the URL: `<parent>/<child>`.
        combined = (prefix + "/" + (child.pattern or "").lstrip("/")).strip("/")
        if not combined:
            combined = "/"
        chain = _pattern_chain(child, viewsets, serializers, models)
        chain["url"] = combined + ("/" if not combined.endswith("/") else "")
        out.append(chain)

    # Also fold in router-based registrations under this prefix.
    for router in getattr(sub, "routers", []):
        vs = viewsets.get(router.viewset)
        routes = _routes_for_viewset(vs)
        rprefix = (prefix + "/" + router.prefix.strip("/")).strip("/")
        for action, method, suffix, detail in routes:
            url = "/" + rprefix + "/" + (f"{suffix}/" if suffix else "")
            out.append({
                "url": url.replace("//", "/"),
                "method": method,
                "viewset": router.viewset,
                "action": action,
                "type": "router",
                "basename": router.basename,
                **_viewset_payload(vs, serializers, models),
            })
    return out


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
    # Actions may be dataclasses (fresh parse) or plain dicts (restored
    # from persisted JSON via _DictProxy). Normalize both shapes.
    raw_actions = list(vs.actions or [])
    actions_out = []
    for a in raw_actions:
        if isinstance(a, dict):
            actions_out.append(dict(a))
        else:
            try:
                actions_out.append(asdict(a))
            except TypeError:
                # Last-resort: pull common attrs off the proxy/object
                actions_out.append({
                    "name": getattr(a, "name", None),
                    "methods": getattr(a, "methods", []),
                    "url_path": getattr(a, "url_path", ""),
                    "detail": getattr(a, "detail", False),
                })
    payload: dict[str, Any] = {
        "viewset": vs.name,
        "queryset": vs.queryset,
        "permissions": vs.permission_classes,
        "filter_backends": vs.filter_backends,
        "serializer": vs.serializer_class,
        "viewset_file": str(vs.file),
        "viewset_line": vs.line,
        "actions": actions_out,
    }
    if ser:
        payload["serializer_fields"] = [_field_dict(f) for f in ser.fields]
        payload["serializer_meta"] = ser.fields_declaration
        payload["nested_serializers"] = ser.nested
    if model:
        payload["model"] = model.name
        payload["model_docstring"] = getattr(model, "docstring", None)
        payload["model_fields"] = [_model_field_dict(f) for f in model.fields]
        payload["model_relationships"] = [_relation_dict(r) for r in model.relationships]
    return payload


def _get(obj, name, default=None):
    """Tolerant attribute/key access — restored skill state comes back
    as plain dicts (from SQLite/JSON), live parse state comes back as
    dataclasses. Same chain_builder runs over both."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _field_dict(f) -> dict:
    return {
        "name": _get(f, "name"),
        "type": _get(f, "field_type", _get(f, "type")),
        "read_only": _get(f, "read_only", False),
        "write_only": _get(f, "write_only", False),
    }


def _model_field_dict(f) -> dict:
    return {
        "name": _get(f, "name"),
        "type": _get(f, "field_type", _get(f, "type")),
    }


def _relation_dict(r) -> dict:
    return {
        "name": _get(r, "name"),
        "type": _get(r, "relation_type", _get(r, "type")),
        "to": _get(r, "to_model", _get(r, "to")),
    }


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
