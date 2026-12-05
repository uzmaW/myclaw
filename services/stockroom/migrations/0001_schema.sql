PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS companies (
  id            TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  plan          TEXT NOT NULL DEFAULT 'free',
  stripe_customer_id TEXT,
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS members (
  company_id    TEXT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  user_id       TEXT NOT NULL,
  role          TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'member')),
  PRIMARY KEY (company_id, user_id)
);
CREATE INDEX IF NOT EXISTS members_user_idx ON members (user_id, company_id);

CREATE TABLE IF NOT EXISTS company_settings (
  company_id        TEXT PRIMARY KEY REFERENCES companies(id) ON DELETE CASCADE,
  sales_target_cents INTEGER NOT NULL DEFAULT 10000000,
  monthly_threshold_cents INTEGER NOT NULL DEFAULT 1000000,
  product_terms     TEXT NOT NULL DEFAULT '',
  signoff_steps     TEXT NOT NULL DEFAULT '',
  version           INTEGER NOT NULL DEFAULT 1,
  updated_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
  id            TEXT PRIMARY KEY,
  company_id    TEXT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  user_id       TEXT NOT NULL,
  customer      TEXT NOT NULL,
  total_cents   INTEGER NOT NULL CHECK (total_cents >= 0),
  currency      TEXT NOT NULL DEFAULT 'USD',
  note          TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL,
  import_id     TEXT,
  import_row    INTEGER,
  UNIQUE (company_id, import_id, import_row)
);
CREATE INDEX IF NOT EXISTS orders_company_created_idx
  ON orders (company_id, created_at DESC, id);

CREATE TABLE IF NOT EXISTS imports (
  id            TEXT PRIMARY KEY,
  company_id    TEXT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  user_id       TEXT NOT NULL,
  status        TEXT NOT NULL CHECK (status IN ('processing', 'complete', 'refused', 'failed')),
  total_rows    INTEGER NOT NULL DEFAULT 0,
  done_rows     INTEGER NOT NULL DEFAULT 0,
  failed_rows   INTEGER NOT NULL DEFAULT 0,
  reason        TEXT,
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS imports_company_created_idx
  ON imports (company_id, created_at DESC, id);

CREATE TABLE IF NOT EXISTS import_rows (
  import_id     TEXT NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
  row_number    INTEGER NOT NULL,
  status        TEXT NOT NULL CHECK (status IN ('done', 'failed')),
  reason        TEXT,
  PRIMARY KEY (import_id, row_number)
);

CREATE TABLE IF NOT EXISTS reports (
  run_id        TEXT PRIMARY KEY,
  company_id    TEXT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  user_id       TEXT NOT NULL,
  status        TEXT NOT NULL CHECK (status IN ('working', 'input_required', 'completed', 'failed', 'cancelled')),
  step          TEXT,
  summary_json  TEXT,
  error         TEXT,
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reports_company_created_idx
  ON reports (company_id, created_at DESC, run_id);

CREATE TABLE IF NOT EXISTS events (
  id            TEXT PRIMARY KEY,
  company_id    TEXT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  type          TEXT NOT NULL,
  payload_json  TEXT NOT NULL,
  dedupe_key    TEXT,
  created_at    TEXT NOT NULL,
  UNIQUE (company_id, dedupe_key)
);
CREATE INDEX IF NOT EXISTS events_company_created_idx
  ON events (company_id, created_at DESC, id);

CREATE TABLE IF NOT EXISTS audit_log (
  id            TEXT PRIMARY KEY,
  company_id    TEXT NOT NULL,
  user_id       TEXT NOT NULL,
  tool          TEXT NOT NULL,
  ok            INTEGER NOT NULL,
  duration_ms   INTEGER NOT NULL,
  error_type    TEXT,
  created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_company_created_idx
  ON audit_log (company_id, created_at DESC);

CREATE TABLE IF NOT EXISTS plans (
  id            TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  monthly_limit INTEGER NOT NULL,
  price_cents   INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS checkout_sessions (
  id            TEXT PRIMARY KEY,
  company_id    TEXT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  stripe_session_id TEXT NOT NULL UNIQUE,
  plan_id       TEXT NOT NULL REFERENCES plans(id),
  status        TEXT NOT NULL DEFAULT 'open',
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stripe_events (
  id            TEXT PRIMARY KEY,
  applied_at    TEXT NOT NULL
);

INSERT OR IGNORE INTO plans (id, name, monthly_limit, price_cents) VALUES
  ('free', 'Free', 100, 0),
  ('pro', 'Pro', 2500, 4900),
  ('team', 'Team', 20000, 19900);
