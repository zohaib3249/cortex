"""Streaming git-log reader for the change clusterer.

Reads `git log --name-only --pretty=format:%H -n <cap>` (or since-date) via
`subprocess.Popen(text=True, bufsize=1)` so memory stays bounded on large
repos. Yields lists of files-changed-in-one-commit. Caller pairs them up.

Strictly opt-in: NEVER called from the watcher event loop. Invoked only by
`cortex clusters analyze-git` or once on daemon start when
`[clusters] change = true`.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Iterator
from pathlib import Path

logger = logging.getLogger(__name__)

_COMMIT_CAP = 5000


def iter_commit_files(
    repo_path: str | Path,
    *,
    since_days: int | None = None,
    commit_cap: int = _COMMIT_CAP,
) -> Iterator[list[str]]:
    """Yield one list of file paths per commit, capped at `commit_cap`.

    Each commit boundary in the git output starts with a 40-char hash on its
    own line; we accumulate file lines until we hit the next hash or EOF.
    """
    args = [
        "git", "-C", str(repo_path), "log",
        "--name-only", "--pretty=format:%H",
        f"-n", str(commit_cap),
    ]
    if since_days is not None:
        args.extend(["--since", f"{since_days} days ago"])

    try:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
    except FileNotFoundError:
        logger.warning("git not on PATH — change clusterer cannot run")
        return
    except Exception as e:
        logger.warning("git log failed to start: %s", e)
        return

    if proc.stdout is None:
        proc.wait(timeout=5)
        return

    current_files: list[str] = []
    saw_first_hash = False
    try:
        for line in proc.stdout:
            line = line.rstrip("\n")
            if not line:
                continue
            if _looks_like_commit_hash(line):
                if saw_first_hash and current_files:
                    yield current_files
                current_files = []
                saw_first_hash = True
                continue
            if saw_first_hash:
                current_files.append(line)
        if current_files:
            yield current_files
    finally:
        try:
            proc.stdout.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


def _looks_like_commit_hash(line: str) -> bool:
    return len(line) == 40 and all(c in "0123456789abcdef" for c in line)
