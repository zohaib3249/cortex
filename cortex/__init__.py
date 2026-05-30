"""Cortex CLI package."""


def _read_version() -> str:
    # The PyPI distribution is `agentcortex`, NOT `cortex` (there's an
    # unrelated `cortex` package on PyPI that wins the lookup if we ask
    # for the wrong name and an editable shadow doesn't shield us).
    # Try the right dist name first; fall back to reading pyproject.toml
    # for dev / editable installs where importlib.metadata may miss.
    try:
        from importlib.metadata import version as _v
        return _v("agentcortex")
    except Exception:
        pass
    try:
        import tomllib
        from pathlib import Path
        pp = Path(__file__).resolve().parent.parent / "pyproject.toml"
        if pp.is_file():
            data = tomllib.loads(pp.read_text(encoding="utf-8"))
            v = data.get("project", {}).get("version")
            if v:
                return str(v)
    except Exception:
        pass
    return "0.0.0"


__version__ = _read_version()
