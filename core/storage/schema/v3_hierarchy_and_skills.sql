-- Schema v3: hierarchical clusters + per-skill SQLite tables.
--
-- Two changes:
--   1. clusters gains parent_id / level / kind so the engine can model a
--      project → app → feature tree.
--   2. Every skill that previously persisted to JSON (django, nextjs,
--      celery, react, typescript, fastapi, flutter, golang, csharp) now
--      has its own tables. Legacy JSON files are deleted at boot.
--
-- All CREATE TABLE statements use IF NOT EXISTS so re-running the
-- migration is a no-op. The ALTER TABLE statements are guarded in the
-- migration runner (sqlite ALTER TABLE ADD COLUMN raises on duplicate).

-- ── Clusters: hierarchy ───────────────────────────────────────────────
ALTER TABLE clusters ADD COLUMN parent_id INTEGER REFERENCES clusters(id) ON DELETE CASCADE;
ALTER TABLE clusters ADD COLUMN level TEXT NOT NULL DEFAULT 'feature';
ALTER TABLE clusters ADD COLUMN kind TEXT;

CREATE INDEX IF NOT EXISTS idx_clusters_parent ON clusters(parent_id);
CREATE INDEX IF NOT EXISTS idx_clusters_level ON clusters(level);
CREATE INDEX IF NOT EXISTS idx_clusters_kind ON clusters(kind);

-- ── Django ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS django_apps (
    name TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    last_updated REAL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS django_models (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    docstring TEXT,
    fields TEXT NOT NULL DEFAULT '[]',
    relationships TEXT NOT NULL DEFAULT '[]',
    meta TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (name, file)
);
CREATE INDEX IF NOT EXISTS idx_django_models_name ON django_models(name);
CREATE INDEX IF NOT EXISTS idx_django_models_file ON django_models(file);

CREATE TABLE IF NOT EXISTS django_serializers (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    model TEXT,
    fields_declaration TEXT NOT NULL DEFAULT '{}',
    fields TEXT NOT NULL DEFAULT '[]',
    nested TEXT NOT NULL DEFAULT '[]',
    validators TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (name, file)
);
CREATE INDEX IF NOT EXISTS idx_django_serializers_name ON django_serializers(name);
CREATE INDEX IF NOT EXISTS idx_django_serializers_model ON django_serializers(model);
CREATE INDEX IF NOT EXISTS idx_django_serializers_file ON django_serializers(file);

CREATE TABLE IF NOT EXISTS django_viewsets (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    bases TEXT NOT NULL DEFAULT '[]',
    queryset TEXT,
    permissions TEXT NOT NULL DEFAULT '[]',
    filter_backends TEXT NOT NULL DEFAULT '[]',
    serializer_class TEXT,
    actions TEXT NOT NULL DEFAULT '[]',
    docstring TEXT,
    PRIMARY KEY (name, file)
);
CREATE INDEX IF NOT EXISTS idx_django_viewsets_name ON django_viewsets(name);
CREATE INDEX IF NOT EXISTS idx_django_viewsets_serializer ON django_viewsets(serializer_class);
CREATE INDEX IF NOT EXISTS idx_django_viewsets_file ON django_viewsets(file);

CREATE TABLE IF NOT EXISTS django_url_configs (
    file TEXT PRIMARY KEY,
    patterns TEXT NOT NULL DEFAULT '[]',
    routers TEXT NOT NULL DEFAULT '[]',
    includes TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS django_api_chains (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    method TEXT,
    view TEXT,
    viewset TEXT,
    serializer TEXT,
    model TEXT,
    file TEXT,
    type TEXT NOT NULL DEFAULT 'urlpattern',
    payload TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_django_api_chains_url ON django_api_chains(url);
CREATE INDEX IF NOT EXISTS idx_django_api_chains_viewset ON django_api_chains(viewset);

CREATE TABLE IF NOT EXISTS django_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signal TEXT NOT NULL,
    receiver TEXT NOT NULL,
    sender TEXT,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_django_signals_signal ON django_signals(signal);
CREATE INDEX IF NOT EXISTS idx_django_signals_receiver ON django_signals(receiver);

-- ── Next.js ───────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nextjs_routes (
    path TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    kind TEXT,
    PRIMARY KEY (path, file)
);
CREATE INDEX IF NOT EXISTS idx_nextjs_routes_path ON nextjs_routes(path);
CREATE INDEX IF NOT EXISTS idx_nextjs_routes_file ON nextjs_routes(file);

CREATE TABLE IF NOT EXISTS nextjs_api_routes (
    path TEXT NOT NULL,
    method TEXT,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    PRIMARY KEY (path, method, file)
);
CREATE INDEX IF NOT EXISTS idx_nextjs_api_routes_path ON nextjs_api_routes(path);

CREATE TABLE IF NOT EXISTS nextjs_server_actions (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    args TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (name, file)
);
CREATE INDEX IF NOT EXISTS idx_nextjs_server_actions_file ON nextjs_server_actions(file);

CREATE TABLE IF NOT EXISTS nextjs_files (
    file TEXT PRIMARY KEY,
    data TEXT NOT NULL DEFAULT '{}'
);

-- ── React ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS react_components (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    kind TEXT,
    props TEXT NOT NULL DEFAULT '[]',
    hooks TEXT NOT NULL DEFAULT '[]',
    api_calls TEXT NOT NULL DEFAULT '[]',
    children_components TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (name, file)
);
CREATE INDEX IF NOT EXISTS idx_react_components_name ON react_components(name);
CREATE INDEX IF NOT EXISTS idx_react_components_file ON react_components(file);

-- ── TypeScript ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS typescript_files (
    file TEXT PRIMARY KEY,
    data TEXT NOT NULL DEFAULT '{}'
);

-- ── Celery ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS celery_tasks (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    queue TEXT,
    bind INTEGER NOT NULL DEFAULT 0,
    retry INTEGER NOT NULL DEFAULT 0,
    decorators TEXT NOT NULL DEFAULT '[]',
    docstring TEXT,
    PRIMARY KEY (name, file)
);
CREATE INDEX IF NOT EXISTS idx_celery_tasks_queue ON celery_tasks(queue);
CREATE INDEX IF NOT EXISTS idx_celery_tasks_file ON celery_tasks(file);

CREATE TABLE IF NOT EXISTS celery_apps (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    PRIMARY KEY (name, file)
);

-- ── FastAPI ───────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS fastapi_routes (
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    handler TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    response_model TEXT,
    status_code INTEGER,
    tags TEXT NOT NULL DEFAULT '[]',
    summary TEXT,
    PRIMARY KEY (method, path, file)
);
CREATE INDEX IF NOT EXISTS idx_fastapi_routes_path ON fastapi_routes(path);

CREATE TABLE IF NOT EXISTS fastapi_models (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    bases TEXT NOT NULL DEFAULT '[]',
    fields TEXT NOT NULL DEFAULT '[]',
    docstring TEXT,
    PRIMARY KEY (name, file)
);

CREATE TABLE IF NOT EXISTS fastapi_routers (
    var_name TEXT NOT NULL,
    file TEXT NOT NULL,
    prefix TEXT,
    tags TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (var_name, file)
);

-- ── Flutter ───────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS flutter_widgets (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    kind TEXT,
    bases TEXT NOT NULL DEFAULT '[]',
    data TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (name, file)
);

CREATE TABLE IF NOT EXISTS flutter_routes (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    path TEXT,
    router TEXT,
    widget TEXT,
    PRIMARY KEY (name, file)
);

CREATE TABLE IF NOT EXISTS flutter_providers (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    kind TEXT,
    data TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (name, file)
);

CREATE TABLE IF NOT EXISTS flutter_api_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    method TEXT,
    url TEXT,
    widget TEXT,
    file TEXT,
    line INTEGER DEFAULT 0
);

-- ── Go ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS go_structs (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    package TEXT,
    fields TEXT NOT NULL DEFAULT '[]',
    methods TEXT NOT NULL DEFAULT '[]',
    docstring TEXT,
    PRIMARY KEY (name, file)
);

CREATE TABLE IF NOT EXISTS go_routes (
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    handler TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    middleware TEXT NOT NULL DEFAULT '[]',
    router_var TEXT,
    PRIMARY KEY (method, path, file)
);

CREATE TABLE IF NOT EXISTS go_interfaces (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    package TEXT,
    methods TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (name, file)
);

-- ── C# ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS csharp_classes (
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    namespace TEXT,
    kind TEXT,
    bases TEXT NOT NULL DEFAULT '[]',
    methods TEXT NOT NULL DEFAULT '[]',
    properties TEXT NOT NULL DEFAULT '[]',
    decorators TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (name, file)
);

CREATE TABLE IF NOT EXISTS csharp_routes (
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    controller TEXT,
    action TEXT,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    PRIMARY KEY (method, path, file)
);

CREATE TABLE IF NOT EXISTS csharp_di_registrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lifetime TEXT,
    service_type TEXT,
    implementation_type TEXT,
    file TEXT,
    line INTEGER DEFAULT 0
);
