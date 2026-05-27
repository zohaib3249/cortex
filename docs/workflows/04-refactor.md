I want to refactor the following:

  WHAT: <DESCRIBE WHAT YOU WANT TO RENAME, MOVE, SPLIT, OR RESTRUCTURE>
  e.g. "Rename UserProfileSerializer to UserDetailSerializer"
  e.g. "Move payment logic from OrderView into a PaymentService class"
  e.g. "Split the 800-line utils.py into separate modules"

Work through every step below in order. Do not skip any step. Use Cortex MCP tools at every step — do not read raw files directly.

---

**STEP 1 — Full blast radius before touching anything**

Run `find_symbol_usages("<OLD_NAME>")`.
List every file and line that uses the current name. This is the complete blast radius.

Run `find_dependencies(path="<FILE_BEING_CHANGED>")`.
List every file that imports from the file being changed.

Do not write a single line of code until you have the complete list.

---

**STEP 2 — Understand the current implementation**

Run `get_file_metadata(path="<FILE>")`.
Run `get_code(path="<FILE>", symbol="<SYMBOL_BEING_CHANGED>")`.
Understand what the current code does before changing it.

---

**STEP 3 — Plan the edit order**

List the exact sequence of files to edit, from least-depended-on to most-depended-on.
Changing in the wrong order breaks imports mid-refactor.

Show me the plan. Wait for my approval before implementing.

---

**STEP 4 — Implement in the planned order**

- Change the definition first
- Then update every caller from Step 1 in the planned order
- Then update every importer from Step 1
- Never leave a broken intermediate state

---

**STEP 5 — Stale reference check**

Run `search_codebase("<OLD_NAME>")`.
This must return zero results. If it returns anything, fix those references before continuing.

---

**STEP 6 — Verify every touched file**

Run `get_code_issues(path="<EACH_MODIFIED_FILE>", limit=30)` on each file changed.
Fix any errors. List pre-existing issues separately.

---

**STEP 7 — Report**

Tell me:
1. What was renamed/moved/restructured
2. How many files were updated
3. Confirm zero stale references remain
4. Any follow-ups (database migrations, API clients that need updating, documentation)
