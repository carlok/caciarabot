-- Values chosen from the /settings menu, layered over the environment.
-- env_value records what .env said at the time of the choice, so that a
-- later edit to .env wins over an older tap.
CREATE TABLE IF NOT EXISTS setting_overrides (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    env_value TEXT NOT NULL,
    updated_by INTEGER NOT NULL,
    updated_at REAL NOT NULL
);
