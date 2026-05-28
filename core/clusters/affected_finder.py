"""Find which clusters are affected by a file change.

Phase 0 implementation: query the membership index (`cluster_members.file`).
Phase 1+ adds smarter logic (e.g. if a new entry-point is detected, also
recompute clusters whose BFS would now reach that file).
"""

from __future__ import annotations

from pathlib import Path


def affected_cluster_ids(cluster_repo, file_path: str | Path) -> list[int]:
    """Return cluster ids whose membership includes the given file.

    Returns an empty list if the file is in no cluster — caller can fall
    back to "discover new clusters from this file" logic in Phase 1+.
    """
    return cluster_repo.clusters_touching_file(str(file_path))
