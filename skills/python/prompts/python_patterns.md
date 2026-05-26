# Python Skill — Reasoning Patterns

## Finding where a function is called

Use `find_symbol_usages(name)` before reading any file.
This returns every callsite with file + line number.
Only read the file if you need surrounding context.

## Understanding a class hierarchy

1. `find_symbol(ClassName)` — get the class metadata including `bases`
2. For each base, call `find_symbol(BaseName)` recursively (depth 2 is usually enough)
3. Use `trace_symbol_calls` to see what methods are actually invoked at runtime

## Debugging a function that's behaving unexpectedly

1. `get_function_signature(name)` — check argument types and return type
2. `find_symbol_usages(name)` — see all callers, check if any pass wrong types
3. `get_file_metadata(path)` — check imports for the correct version being used

## Checking what a module exposes

Use `get_module_exports(path)` to get the public API surface.
If `__all__` is defined, only those names are re-exported.

## Finding all async functions

Use `find_decorated_symbols("property")` pattern — but for async:
Use `find_symbol` and check `is_async: true` in results.

## Star imports

These are detected and flagged. A star import means the actual
symbol origin may not be traceable without reading the source module.
Check `imports` in file metadata for star import markers.
