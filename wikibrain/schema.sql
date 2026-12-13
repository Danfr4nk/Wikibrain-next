CREATE TABLE IF NOT EXISTS batches (
    batch_id TEXT PRIMARY KEY,
    manifest_json BLOB NOT NULL,
    receipt_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES batches(batch_id),
    path TEXT NOT NULL,
    source_class TEXT NOT NULL,
    origin TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    extraction_status TEXT NOT NULL,
    UNIQUE (batch_id, path)
);
CREATE TABLE IF NOT EXISTS sammy_days (
    day TEXT PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id)
);
CREATE TABLE IF NOT EXISTS passages (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id),
    line_number INTEGER NOT NULL,
    text TEXT NOT NULL,
    UNIQUE (source_id, line_number)
);
CREATE VIRTUAL TABLE IF NOT EXISTS passage_fts USING fts5(
    text, content='passages', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS index_passage AFTER INSERT ON passages BEGIN
    INSERT INTO passage_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TABLE IF NOT EXISTS pending_work (
    source_id INTEGER PRIMARY KEY REFERENCES sources(id),
    next_stage TEXT NOT NULL
);
