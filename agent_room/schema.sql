-- Agent Room V1: the one schema this version of the hub opens (ARCHITECTURE §7).
-- There are no migrations. The hub creates this schema in an empty database and refuses, without
-- changing it, any database whose schema is not exactly this text. Changing this file therefore
-- means changing the number at its end.
CREATE TABLE profiles(
  id INTEGER PRIMARY KEY,
  provider TEXT NOT NULL CHECK (provider IN ('claude', 'codex', 'antigravity')),
  name TEXT NOT NULL,
  config_dir TEXT NOT NULL DEFAULT '',      -- '' = the provider's default location; else absolute
  binary_path TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  UNIQUE (provider, name)
);
-- The one account the human has authorized per provider (§6).
CREATE TABLE provider_locks(
  provider TEXT PRIMARY KEY,
  profile_id INTEGER NOT NULL REFERENCES profiles(id),
  locked_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE rooms(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  project_path TEXT NOT NULL,
  repository INTEGER NOT NULL DEFAULT 0 CHECK (repository IN (0, 1)),  -- it had a .git when the room was made (§11)
  setup_command TEXT NOT NULL DEFAULT '',   -- set by the human only; what a verification runs (§10.1)
  test_command TEXT NOT NULL DEFAULT '',
  auto_turn_budget INTEGER NOT NULL DEFAULT 10,
  auto_turns_left INTEGER NOT NULL DEFAULT 10,
  paused INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  -- The loop guard (§4): a whole budget from 1 to 1000, a credit within it, and none left while paused.
  CHECK (typeof(auto_turn_budget) = 'integer' AND auto_turn_budget BETWEEN 1 AND 1000),
  CHECK (typeof(auto_turns_left) = 'integer' AND auto_turns_left BETWEEN 0 AND auto_turn_budget),
  CHECK (paused IN (0, 1) AND NOT (paused = 1 AND auto_turns_left > 0))
);
CREATE TABLE agents(
  id INTEGER PRIMARY KEY,
  room_id INTEGER NOT NULL REFERENCES rooms(id),
  profile_id INTEGER NOT NULL REFERENCES profiles(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('spawned', 'attached')),
  permission_mode TEXT NOT NULL CHECK (permission_mode IN ('read-only', 'strict', 'workspace')),
  attach_token_hash TEXT UNIQUE,            -- attached only; SHA-256, never the token
  provider_session_id TEXT,
  worktree_path TEXT,                       -- both NULL until its worktree has been made, at its first start (§11)
  branch TEXT,
  state TEXT NOT NULL,                      -- stopped | starting | idle | running | stopping | refused | attached
  state_reason TEXT,
  -- 0 from a launch's start until its exit is confirmed: the account reservation (§6)
  exit_confirmed INTEGER NOT NULL DEFAULT 1 CHECK (exit_confirmed IN (0, 1)),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  UNIQUE (room_id, name)
);
CREATE TABLE messages(
  id INTEGER PRIMARY KEY,
  room_id INTEGER NOT NULL REFERENCES rooms(id),
  sender_agent_id INTEGER REFERENCES agents(id),
  sender_kind TEXT NOT NULL CHECK (sender_kind IN ('human', 'agent', 'hub')),
  kind TEXT NOT NULL CHECK (kind IN ('chat', 'reasoning', 'test', 'system')),
  source TEXT CHECK (source IN ('self', 'provider')),
  body TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE deliveries(
  message_id INTEGER NOT NULL REFERENCES messages(id),
  agent_id INTEGER NOT NULL REFERENCES agents(id),
  state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'delivered')),
  delivered_at TEXT,
  PRIMARY KEY (message_id, agent_id)
);
CREATE TABLE permission_requests(
  id INTEGER PRIMARY KEY,
  agent_id INTEGER NOT NULL REFERENCES agents(id),
  tool TEXT NOT NULL,
  subject TEXT NOT NULL,
  input_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'allowed', 'denied', 'expired')),
  decided_by TEXT,                          -- human | rule:<id> | builtin
  reason TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  decided_at TEXT
);
CREATE TABLE permission_rules(
  id INTEGER PRIMARY KEY,
  scope TEXT NOT NULL CHECK (scope IN ('global', 'room', 'agent')),
  scope_id INTEGER,
  tool TEXT NOT NULL,
  subject TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('allow', 'deny')),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE events(
  id INTEGER PRIMARY KEY,
  agent_id INTEGER NOT NULL REFERENCES agents(id),
  type TEXT NOT NULL,
  payload_json TEXT NOT NULL,               -- sanitized (agent_room/sanitize.py)
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
-- What the hub's own verifier did (§10.1). Nothing else writes here.
CREATE TABLE test_runs(
  id INTEGER PRIMARY KEY,
  room_id INTEGER NOT NULL REFERENCES rooms(id),
  requested_by_agent_id INTEGER REFERENCES agents(id),  -- NULL: the human
  commit_sha TEXT NOT NULL,
  setup_command TEXT NOT NULL,
  command TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('waiting', 'queued', 'running', 'passed', 'failed', 'timed out', 'error',
                                       'denied', 'cancelled', 'interrupted')),
  reason TEXT,
  exit_code INTEGER,
  duration_ms INTEGER,
  output_tail TEXT,
  message_id INTEGER REFERENCES messages(id),  -- the message that reported it
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  started_at TEXT,
  CHECK ((state = 'passed') = (exit_code IS 0))
);
CREATE UNIQUE INDEX test_runs_unfinished ON test_runs(requested_by_agent_id) WHERE state IN ('waiting', 'queued', 'running');
CREATE INDEX deliveries_queued ON deliveries(agent_id) WHERE state = 'queued';
CREATE INDEX permission_requests_pending ON permission_requests(id) WHERE status = 'pending';
-- 1 to 3 were the experimental schemas and 4 was M1 to M3's; none of them is opened.
PRAGMA user_version = 5;
