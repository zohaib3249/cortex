"""Check whether Cortex HTTP API is already listening."""

from __future__ import annotations


def is_cortex_http_running(port: int, *, host: str = "127.0.0.1") -> bool:
    try:
        import httpx

        r = httpx.get(f"http://{host}:{port}/api/status", timeout=0.8)
        return r.status_code == 200 and "project_name" in r.json()
    except Exception:
        return False
