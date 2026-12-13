CREATE TABLE IF NOT EXISTS hypotheses (
    id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    statement TEXT NOT NULL,
    protocol TEXT NOT NULL,
    supersedes INTEGER,
    PRIMARY KEY(id,revision)
);
CREATE TABLE IF NOT EXISTS synthesis_queue (
    hypothesis_id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    generation INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','done','retired')),
    reason TEXT NOT NULL,
    FOREIGN KEY(hypothesis_id,revision) REFERENCES hypotheses(id,revision)
);
CREATE TABLE IF NOT EXISTS synthesis_results (
    id INTEGER PRIMARY KEY,
    hypothesis_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    generation INTEGER NOT NULL,
    snapshot_id TEXT NOT NULL,
    status TEXT NOT NULL,
    result TEXT NOT NULL,
    UNIQUE(hypothesis_id,revision,generation),
    FOREIGN KEY(hypothesis_id,revision) REFERENCES hypotheses(id,revision)
);
CREATE TRIGGER IF NOT EXISTS requeue_synthesis_after_placement AFTER INSERT ON entry_revisions BEGIN
    UPDATE synthesis_queue SET generation=generation+1,status='pending',
        reason='Entry revision ' || NEW.id WHERE status != 'retired';
END;
CREATE TRIGGER IF NOT EXISTS requeue_synthesis_after_source AFTER INSERT ON sources BEGIN
    UPDATE synthesis_queue SET generation=generation+1,status='pending',
        reason='New archive source ' || NEW.id WHERE status != 'retired';
END;
CREATE TRIGGER IF NOT EXISTS requeue_synthesis_after_source_index AFTER UPDATE OF extraction_status ON sources
WHEN OLD.extraction_status != NEW.extraction_status BEGIN
    UPDATE synthesis_queue SET generation=generation+1,status='pending',
        reason='Source extraction changed ' || NEW.id WHERE status != 'retired';
END;
