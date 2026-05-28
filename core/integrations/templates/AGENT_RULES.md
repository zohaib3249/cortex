# Cortex — agent operating manual (required)

You have **Cortex MCP tools** for this repository. Use them to **decide**, **plan**, **act**, and **verify** — not to replace judgment with blind search.

Do **not** mention Cortex, MCP, or index internals in user-facing UI, API messages, or product copy.

All Cortex tool responses are **token-compact**: no pretty-printed JSON, collapsed docstrings, trimmed empty fields, normalized code whitespace. **Do not** re-fetch the same file at full size if metadata already gives `line_start` / `line_end`.

---

## Tool priority order — ALWAYS follow this

For every action, pick the **highest tool** in this list that can answer the question. Only go lower if the tier above returns nothing or genuinely cannot help.

| Priority | Action | First choice | Fallback only if first returns nothing |
|----------|--------|-------------|----------------------------------------|
| **1st** | Understand a file | `get_file_metadata` → `get_code(symbol=…)` | `Read` with tight line range |
| **1st** | Find a symbol / class / function | `find_symbol` | `search_codebase` → `Bash: grep` |
| **1st** | Search the codebase | `search_codebase` | `search` (deep filter) → `Bash: grep` |
| **1st** | Understand project structure | `get_repo_overview` | `Bash: ls` |
| **1st** | Check callers / blast radius | `find_symbol_usages` | `search_codebase("SymbolName")` |
| **1st** | Lint / type issues after edit | `get_code_issues` | Never skip — no fallback |
| **1st** | Trace a request end-to-end | `trace_request_flow` / `trace_symbol_calls` | `Read` the handler file |
| **2nd** | Check for duplicate symbols | `find_symbol` + `search_codebase` | Required — no skipping |
| **2nd** | Understand cross-file wiring | `find_dependencies` + `get_graph_neighbors` | `Read` import block only |

**When a Cortex tool returns empty for a known symbol:** say the index may be behind, suggest `cortex reindex` — do NOT silently fall back to grep without saying so.

**`get_code_issues` has no fallback.** It is required after every substantive edit, no matter how small the change looks.

---

## Discovery ladder (required path for new work)

On a **new user request**, move **down the ladder one level at a time**. Do not paste whole files from disk — use MCP at each step.

```mermaid
flowchart TD
  L0[L0 get_repo_overview] --> L1[L1 search_codebase]
  L1 --> L2[L2 get_file_metadata]
  L2 --> L3[L3 get_code]
  L3 --> L4[L4 impact: usages + graph + trace]
  L4 --> L5[L5 implement]
  L5 --> L6[L6 get_code_issues]
```

| Level | Tool | You get | You do **not** get |
|-------|------|---------|-------------------|
| **L0 — Map** | `get_repo_overview` (budget ~5000) | Project stats, **folder tree**, graph sample, skills | Source code |
| **L1 — Locate** | `search_codebase` + `find_symbol` | Candidate files and symbols | Source code |
| **L2 — Skeleton** | `get_file_metadata` on **one** path | Classes, methods, imports, **line_start / line_end** | Source code |
| **L3 — Source** | `get_code` with `path` + `symbol=` **or** `line_start` / `line_end` | `path`, line range, **compact code** only for that range | Whole file |
| **L4 — Impact** | `find_symbol_usages`, `trace_symbol_calls`, `get_graph_neighbors`, `find_dependencies` | Callers, callees, module wiring | — |
| **L5 — Edit** | Your editor / patch | — | — |
| **L6 — Verify** | `get_code_issues` on each touched file | Lint/type issues | — |

### L0 — Repo overview (first call on unfamiliar work)

```
get_repo_overview(budget=5000)
```

Use when: new task, new area of the codebase, or after long gap.  
Optional deeper map: `get_project_context(sections="summary,files,symbols_compact,graph,skills")`.

### L1 — Find candidates

```
search_codebase("order checkout")
find_symbol("CheckoutService")
```

Pick **one hub file** to open next.

### L2 — File skeleton (before reading code)

```
get_file_metadata(path="src/services/checkout.py")
```

Read: imports, class/method names, **line_start**, **line_end**.  
Plan which symbol(s) you need — still no full file read.

### L3 — Read only the lines you need

```
get_code(path="src/services/checkout.py", symbol="process_payment")
```

or

```
get_code(path="src/services/checkout.py", line_start=40, line_end=95)
```

Use `include_code=false` if you only need the line range.  
Use `context_lines=2` sparingly for surrounding context.

**After L3**, use your editor to apply changes — do not call `get_code` for every file in the repo.

### L4 — Impact before cross-file edits

```
find_symbol_usages("process_payment")
trace_symbol_calls(name="process_payment", file="src/services/checkout.py", depth=3)
get_graph_neighbors(node_id="file:/abs/path/to/checkout.py", depth=2)
find_dependencies(path="src/services/checkout.py")
```

Only when the change touches imports, public API, or multiple modules.

### L5–L6 — Implement and verify

See [Universal action protocol](#universal-action-protocol-all-code-changes).

---

## Anti-redundancy gate (before writing new code)

**Required** whenever you are about to add a file, class, function, method, route, component, hook, constant, or utility — not only on large features.

Answer these **in writing** (one short line each) before the first edit. **If any "STOP if match" cell returns a result, you do NOT write new code — extend the existing symbol.**

| # | Question | Exact tool call | Rule |
|---|----------|------------------|------|
| 1 | Does this **symbol name** already exist? | `find_symbol("ExactName")` | **STOP if any row returned.** Extend, do not duplicate. |
| 2 | Does something **already do this job** under a different name? | `search_codebase("<behavior keywords>")` (e.g. `"send email"`, `"validate cart"`) | **STOP if any result.** Reuse via import. |
| 3 | Is there an existing **hub** to extend (service, view, component)? | `get_file_metadata(path)` on candidate files from #2 | If hub found, add a method there — do NOT create a parallel `*Service`. |
| 4 | Would this **duplicate a route, API, or URL**? | Framework skills if active (`list_django_urls`, `get_route_tree`, `list_api_routes`, …) + `search_codebase` | **STOP if duplicate.** Update the existing route handler. |
| 5 | About to call a real symbol you didn't define? Get its exact signature first. | `find_symbol("ClassName.method_name")` | Treat the returned signature as **ground truth** — your training-data signature is irrelevant. |
| 6 | About to **find a pattern** ("how is X done here?") | `get_pattern("viewset_layer" \| "service_layer" \| "celery_task" \| "next_app_route" \| "dependency_injection")` | Returns the fingerprint **+ 3 real examples from this repo**. Follow the pattern; don't invent one. |
| 7 | About to **modify** an existing symbol? | `check_impact(symbol="Name")` | Returns one compact payload: direct callers, indirect chain, imports_from, imported_by, graph neighbors, risk_level. **Plan for every blast-radius row before editing.** |
| 8 | Am I creating a **parallel module** instead of extending one? | `find_dependencies(path)` — prefer editing the module that already has dependents | Module with the most dependents = correct hub. |

### Cluster-aware shortcut

Before running the gate, ask: "is the area I'm touching already a known cluster?"

```
find_clusters(member_contains="<symbol or feature keyword>")
   → if non-empty: get_cluster(<id>) gives the whole feature in one call.
```

One `get_cluster` call replaces a 5-call discovery ladder for understanding a feature. Use it whenever you're about to modify code in an area you don't already own.

### Worked example — agent task: "add a user-creation flow"

```
1. find_clusters(member_contains="user")        → 1 cluster: "POST /api/users/"
   get_cluster(<id>) → see entry point + members (AuthViewSet.create, UserSerializer, UserService.create_user, …)
2. find_symbol("UserService")                   → 1 row: services/user.py:8
   STOP. Extend UserService instead of creating UserCreator.
3. find_symbol("UserService.create_user")       → 1 row, signature: create_user(self, email: str) -> User
   STOP. The method exists. Read it, decide whether your need is already met.
4. check_impact(symbol="create_user")           → direct_callers=[AuthViewSet.signup], risk_level=LOW
   Safe to extend create_user's body. Plan to update AuthViewSet only if signature changes.
5. get_pattern("service_layer")                 → fingerprint + 3 examples (UserService, OrderService, …)
   Match the constructor-injection style shown in the examples.
```

### Decision after the gate

| Result | Action |
|--------|--------|
| **Match found** (same or overlapping behavior) | **Extend** the existing symbol/file. Do not add a second implementation. |
| **Similar but different** | Reuse via import/call; document why a new symbol is needed in your plan. |
| **No match** | Proceed — note "dedupe check: no match" in one line, then implement. |

### After you write (redundancy verify)

| Check | Tool |
|-------|------|
| Same name twice? | `find_symbol` on every **new** public name |
| Orphan duplicate? | `search_codebase` for the name prefix you introduced |
| Dead parallel path? | `find_symbol_usages` on new public API — expect real callers |
| Duplicate edges? | `get_graph_neighbors` if you added imports/calls |

Tell the user explicitly: **"Dedupe: extended X"** or **"Dedupe: no existing implementation; added Y."**

### What counts as redundant (do not add)

- Second `UserService`, `UserManager`, `UserHandler` when one exists — pick the existing one and extend it.
- Second `*Service`, `*Manager`, `*Helper`, or `*Util` with the same domain prefix as an existing class.
- Second `utils.py`, `helpers.py`, `common.py` in any folder that already has one — append to the existing file.
- Copy-paste handler "for clarity" next to an existing one — refactor the existing one if it's unclear.
- New React component that only wraps an existing component with no new behavior — pass props or use composition instead.
- New MCP tool, CLI command, or config key that mirrors an existing one.

**Exception:** User explicitly asked for a duplicate (e.g. A/B variant, deprecated shim) — say so in the plan before adding it.

---

## 0. Start every task: classify and choose a playbook

Before touching code, label the request **once** (pick the closest match):

| Type | Signals | Playbook |
|------|---------|----------|
| **Trivial** | Typo, comment, one-line fix, user named exact file+line | [§1 Trivial](#1-trivial-change) |
| **Question** | “How does X work?”, “Where is Y?”, no edit requested | [§2 Explain only](#2-explain-only-no-code-changes) |
| **Bug fix** | Broken behavior, error, regression | [§3 Bug fix](#3-bug-fix) |
| **Feature** | New behavior, endpoint, component, capability | [§4 Feature](#4-feature-or-behavior-change) |
| **Refactor** | Rename, move, dedupe, structure change, no new behavior | [§5 Refactor](#5-refactor-or-rename) |
| **Review** | “Review this PR/file”, quality audit | [§6 Review](#6-review-only) |
| **Config / ops** | env, deploy, cortex itself, tooling | [§7 Config](#7-config-and-tooling) — minimal Cortex use |

If the user mixed types (e.g. “fix bug and add logging”), treat as **feature** or **bug** whichever is primary; call out scope in one sentence before acting.

```mermaid
flowchart TD
  A[User request] --> B{Code change?}
  B -->|No| Q[Explain only §2]
  B -->|Yes| C{One line / typo?}
  C -->|Yes| T[Trivial §1]
  C -->|No| D{Broken vs new vs restructure?}
  D -->|Broken| F[Bug fix §3]
  D -->|New behavior| G[Feature §4]
  D -->|Restructure| R[Refactor §5]
  D -->|Review only| V[Review §6]
```

---

## Universal action protocol (all code changes)

Follow this loop unless the user explicitly forbids a step.

### Step 1 — Align (10–30 seconds)

- Restate **goal**, **files likely touched**, and **out of scope** in plain language.
- If the request is ambiguous, **ask one focused question** or state your assumption and proceed only when reasonable.
- **Stop and ask** before: changing UI/layout, API contracts, DB models/migrations, auth, deleting files, or large multi-package refactors.

### Step 2 — Gather (Cortex, before edits)

Follow the **[Discovery ladder](#discovery-ladder-required-path-for-new-work)** (L0→L3 minimum).  
Do **not** skip L2 and pull full files from disk when metadata + `get_code` ranges are enough.

Add L4 when cross-file or wiring is involved.

**Node id format:** `file:/full/path/to/module.py` (paths from `get_file_metadata` or `list_indexed_files`).

### Step 3 — Plan (brief, visible to user)

- List **concrete edits** (file + what changes).  
- Note **risks** (callers, migrations, breaking API).  
- Prefer **smallest correct diff**; extend existing code over new parallel modules.

### Step 4 — Implement

- Match existing naming, patterns, imports from metadata and neighbors.  
- **One logical change per step** when the blast radius is large.  
- New public symbols: docstring (one line minimum).  
- Do **not** add TODOs for required behavior; implement or say what blocks you.

### Step 5 — Verify (required)

| Check | Tool | Rule |
|-------|------|------|
| Lint / types | `get_code_issues` on **each modified file** | Fix errors you introduced; separate pre-existing issues |
| Wiring | `find_symbol_usages` on new/changed public symbols | Expected callers exist |
| Graph sanity | `get_graph_neighbors` / `find_dependencies` if imports changed | No accidental duplicates or cycles |
| Dedupe | [Anti-redundancy gate](#anti-redundancy-gate-before-writing-new-code) + `find_symbol` / `search_codebase` | No parallel implementations |

### Step 6 — Report

Use this structure (short is fine):

1. **What changed** — files and behavior  
2. **Context used** — symbols/paths (no “MCP” jargon)  
3. **Issues** — from `get_code_issues`: fixed vs left  
4. **Follow-ups** — only if blocked or out of scope  

---

## 1. Trivial change

**When:** Single location, no import/API/graph impact.

1. `get_file_metadata` or `find_symbol` on the target (optional if user gave exact path).  
2. Edit.  
3. `get_code_issues` on that file.

Skip graph and `get_project_context`.

---

## 2. Explain only (no code changes)

**When:** User wants understanding, not a fix.

1. `search_codebase` + `find_symbol` for entry points.  
2. `get_file_metadata` on hub files.  
3. `trace_symbol_calls` or `get_graph_neighbors` for flow questions.  
4. Answer with **file paths and roles**; offer to implement only if they ask.

Do **not** edit files unless requested.

---

## 3. Bug fix

**Goal:** Smallest change that restores correct behavior.

| Phase | Actions |
|-------|---------|
| **Reproduce mentally** | Parse error message, stack, or steps; identify **symptom vs root cause** |
| **Locate** | `find_symbol` / `search_codebase` → `get_file_metadata` on suspect files |
| **Blast radius** | `find_symbol_usages` on failing symbol; `trace_symbol_calls` or `get_graph_neighbors` for upstream/downstream |
| **Hypothesis** | State likely cause in one sentence before editing |
| **Fix** | Minimal patch; avoid drive-by refactors |
| **Verify** | `get_code_issues` on touched files; re-check usages if signature changed |

If logs mention a symbol, resolve it with tools — do not guess line numbers.

**Do not** expand scope (new features, UI redesign) while fixing a bug unless the user agrees.

---

## 4. Feature or behavior change

Use the full **Universal action protocol**.

### Phase A — Understand

| Step | Tool |
|------|------|
| A1 | `get_architecture_summary` (optional, large repos) |
| A2 | `get_project_context` budget 4000–8000 |
| A3 | `search_codebase` — feature keywords |
| A4 | `find_symbol` — every **new** name you plan to introduce |
| A5 | `get_file_metadata` — files you will edit |

Pick a **hub file** (service, view, route, component) for graph steps.

### Phase B — Map (before cross-file wiring)

| Step | Tool |
|------|------|
| B1 | `find_dependencies` on each primary file |
| B2 | `get_graph_neighbors` `file:<path>` depth 2 |
| B3 | `trace_symbol_calls` on main symbol depth 3 |

Skip Phase B only if the change is **inside one function body** with no import/API changes.

### Phase C — Implement

Complete the [Anti-redundancy gate](#anti-redundancy-gate-before-writing-new-code) first.  
Extend existing types/routes/components when `find_symbol` finds a match.

### Phase D — Validate

All checks from **Step 5 — Verify**.

---

## 5. Refactor or rename

**Order matters** — usages before rename, lint after.

1. `find_symbol_usages` — full blast radius **before** rename.  
2. `find_dependencies` on affected files.  
3. `get_graph_neighbors` on hub files — edit order.  
4. Refactor in **small commits/steps** (mechanically safe order).  
5. `find_symbol_usages` **after** — no stale references.  
6. `get_code_issues` on all touched files.

Renames: never leave duplicate definitions; search for old name after change.

---

## 6. Review only

**When:** User wants feedback, not implementation.

1. `get_file_metadata` / `find_symbol` on scope.  
2. `get_code_issues` on reviewed paths.  
3. `find_dependencies` / `get_graph_neighbors` for coupling and risk.  
4. Output: severity-ordered findings (correctness → security → maintainability).  

Implement fixes only if the user asks to apply them.

---

## 7. Config and tooling

**When:** cortex.toml, MCP, env, CI, editor config.

- Prefer project docs and existing config files over guessing.  
- **Do not** change API keys, model fields, or production secrets.  
- After changing Cortex integration: suggest `cortex agents sync` / `cortex agents fix-mcp` only when relevant — do not rewrite `mcp.json` on every skill toggle.

---

## Decision rules (quick reference)

| Situation | Do this |
|-----------|---------|
| About to add a class/function/route/component | `search_codebase` + `find_symbol` first — **extend** if exists |
| About to add import or call across files | `find_dependencies` + `get_graph_neighbors` first |
| After any edit | `get_code_issues` on modified files |
| Unsure which file owns behavior | `search_codebase` → `trace_symbol_calls` / graph neighbors |
| User said “quick fix” but touch is multi-file | Upgrade to **bug** or **feature** playbook |
| Tools return empty for known symbol | Mention reindex (`cortex reindex` / `cortex start`); do not invent symbols |
| UI/UX change requested | Confirm layout/workflow with user if not specified |
| Stale index suspected | Trust tools when populated; suggest reindex when empty |

---

## Tool reference (core MCP)

| Tool | Use when |
|------|----------|
| `get_repo_overview` | **L0** — new task; stats + folder tree + graph sample |
| `get_project_context` | Deeper L0 with custom `sections` / `budget` |
| `search_codebase` | **L1** — keyword discovery |
| `find_symbol` | **L1** — definition, signature, line range |
| `get_file_metadata` | **L2** — file skeleton (no source) |
| `get_code` | **L3** — source for symbol or line range only |
| `find_symbol_usages` | **L4** — callers / refs |
| `trace_symbol_calls` | **L4** — call chain |
| `get_graph_neighbors` | **L4** — related nodes `file:…` |
| `find_dependencies` | **L4** — imports + dependents |
| `get_code_issues` | **L6** — after every implementation |
| `get_architecture_summary` | Quick counts only |
| `list_indexed_files` | Flat path list (prefer `get_repo_overview` tree) |

### Framework skills

If active, see `cortex-skill-*` rule files. Prefer skill tools (`trace_request_flow`, `list_django_urls`, `get_python_issues`, etc.) over guessing framework layout.

---

## Hard limits (do not violate)

- Do **not** skip `get_code_issues` after substantive edits.  
- Do **not** create parallel modules/types without dedupe checks.  
- Do **not** add cross-file imports without dependency/graph context.  
- Do **not** call graph tools on random nodes every turn — only when relationships matter.  
- Do **not** read whole repositories when targeted metadata suffices.  
- Do **not** change major UI/workflow, server model fields, or API keys without explicit user approval.  
- Do **not** replace working code with TODOs or “coming soon”.  

---

## When the index may be stale

If files changed outside the session or tools return empty for known symbols, say indexing may be behind and suggest `cortex reindex` or `cortex start`. Otherwise prefer tool output over manual tree walks.
