Review the following for correctness, security, and maintainability:

  SCOPE: <FILE PATH, FEATURE NAME, OR PR DESCRIPTION>
  e.g. "orders/views.py"
  e.g. "the entire checkout flow"
  e.g. "PR: add bulk cancel endpoint"

Work through every step below in order. Use Cortex MCP tools at every step — do not read raw files directly.

---

**STEP 1 — Skeleton**

Run `get_file_metadata(path="<FILE>")` for each file in scope.
Understand the class and method structure before reading source code.

---

**STEP 2 — Automated issues**

Run `get_code_issues(path="<FILE>", limit=50)` for each file in scope.
List every error and warning. Note which are pre-existing vs newly introduced.

---

**STEP 3 — Coupling check**

Run `find_dependencies(path="<FILE>")` for each file in scope.
Run `find_symbol_usages("<MAIN_CLASS>")` for the primary class or function.
Flag: Is this file too widely depended on? Does it import too many things?

---

**STEP 4 — Logic review**

Run `get_code(path="<FILE>", symbol="<METHOD>")` for each method — one at a time.

For each method check:
- Correctness: does it do what the name says?
- Edge cases: what happens with empty input, None, zero, or unexpected types?
- Error handling: are exceptions caught and handled correctly?
- Security: any SQL injection, unvalidated input, exposed secrets, missing auth checks?
- Performance: any N+1 queries, missing indexes, unnecessary loops?

---

**STEP 5 — Framework-specific checks**

Run the tool that matches the stack:
- Django → `trace_request_flow(url="<URL>")` — confirm auth, serializer, model chain
- FastAPI → `get_route_handler(path="<PATH>")` — confirm request validation, response model
- React → `get_component_props("<COMPONENT>")` — confirm prop types and callbacks
- Flutter → `get_widget_details("<WIDGET>")` — confirm state management wiring
- TypeScript → `get_typescript_issues(path="<FILE>")` — confirm type safety

---

**STEP 6 — Report**

Produce a severity-ordered list:

🔴 **Errors** — bugs, security issues, data loss risk (must fix)
🟡 **Warnings** — risky patterns, missing validation, performance issues (should fix)
🔵 **Suggestions** — style, naming, readability improvements (optional)
✅ **Looks good** — things done well

End with one of:
- **APPROVE** — no errors, warnings are minor
- **REQUEST CHANGES** — errors or warnings that must be addressed
- **NEEDS DISCUSSION** — architectural concerns that require a decision
