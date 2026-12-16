CREATE TABLE profiles(
  id INTEGER PRIMARY KEY,
  provider TEXT NOT NULL CHECK (provider IN ('claude', 'codex', 'antigravity')),
  name TEXT NOT NULL,
  config_dir TEXT NOT NULL DEFAULT '',      -- '' = the provider's default location
  binary_path TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  UNIQUE (provider, name)
);
-- The one account the human has authorized per provider (ARCHITECTURE §6).
CREATE TABLE provider_locks(
  provider TEXT PRIMARY KEY,
  profile_id INTEGER NOT NULL REFERENCES profiles(id),
  locked_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE rooms(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  project_path TEXT NOT NULL,
  auto_turn_budget INTEGER NOT NULL DEFAULT 10,
  auto_turns_left INTEGER NOT NULL DEFAULT 10,
  paused INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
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
  state TEXT NOT NULL,                      -- stopped | starting | idle | running | refused | attached
  state_reason TEXT,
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
CREATE INDEX deliveries_queued ON deliveries(agent_id) WHERE state = 'queued';
