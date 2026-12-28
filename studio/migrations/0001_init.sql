-- AI Media Studio schema, version 1.
-- Money is stored as integer millionths ("micros") of the stated currency. Times are UTC, ISO 8601, ending in Z.

CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT, updated_at TEXT);

CREATE TABLE directions(             -- what the operator wants a creator to cover
  id INTEGER PRIMARY KEY, creator_id TEXT NOT NULL, text TEXT NOT NULL, active INTEGER DEFAULT 1, actor TEXT, created_at TEXT);

CREATE TABLE runs(
  id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT, trigger TEXT, status TEXT, summary TEXT);

CREATE TABLE topics(
  id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, creator_id TEXT NOT NULL,
  scope TEXT NOT NULL CHECK(scope IN ('trend','channel','account','news','community','manual')),
  platform TEXT, source_id TEXT, source_label TEXT, title TEXT NOT NULL, url TEXT NOT NULL, summary TEXT, links TEXT,
  metric_name TEXT, published_at TEXT, first_seen_at TEXT, last_seen_at TEXT, cluster TEXT, outlets INTEGER DEFAULT 1,
  recency REAL, popularity REAL, growth REAL, growth_per_hour REAL, growth_kind TEXT, score REAL, explain TEXT,
  status TEXT DEFAULT 'new', reason TEXT);
CREATE INDEX ix_topics_pick ON topics(creator_id, status, score);
CREATE TABLE topic_snapshots(id INTEGER PRIMARY KEY, topic_id INTEGER NOT NULL REFERENCES topics(id), collected_at TEXT NOT NULL, value REAL NOT NULL);
CREATE INDEX ix_snap ON topic_snapshots(topic_id, collected_at);

CREATE TABLE productions(
  id TEXT PRIMARY KEY, creator_id TEXT NOT NULL, run_id INTEGER, topic_id INTEGER, slot_key TEXT UNIQUE, origin TEXT DEFAULT 'pipeline',
  status TEXT NOT NULL, stage TEXT, title TEXT, angle TEXT, wait_kind TEXT, wait_detail TEXT, error TEXT,
  version INTEGER DEFAULT 0, created_at TEXT, updated_at TEXT);
CREATE TABLE evidence(
  id INTEGER PRIMARY KEY, production_id TEXT NOT NULL, n INTEGER, url TEXT, source TEXT, fetched_at TEXT, ok INTEGER, error TEXT,
  sentences TEXT, removed TEXT, UNIQUE(production_id, n));
CREATE TABLE claims(
  id INTEGER PRIMARY KEY, production_id TEXT NOT NULL, n INTEGER, fact TEXT, refs TEXT, quote TEXT, url TEXT, status TEXT, note TEXT,
  UNIQUE(production_id, n));
CREATE TABLE revisions(
  id INTEGER PRIMARY KEY, production_id TEXT NOT NULL, n INTEGER, author TEXT, script TEXT, request TEXT, checks TEXT, review TEXT,
  verdict TEXT, created_at TEXT, UNIQUE(production_id, n));
CREATE TABLE assets(
  id INTEGER PRIMARY KEY, production_id TEXT NOT NULL, revision INTEGER, scene INTEGER, kind TEXT, name TEXT, file TEXT, source_url TEXT,
  author TEXT, license TEXT, license_url TEXT, attribution TEXT, sha256 TEXT, status TEXT, note TEXT);
CREATE TABLE renders(
  id INTEGER PRIMARY KEY, production_id TEXT NOT NULL, version INTEGER, revision INTEGER, folder TEXT, sha256 TEXT, duration REAL,
  seconds REAL, qc TEXT, posts TEXT, created_at TEXT, UNIQUE(production_id, version));
CREATE TABLE approvals(
  id INTEGER PRIMARY KEY, production_id TEXT NOT NULL, version INTEGER, scope TEXT, decision TEXT, actor TEXT, note TEXT, created_at TEXT);

CREATE TABLE distributions(
  id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, production_id TEXT NOT NULL, version INTEGER NOT NULL, creator_id TEXT, account TEXT NOT NULL,
  platform TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('rehearsal','live')), visibility TEXT, scheduled_at TEXT, published_at TEXT,
  state TEXT NOT NULL CHECK(state IN ('queued','uploading','rehearsed','uploaded','draft','private','public','failed','unknown','cancelled')),
  external_id TEXT, url TEXT, error TEXT, attempts INTEGER DEFAULT 0, created_at TEXT, updated_at TEXT);
CREATE TABLE receipts(               -- append only: what each platform answered, step by step
  id INTEGER PRIMARY KEY, distribution_id INTEGER NOT NULL, attempt INTEGER, stage TEXT, ok INTEGER, ref TEXT, detail TEXT, ts TEXT);

CREATE TABLE metric_snapshots(       -- cumulative totals as reported at one moment; NULL means "not reported", never zero
  id INTEGER PRIMARY KEY, distribution_id INTEGER NOT NULL, collected_at TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('measured','estimated','simulated')), source TEXT,
  impressions INTEGER, plays INTEGER, qualified_views INTEGER, monetizable_views INTEGER, completion REAL,
  likes INTEGER, comments INTEGER, shares INTEGER, followers INTEGER,
  revenue_micros INTEGER, currency TEXT, revenue_status TEXT CHECK(revenue_status IN ('pending','estimated','settled')));
CREATE INDEX ix_metrics ON metric_snapshots(distribution_id, kind, collected_at);

CREATE TABLE ledger(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, run_id INTEGER, production_id TEXT, creator_id TEXT, distribution_id INTEGER, role TEXT,
  category TEXT NOT NULL, provider TEXT, item TEXT, qty REAL, unit TEXT, amount_micros INTEGER NOT NULL, currency TEXT NOT NULL,
  report_micros INTEGER NOT NULL, fx_rate TEXT, kind TEXT NOT NULL CHECK(kind IN ('measured','estimated','simulated')),
  cash INTEGER NOT NULL DEFAULT 1, reservation_id INTEGER, note TEXT);
CREATE INDEX ix_ledger ON ledger(production_id, ts);
CREATE TABLE reservations(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, production_id TEXT, creator_id TEXT, purpose TEXT, amount_micros INTEGER NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('held','settled','released')), actual_micros INTEGER, closed_at TEXT);
CREATE TABLE model_calls(
  id INTEGER PRIMARY KEY, ts TEXT, run_id INTEGER, production_id TEXT, role TEXT, tier TEXT, provider TEXT, model TEXT,
  input_tokens INTEGER, output_tokens INTEGER, cached_tokens INTEGER, tokens_kind TEXT, cache_hit INTEGER DEFAULT 0, ms INTEGER, status TEXT,
  api_equivalent_micros INTEGER);   -- report currency; what the same tokens would cost through an API. Never part of any total.
CREATE TABLE llm_cache(key TEXT PRIMARY KEY, response TEXT, created_at TEXT);

CREATE TABLE events(
  id INTEGER PRIMARY KEY, ts TEXT, run_id INTEGER, production_id TEXT, role TEXT, to_role TEXT, how TEXT, level TEXT, title TEXT,
  detail TEXT, status TEXT, ms INTEGER);
CREATE INDEX ix_events ON events(production_id);
CREATE TABLE alerts(id INTEGER PRIMARY KEY, key TEXT UNIQUE, ts TEXT, level TEXT, title TEXT, detail TEXT, production_id TEXT, closed_at TEXT);
CREATE TABLE decisions(
  id INTEGER PRIMARY KEY, ts TEXT, creator_id TEXT, kind TEXT, title TEXT, basis TEXT, before TEXT, after TEXT, state TEXT, applied_at TEXT,
  outcome TEXT, checked_at TEXT);
CREATE TABLE slots(
  key TEXT PRIMARY KEY, creator_id TEXT, due_at TEXT, local TEXT, tz TEXT, state TEXT, production_id TEXT, note TEXT);
