CREATE TABLE IF NOT EXISTS legacy_articles (
    source_id INTEGER PRIMARY KEY REFERENCES sources(id),
    entry_id TEXT NOT NULL REFERENCES entries(id),
    action TEXT NOT NULL CHECK(action IN ('new_entry','matched_existing'))
);
CREATE INDEX IF NOT EXISTS legacy_articles_entry ON legacy_articles(entry_id);
