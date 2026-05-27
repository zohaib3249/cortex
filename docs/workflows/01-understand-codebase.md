You are analyzing this codebase. Work through every step below in order. Use Cortex MCP tools at every step — do not read raw files directly.

---

**STEP 1 — Project map**
Run `get_repo_overview(budget=6000)`.
Tell me:
- Total files and language breakdown
- What each top-level folder owns (one sentence each)
- Active skills and what they index
- Graph node/edge count

**STEP 2 — Architecture**
Run `get_architecture_summary()`.
Tell me:
- Primary framework and language
- Entry points (main files, app factories, routers)
- Anything unusual about the structure

**STEP 3 — Core domain**
Run `search_codebase("<DOMAIN_KEYWORD>")` — replace with the main thing this app does (e.g. "order", "product", "user", "booking").
Run `find_symbol("<MAIN_CLASS_OR_SERVICE>")` — the central model or service class.
Tell me:
- Which files own the core domain?
- What are the main data models and service classes?

**STEP 4 — Entry points**
Run the tool that matches the active stack:
- Django → `list_api_chains(limit=20)`
- FastAPI → `list_api_routes(limit=20)`
- Next.js → `get_route_tree()`
- React → `list_react_components(limit=30)`
- Flutter → `get_flutter_project_map()`
- Go → `get_go_project_map()`
- C# → `get_csharp_project_map()`

**STEP 5 — Hub file dependencies**
Pick the single most central file from Step 3.
Run `find_dependencies(path="<HUB_FILE>")`.
Run `get_graph_neighbors(node_id="file:<ABSOLUTE_PATH>", depth=2)`.
Tell me what this file imports and what depends on it.

**STEP 6 — Code quality**
Run `get_code_issues(path="<HUB_FILE>", limit=30)`.
List any errors or warnings. Do not fix them unless I ask.

**STEP 7 — Summary**
Give me:
1. What this project does — one sentence
2. Tech stack
3. Each top-level folder and what it owns
4. The 5 most important files and what they control
5. Any obvious quality or architecture concerns
6. Where to start if I want to add a feature or fix a bug
