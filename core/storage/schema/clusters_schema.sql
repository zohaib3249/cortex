-- Clusters: deterministic groups of related symbols (execution flows,
-- pattern groups, change-coupling groups). Added in schema_version=2.

CREATE TABLE IF NOT EXISTS clusters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    type TEXT NOT NULL,                 -- 'execution'|'pattern'|'change'
    framework TEXT,                     -- 'django'|'nextjs'|'celery'|… nullable
    cohesion_score REAL NOT NULL DEFAULT 0.0,
    entry_point TEXT,                   -- node_id or symbol key
    last_updated REAL NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_clusters_type ON clusters(type);
CREATE INDEX IF NOT EXISTS idx_clusters_entry ON clusters(entry_point);

CREATE TABLE IF NOT EXISTS cluster_members (
    cluster_id INTEGER NOT NULL REFERENCES clusters(id) ON DELETE CASCADE,
    symbol TEXT NOT NULL,
    role TEXT,                          -- 'entry'|'view'|'serializer'|'model'|'task'|…
    file TEXT NOT NULL,
    PRIMARY KEY (cluster_id, symbol, file)
);

CREATE INDEX IF NOT EXISTS idx_cluster_members_file ON cluster_members(file);
CREATE INDEX IF NOT EXISTS idx_cluster_members_symbol ON cluster_members(symbol);
