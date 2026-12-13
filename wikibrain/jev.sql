CREATE TABLE IF NOT EXISTS jev_plans (
    id TEXT PRIMARY KEY,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jev_responses (
    request_id TEXT PRIMARY KEY,
    model TEXT NOT NULL,
    request TEXT NOT NULL,
    raw_response TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jev_attempts (
    id INTEGER PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES jev_plans(id),
    request_id TEXT NOT NULL,
    failure TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jev_live_deliveries (
    plan_id TEXT NOT NULL REFERENCES jev_plans(id),
    request_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('reserved', 'succeeded', 'failed')),
    raw_response TEXT,
    failure TEXT,
    PRIMARY KEY (plan_id, request_id)
);
