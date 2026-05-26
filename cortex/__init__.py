"""Cortex CLI package."""

try:
    from importlib.metadata import version as _pkg_version

    __version__ = _pkg_version("cortex")
except Exception:
    __version__ = "0.0.1"
