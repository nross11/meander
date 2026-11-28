-- Street Mapper schema. Statements are idempotent so they can be re-run safely.

CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,                 -- random id
  google_sub TEXT NOT NULL UNIQUE,     -- Google account subject
  email TEXT,
  name TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Long-lived sign-in sessions. Only a hash of the cookie token is stored.
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);

-- A walk groups the ratings made in one outing. The GPS trace stays here, never in the repo.
CREATE TABLE IF NOT EXISTS walks (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id),
  mode TEXT NOT NULL DEFAULT 'walk',   -- walk | bike
  started_at TEXT NOT NULL DEFAULT (datetime('now')),
  ended_at TEXT,
  trace TEXT                           -- JSON array of [lon, lat, unix_ms]
);

-- One rating per person, per street block, per walk. value: 0 = meh, 0.5 = nice, 1 = great.
CREATE TABLE IF NOT EXISTS ratings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT NOT NULL REFERENCES users(id),
  segment_key TEXT NOT NULL,           -- OSM way id + end node ids, stable across rebuilds
  walk_id TEXT REFERENCES walks(id),
  value REAL NOT NULL CHECK (value IN (0, 0.5, 1)),
  tags TEXT,                           -- JSON array, optional
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (user_id, segment_key, walk_id)
);
CREATE INDEX IF NOT EXISTS ratings_segment ON ratings(segment_key);
