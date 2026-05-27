I want to add the following feature:

  FEATURE: <DESCRIBE WHAT YOU WANT>

Work through every step below in order. Do not skip any step. Use Cortex MCP tools at every step — do not read raw files directly.

---

**PHASE A — Understand before touching anything**

A1. Run `get_repo_overview(budget=4000)`. Identify which part of the stack owns this kind of feature.

A2. Run `search_codebase("<FEATURE_KEYWORD>")`. Run `find_symbol("<LIKELY_CLASS_NAME>")`.
→ If something similar exists already: say so and extend it. Do not add a parallel implementation.
→ State in one line: "Already exists as X" or "Does not exist yet."

A3. Run `get_file_metadata(path="<CANDIDATE_FILE>")` on the file most likely to own this feature.
Identify the right class or function to extend.

A4. Run `get_code(path="<HUB_FILE>", symbol="<RELATED_SYMBOL>")`.
Note the exact patterns, naming conventions, and imports used nearby.

---

**PHASE B — Deduplicate gate (answer all before writing)**

B1. Run `find_symbol("<EXACT_NEW_NAME>")`. Must return empty — if not, extend the existing symbol.

B2. Check for duplicate routes/URLs/pages:
- Django → `list_django_urls()`
- FastAPI → `list_api_routes()`
- Next.js → `get_route_tree()`
- React → `list_react_components()`

B3. Run `find_dependencies(path="<FILE_I_WILL_EDIT>")`. Understand what already imports this file before adding to it.

State the result: "Dedupe: no match, adding <NAME>" or "Dedupe: extending existing <NAME>."

---

**PHASE C — Plan (show me before writing)**

List:
- Every file that changes and exactly what changes in it
- Any new files being created
- Any risks (migration needed, API contract change, callers affected)

Wait for my approval before implementing.

---

**PHASE D — Implement**

- Follow the patterns and naming conventions you found in Phase A
- One logical change at a time
- No TODOs — implement fully or tell me what blocks you
- Match existing import style exactly

---

**PHASE E — Verify**

Run `get_code_issues(path="<EACH_MODIFIED_FILE>", limit=30)` on every file you touched.
Fix any errors you introduced.
List pre-existing issues separately — do not fix those unless I ask.

---

**PHASE F — Report**

Tell me:
1. What changed — files and behavior
2. Any issues found and whether they were fixed or pre-existing
3. Anything that needs a follow-up (migration, env var, config change)
