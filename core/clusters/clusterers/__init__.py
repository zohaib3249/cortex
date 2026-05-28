"""Clusterers — one module per cluster type.

Each clusterer implements the `Clusterer` protocol from `base.py`:
  - `seeds()` yields entry points to expand from
  - `expand(seed)` returns the cluster members reachable from that seed
The orchestrator wires the storage layer and runs them.
"""
