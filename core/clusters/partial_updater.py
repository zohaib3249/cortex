"""Incremental cluster updates.

Thin wrapper around `ClusterOrchestrator.rebuild_for_file()`. Exists so the
worker and any future caller have a clear, importable function for the
partial-update path (matches the file name from the plan).
"""

from __future__ import annotations


def rebuild_for_file(orchestrator, file_path: str) -> int:
    """Re-evaluate every cluster touching `file_path`. Returns count updated."""
    return orchestrator.rebuild_for_file(file_path)
