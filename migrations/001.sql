CREATE TABLE IF NOT EXISTS works (
 id TEXT PRIMARY KEY, brand TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL,
 stage TEXT NOT NULL, paused INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL,
 payload TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS versions (
 uid TEXT, revision INTEGER, created TEXT, note TEXT, document TEXT,
 PRIMARY KEY(uid,revision)
);
CREATE TABLE IF NOT EXISTS events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL, uid TEXT, role TEXT,
 flag TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS expenses (
 uid TEXT, item TEXT, amount TEXT, created TEXT, PRIMARY KEY(uid,item)
);
CREATE TABLE IF NOT EXISTS reservations (
 key TEXT PRIMARY KEY, day TEXT, uid TEXT, brand TEXT, role TEXT, model TEXT,
 tokens INTEGER, value TEXT, status TEXT, created TEXT
);
CREATE TABLE IF NOT EXISTS usage (
 key TEXT PRIMARY KEY, day TEXT, uid TEXT, time TEXT, role TEXT, model TEXT,
 input INTEGER, output INTEGER, cost TEXT
);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS schedules (slot TEXT PRIMARY KEY, created TEXT, status TEXT, uid TEXT);
CREATE INDEX IF NOT EXISTS by_event ON events(uid,seq);
CREATE INDEX IF NOT EXISTS by_day ON usage(day,uid);
PRAGMA user_version=1;
