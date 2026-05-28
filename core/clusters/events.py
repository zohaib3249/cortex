"""Cluster event names. Centralized so dashboards + tests + worker share
identical string keys.

Published on the existing `core/http/event_bus.py`. Receivers: dashboard
WebSocket bridge (`core/http/http_server.py` /ws endpoint).
"""

CLUSTERS_REBUILT = "CLUSTERS_REBUILT"   # one fire after a full sweep
CLUSTER_UPDATED = "CLUSTER_UPDATED"     # per-cluster after partial update
