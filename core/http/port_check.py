"""HTTP port availability and Cortex listen-port resolution."""

from __future__ import annotations

import logging
import socket
from typing import Literal

logger = logging.getLogger(__name__)

PortResolveStatus = Literal["ok", "fallback", "cortex_running"]


def is_port_free(port: int, *, host: str = "127.0.0.1") -> bool:
    """True if we can bind to host:port (nothing else listening)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def is_cortex_http_running(port: int, *, host: str = "127.0.0.1") -> bool:
    """True if Cortex HTTP API is already listening on this port."""
    try:
        import httpx

        r = httpx.get(f"http://{host}:{port}/api/status", timeout=0.8)
        return r.status_code == 200 and "project_name" in r.json()
    except Exception:
        return False


def find_bindable_port(
    preferred: int,
    *,
    host: str = "127.0.0.1",
    max_tries: int = 50,
) -> tuple[int, Literal["ok", "fallback"]]:
    """First free port >= preferred (for cortex start / HttpServer.bind)."""
    if is_port_free(preferred, host=host):
        return preferred, "ok"

    for offset in range(1, max_tries):
        port = preferred + offset
        if port > 65535:
            break
        if is_port_free(port, host=host):
            logger.warning(
                "Port %s on %s is in use; using %s instead",
                preferred,
                host,
                port,
            )
            return port, "fallback"

    raise RuntimeError(
        f"No free TCP port in range {preferred}–{min(preferred + max_tries - 1, 65535)} on {host}"
    )


def resolve_listen_port(
    preferred: int,
    *,
    host: str = "127.0.0.1",
    max_tries: int = 50,
) -> tuple[int, PortResolveStatus]:
    """
    Port selection for ``cortex serve`` HTTP.

    - cortex_running: reuse existing Cortex on preferred (do not start another server).
    - ok / fallback: start a new server on the returned port.
    """
    if is_cortex_http_running(preferred, host=host):
        return preferred, "cortex_running"

    port, status = find_bindable_port(preferred, host=host, max_tries=max_tries)
    return port, status
