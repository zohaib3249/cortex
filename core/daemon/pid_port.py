"""Resolve a daemon's listening port from its PID, plus toml port-writeback.

Two helpers used by `cortex status`:

  port_for_pid(pid) — runs `lsof` to find the TCP listening port for the
  given PID. Returns None if lsof is unavailable or the process has no
  listening sockets.

  update_toml_port(config_path, new_port) — rewrites `port = <n>` inside
  the [daemon] section of cortex.toml in place, preserving comments and
  surrounding lines. Returns True when the file was modified.

This keeps the status path zero-dep (lsof ships on macOS + most Linux);
psutil would be cleaner but we don't already depend on it.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


def port_for_pid(pid: int) -> int | None:
    """Return the first TCP listening port owned exactly by `pid`, or None.

    Uses `lsof -iTCP -sTCP:LISTEN -P -n -p <pid>`. Output format:
        COMMAND   PID USER FD TYPE DEVICE SIZE/OFF NODE NAME
        python   1234 me   5u IPv4 ...    0t0      TCP 127.0.0.1:7070 (LISTEN)

    macOS `lsof -p N` does NOT always filter to N — on some versions it
    falls through to the full system listener table when N owns no
    listening sockets. So we ALSO check the PID column on each matched
    line and only accept rows where col-2 equals our pid.
    """
    if pid is None or pid <= 0:
        return None
    lsof = shutil.which("lsof")
    if lsof is None:
        logger.debug("lsof not on PATH; cannot resolve port for pid %s", pid)
        return None
    try:
        result = subprocess.run(
            [lsof, "-iTCP", "-sTCP:LISTEN", "-P", "-n", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        logger.debug("lsof failed for pid %s: %s", pid, e)
        return None
    if result.returncode != 0:
        return None
    pid_str = str(pid)
    for line in result.stdout.splitlines():
        cols = line.split()
        if len(cols) < 2 or cols[1] != pid_str:
            continue
        # Match `127.0.0.1:7070` or `*:7070` near the end of the line.
        m = re.search(r"[:\[]([0-9]+)\s+\(LISTEN\)", line)
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                continue
    return None


def update_toml_port(config_path: Path, new_port: int) -> bool:
    """Rewrite `port = <n>` inside the [daemon] section of `config_path`.

    Returns True if a change was written, False otherwise. Preserves
    comments, blank lines, and any other keys in the section. We do NOT
    use a TOML library (tomllib has no writer in stdlib, and tomli_w is
    another dep) — a line-by-line rewrite is bounded and safe because
    the file is small and we only touch one `port = N` line.
    """
    try:
        original = config_path.read_text(encoding="utf-8")
    except OSError as e:
        logger.warning("cannot read %s: %s", config_path, e)
        return False

    lines = original.splitlines(keepends=True)
    in_daemon_section = False
    found = False
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_daemon_section = stripped == "[daemon]"
        if in_daemon_section and not found:
            # Match "port = <n>" with optional comment trailing
            m = re.match(r"^(\s*port\s*=\s*)(\d+)(\s*(?:#.*)?)$", line.rstrip("\n"))
            if m:
                current = int(m.group(2))
                if current != new_port:
                    suffix = "\n" if line.endswith("\n") else ""
                    out.append(f"{m.group(1)}{new_port}{m.group(3)}{suffix}")
                    found = True
                    continue
                # Already correct — nothing to do.
                return False
        out.append(line)

    if not found:
        logger.debug("no `port = N` line found in [daemon] section of %s", config_path)
        return False

    config_path.write_text("".join(out), encoding="utf-8")
    return True
