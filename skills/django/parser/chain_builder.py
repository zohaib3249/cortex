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
        for pattern in (_get(config, "patterns", []) or []):
            target = _get(pattern, "include_target")
            view_name = _get(pattern, "view_name") or ""
            pat_str = _get(pattern, "pattern") or ""
            if view_name == "include" and target:
                sub_chains = _resolve_include(
                    parent_prefix=pat_str,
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
            chains.append(_pattern_chain(pattern, viewsets, serializers, models))

        for router in (_get(config, "routers", []) or []):
            router_viewset = _get(router, "viewset")
            router_prefix = (_get(router, "prefix", "") or "").strip("/")
            router_basename = _get(router, "basename")
            vs = viewsets.get(router_viewset)
            routes = _routes_for_viewset(vs)
            for action, method, suffix, detail in routes:
                url = f"/{router_prefix}/" + (f"{suffix}/" if suffix else "")
                chains.append({
                    "url": url.replace("//", "/"),
                    "method": method,
                    "viewset": router_viewset,
                    "action": action,
                    "type": "router",
                    "basename": router_basename,
                    **_viewset_payload(vs, serializers, models),
                })

    for av in apiviews or []:
        av_file = _get(av, "file")
        for method in (_get(av, "http_methods", []) or []):
            chains.append({
                "url": f"(apiview:{_get(av, 'name')})",
                "method": method,
                "view": _get(av, "name"),
                "type": "apiview",
                "permissions": _get(av, "permission_classes", []),
                "authentication": _get(av, "authentication_classes", []),
                "methods": _get(av, "methods_detail", []),
                "file": str(av_file) if av_file else None,
            })

    for fv in function_views or []:
        fv_file = _get(fv, "file")
        chains.append({
            "url": f"(function:{_get(fv, 'name')})",
            "methods": _get(fv, "methods", []),
            "view": _get(fv, "name"),
            "type": "function_view",
            "decorators": _get(fv, "decorators", []),
            "docstring": _get(fv, "docstring"),
            "file": str(fv_file) if fv_file else None,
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
        cfg_file = _get(cfg, "file")
        if not cfg_file:
            continue
        try:
            path = Path(cfg_file)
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

    # `sub.patterns` / `sub.routers` may be dataclass attributes (fresh
    # parse) or dict keys (restored from SQLite skill_blob). `_get` handles
    # both shapes; the same applies to every child / router / pattern
    # element below.
    for child in (_get(sub, "patterns", []) or []):
        child_target = _get(child, "include_target")
        child_view_name = _get(child, "view_name") or ""
        child_pattern = _get(child, "pattern") or ""
        if child_view_name == "include" and child_target:
            combined = (prefix + "/" + child_pattern.lstrip("/")).strip("/")
            out.extend(_resolve_include(
                parent_prefix=combined + "/",
                target_module=child_target,
                config_by_module=config_by_module,
                viewsets=viewsets, serializers=serializers, models=models,
                visited=visited,
            ))
            continue
        combined = (prefix + "/" + child_pattern.lstrip("/")).strip("/")
        if not combined:
            combined = "/"
        chain = _pattern_chain(child, viewsets, serializers, models)
        chain["url"] = combined + ("/" if not combined.endswith("/") else "")
        out.append(chain)

    for router in (_get(sub, "routers", []) or []):
        router_viewset = _get(router, "viewset")
        router_prefix = _get(router, "prefix", "") or ""
        router_basename = _get(router, "basename")
        vs = viewsets.get(router_viewset)
        routes = _routes_for_viewset(vs)
        rprefix = (prefix + "/" + router_prefix.strip("/")).strip("/")
        for action, method, suffix, detail in routes:
            url = "/" + rprefix + "/" + (f"{suffix}/" if suffix else "")
            out.append({
                "url": url.replace("//", "/"),
                "method": method,
                "viewset": router_viewset,
                "action": action,
                "type": "router",
                "basename": router_basename,
                **_viewset_payload(vs, serializers, models),
            })
    return out


def _pattern_chain(pattern, viewsets, serializers, models) -> dict:
    view_name = _get(pattern, "view_name") or ""
    vs_name = view_name.split(".")[-1] if view_name else ""
    vs = viewsets.get(vs_name)
    pattern_file = _get(pattern, "file")
    return {
        "url": _get(pattern, "pattern"),
        "name": _get(pattern, "name"),
        "view": view_name or None,
        "file": str(pattern_file) if pattern_file else None,
        "type": "urlpattern",
        **_viewset_payload(vs, serializers, models),
    }


def _routes_for_viewset(vs) -> list[tuple]:
    if not vs:
        return _MVS_ROUTES
    bases = " ".join(_get(vs, "bases", []) or [])
    if "ReadOnlyModelViewSet" in bases:
        return _RO_ROUTES
    if "ModelViewSet" in bases:
        return _MVS_ROUTES
    actions = _get(vs, "actions", []) or []
    if actions:
        out = []
        for a in actions:
            name = _get(a, "name")
            url_path = _get(a, "url_path", "")
            detail = _get(a, "detail", False)
            for m in _get(a, "methods", []) or []:
                out.append((name, m.upper(), url_path, detail))
        return out
    return _MVS_ROUTES


def _viewset_payload(vs, serializers, models) -> dict:
    if not vs:
        return {}
    serializer_class = _get(vs, "serializer_class")
    ser = serializers.get(serializer_class) if serializer_class else None
    ser_model = _get(ser, "model") if ser else None
    model = models.get(ser_model) if ser and ser_model else None
    raw_actions = list(_get(vs, "actions", []) or [])
    actions_out = []
    for a in raw_actions:
        if isinstance(a, dict):
            actions_out.append(dict(a))
        else:
            try:
                actions_out.append(asdict(a))
            except TypeError:
                actions_out.append({
                    "name": getattr(a, "name", None),
                    "methods": getattr(a, "methods", []),
                    "url_path": getattr(a, "url_path", ""),
                    "detail": getattr(a, "detail", False),
                })
    vs_file = _get(vs, "file")
    payload: dict[str, Any] = {
        "viewset": _get(vs, "name"),
        "queryset": _get(vs, "queryset"),
        "permissions": _get(vs, "permission_classes", []),
        "filter_backends": _get(vs, "filter_backends", []),
        "serializer": serializer_class,
        "viewset_file": str(vs_file) if vs_file else None,
        "viewset_line": _get(vs, "line"),
        "actions": actions_out,
    }
    if ser:
        payload["serializer_fields"] = [_field_dict(f) for f in (_get(ser, "fields", []) or [])]
        payload["serializer_meta"] = _get(ser, "fields_declaration")
        payload["nested_serializers"] = _get(ser, "nested", [])
    if model:
        payload["model"] = _get(model, "name")
        payload["model_docstring"] = _get(model, "docstring")
        payload["model_fields"] = [_model_field_dict(f) for f in (_get(model, "fields", []) or [])]
        payload["model_relationships"] = [_relation_dict(r) for r in (_get(model, "relationships", []) or [])]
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
