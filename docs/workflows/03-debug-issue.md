There is a bug. Here are the details:

  BUG: <PASTE THE ERROR MESSAGE OR DESCRIBE THE SYMPTOM>
  WHERE: <URL, component name, CLI command, or screen where it happens>
  EXPECTED: <what should happen>
  ACTUAL: <what is happening>

Work through every step below in order. Use Cortex MCP tools at every step — do not read raw files directly.

---

**STEP 1 — Locate the failure point**

If there is a stack trace, take the top symbol from it.
Run `find_symbol("<SYMBOL_FROM_STACK_TRACE>")` to get the exact file and line.

If there is no stack trace:
Run `search_codebase("<KEYWORD_FROM_ERROR_OR_FEATURE>")` to find candidate files.
Run `find_symbol("<COMPONENT_OR_HANDLER_NAME>")`.

---

**STEP 2 — Read the failing code**

Run `get_file_metadata(path="<FILE>")` — get the skeleton first.
Run `get_code(path="<FILE>", symbol="<FAILING_FUNCTION>")` — read only the failing function.

Do not read the whole file.

---

**STEP 3 — Trace the request (if it is an API or page bug)**

- Django → `trace_request_flow(url="<URL>", method="<METHOD>")`
- FastAPI → `get_route_handler(path="<PATH>")`
- Next.js → `find_server_actions(query="<KEYWORD>")` or `trace_data_fetching(page="<PAGE>")`
- Flutter → `list_flutter_api_calls(widget="<WIDGET>")`

---

**STEP 4 — Blast radius**

Run `find_symbol_usages("<FAILING_SYMBOL>")`.
Tell me every place this function or class is called. This is the blast radius of the bug.

---

**STEP 5 — State the root cause**

Before writing any fix, write one sentence:
"Root cause: <WHAT IS ACTUALLY WRONG AND WHY>"

Do not write code until I confirm this is correct.

---

**STEP 6 — Fix**

- Smallest possible change that fixes the root cause
- Do not refactor unrelated code
- Do not change behavior beyond what is needed to fix this bug

---

**STEP 7 — Verify**

Run `get_code_issues(path="<FIXED_FILE>", limit=30)`.
Fix any new errors introduced by the fix.
Confirm the fix addresses the root cause from Step 5.

---

**STEP 8 — Report**

Tell me:
1. Root cause (one sentence)
2. What changed and in which file
3. Any callers or related code that may need updating (from Step 4)
