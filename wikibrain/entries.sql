CREATE TABLE IF NOT EXISTS context_packets (
    id TEXT PRIMARY KEY,
    document TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entries (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    kind TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entry_revisions (
    id INTEGER PRIMARY KEY,
    entry_id TEXT NOT NULL REFERENCES entries(id),
    packet_id TEXT NOT NULL REFERENCES context_packets(id),
    placement TEXT NOT NULL CHECK (placement IN ('direct','indirect','provisional')),
    UNIQUE (entry_id, packet_id)
);
CREATE TABLE IF NOT EXISTS entry_aliases (
    entry_id TEXT NOT NULL REFERENCES entries(id),
    alias TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY (entry_id, alias)
);
