import re

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("undefined", re.compile(r"Undefined (?:variable|name) ['\"](\w+)['\"]", re.I)),
    ("undefined", re.compile(r"['\"](\w+)['\"] is not defined", re.I)),
    ("undefined", re.compile(r"Cannot find name ['\"](\w+)['\"]", re.I)),
    ("undefined", re.compile(r"name ['\"](\w+)['\"] is not defined", re.I)),
    ("undefined", re.compile(r"undefined name ['\"](\w+)['\"]", re.I)),
    ("import", re.compile(r"Unable to import ['\"](\w+)['\"]", re.I)),
    ("import", re.compile(r"Import ['\"]([^'\"]+)['\"] could not be resolved", re.I)),
    ("import", re.compile(r"No name ['\"](\w+)['\"] in module", re.I)),
    ("type", re.compile(r"Argument of type .+ cannot be assigned to", re.I)),
    ("type", re.compile(r"Incompatible types?", re.I)),
    ("type", re.compile(r"is not assignable to", re.I)),
]


def infer_category_and_symbol(message: str, code: str | None = None) -> tuple[str | None, str | None]:
    """Guess issue category and related symbol/module from linter message."""
    if code:
        c = code.upper()
        if c.startswith("E0602") or c in ("F821", "F823", "UNDEFINED-VARIABLE"):
            cat = "undefined"
        elif c.startswith(("E0401", "E0611", "F401", "F811")) or "import" in c.lower():
            cat = "import"
        elif c.startswith(("E11", "reportGeneralTypeIssues")) or "type" in c.lower():
            cat = "type"
        else:
            cat = None
    else:
        cat = None

    symbol = None
    for pattern_cat, rx in _PATTERNS:
        m = rx.search(message)
        if m:
            if cat is None:
                cat = pattern_cat
            symbol = m.group(1).split(".")[-1]
            break

    if cat is None:
        low = message.lower()
        if "undefined" in low or "not defined" in low:
            cat = "undefined"
        elif "import" in low:
            cat = "import"
        elif "type" in low and ("assign" in low or "incompatible" in low):
            cat = "type"
        elif "syntax" in low:
            cat = "syntax"

    return cat, symbol
