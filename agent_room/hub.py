"""The hub: store, account locks, router, permission broker and the native-enforcement gate."""
import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
from collections import defaultdict
from pathlib import Path

from .sanitize import sanitize, scrub

log = logging.getLogger("agent_room")

PROVIDERS = ("claude", "codex", "antigravity")
MODES = ("read-only", "strict", "workspace")
ACTIVE = ("starting", "idle", "running")
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
ROOM_TOOLS = ("send_message", "read_messages", "share_reasoning")
MAX_TEXT = 20_000
REASONING_LIMITS = {"claim": 500, "why": 2000, "ask": 1000}
LIST_LIMIT, ITEM_LIMIT = 10, 1000
PEER_REASONING = 5
# Where providers keep credentials when a profile uses the default location.
DEFAULT_DIRS = {"claude": ["~/.claude", "~/.claude.json"], "codex": ["~/.codex"], "antigravity": ["~/.gemini"]}


class HubError(Exception):
    """A refusal to report to whoever asked: the human or an agent."""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA synchronous=NORMAL")
    files = sorted((Path(__file__).parent / "migrations").glob("*.sql"))
    version = db.execute("PRAGMA user_version").fetchone()[0]
    for n, f in enumerate(files[version:], version + 1):
        db.executescript(f"BEGIN;\n{f.read_text()}\nPRAGMA user_version={n};\nCOMMIT;")
    return db


def envelope(row) -> str:
    """Wrap a message so its sender cannot be forged by text inside it."""
    body = re.sub(r"(?i)<(/?)room-message", r"&lt;\1room-message", row["body"])
    sender = row["sender_name"] or row["sender_kind"]
    return (f'<room-message id="m_{row["id"]}" from="{sender}" role="{row["sender_kind"]}" '
            f'at="{row["created_at"]}">\n{body}\n</room-message>')


class Hub:
    def __init__(self, home: Path, adapter_factory):
        """`adapter_factory(hub, agent_row)` returns the adapter for a spawned agent."""
        self.home = Path(home).expanduser()
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = connect(self.home / "agent-room.db")
        self.adapter_factory = adapter_factory
        self.base_url = ""            # set by the server once it listens
        self.adapters = {}            # agent_id -> adapter, for started spawned agents
        self.tokens = {}              # sha256(per-launch token) -> agent_id
        self.live_secrets = set()     # per-launch tokens, scrubbed from anything stored
        self.pending = {}             # permission request id -> Future[(allowed, reason)]
        self.human_events = asyncio.Queue()  # ("message" | "permission" | "agent", id) for the UI
        self._locks = defaultdict(asyncio.Lock)
        self._bg = set()
        # V1 restart (§7): nothing is relaunched; an interrupted approval is not an approval.
        self.db.execute("UPDATE permission_requests SET status='expired', decided_by='builtin', reason='hub restarted', "
                        "decided_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE status='pending'")
        self.db.execute("UPDATE agents SET state='stopped', state_reason='hub restarted' "
                        f"WHERE kind='spawned' AND state IN {ACTIVE}")

    # ---- lookups -------------------------------------------------------------------------

    def agent(self, agent_id):
        row = self.db.execute(
            "SELECT a.*, p.provider, p.name AS profile_name FROM agents a JOIN profiles p ON p.id=a.profile_id "
            "WHERE a.id=?", (agent_id,)).fetchone()
        if not row:
            raise HubError(f"no agent {agent_id}")
        return row

    def _locked_profile_id(self, provider):
        row = self.db.execute("SELECT profile_id FROM provider_locks WHERE provider=?", (provider,)).fetchone()
        return row and row[0]

    def agent_for_token(self, token: str):
        """The agent a bearer token belongs to, or None. A binding whose lock has moved is void."""
        h = _hash(token)
        if h in self.tokens:
            a = self.agent(self.tokens[h])
        else:
            row = self.db.execute("SELECT id FROM agents WHERE kind='attached' AND attach_token_hash=?", (h,)).fetchone()
            if not row:
                return None
            a = self.agent(row[0])
        return a if a["profile_id"] == self._locked_profile_id(a["provider"]) else None

    # ---- profiles and the provider-level account lock (§6) -------------------------------

    def add_profile(self, provider, name, config_dir="", binary_path=""):
        if provider not in PROVIDERS or not NAME.fullmatch(name):
            raise HubError(f"bad profile {provider}/{name}")
        if provider == "antigravity" and self.db.execute(
                "SELECT 1 FROM profiles WHERE provider='antigravity'").fetchone():
            raise HubError("Antigravity supports one account per Mac; a second profile is refused")
        return self.db.execute("INSERT INTO profiles(provider, name, config_dir, binary_path) VALUES (?,?,?,?)",
                               (provider, name, config_dir, binary_path)).lastrowid

    def lock_provider(self, provider, profile_name):
        """Human action: authorize exactly one account for a provider."""
        prof = self.db.execute("SELECT id FROM profiles WHERE provider=? AND name=?", (provider, profile_name)).fetchone()
        if not prof:
            raise HubError(f"no profile {provider}/{profile_name}")
        running = self.db.execute(
            "SELECT COUNT(*) FROM agents a JOIN profiles p ON p.id=a.profile_id "
            f"WHERE p.provider=? AND a.state IN {ACTIVE}", (provider,)).fetchone()[0]
        if running:
            raise HubError(f"{running} {provider} agent(s) running; stop them before changing the account lock")
        self.db.execute("INSERT OR REPLACE INTO provider_locks(provider, profile_id) VALUES (?,?)", (provider, prof[0]))

    # ---- rooms and agents ----------------------------------------------------------------

    def create_room(self, name, project_path, auto_turn_budget=10):
        if not NAME.fullmatch(name):
            raise HubError(f"bad room name {name!r}")
        return self.db.execute("INSERT INTO rooms(name, project_path, auto_turn_budget, auto_turns_left) VALUES (?,?,?,?)",
                               (name, project_path, auto_turn_budget, auto_turn_budget)).lastrowid

    def create_agent(self, room_id, name, provider, profile_name, mode="strict", kind="spawned"):
        """Bind an agent to the provider's locked profile, named explicitly. Returns (id, attach token or None)."""
        if not NAME.fullmatch(name) or name in ("all", "human", "hub") or mode not in MODES:
            raise HubError(f"bad agent {name!r} / mode {mode!r}")
        prof = self.db.execute(
            "SELECT p.id FROM profiles p JOIN provider_locks l ON l.profile_id=p.id WHERE p.provider=? AND p.name=?",
            (provider, profile_name)).fetchone()
        if not prof:
            raise HubError(f"profile {provider}/{profile_name} is not the authorized account for {provider}")
        token = None
        if kind == "attached":
            if provider != "codex":
                raise HubError("only Codex Desktop sessions can attach in V1")
            token = secrets.token_urlsafe(32)
        elif kind != "spawned":
            raise HubError(f"bad kind {kind!r}")
        agent_id = self.db.execute(
            "INSERT INTO agents(room_id, profile_id, name, kind, permission_mode, attach_token_hash, state) "
            "VALUES (?,?,?,?,?,?,?)",
            (room_id, prof[0], name, kind, mode, token and _hash(token),
             "attached" if token else "stopped")).lastrowid
        return agent_id, token

    async def start_agent(self, agent_id):
        """Human action. Runs the agent only if its CLI reports the expected permission settings (§9)."""
        a = self.agent(agent_id)
        if a["kind"] != "spawned" or a["state"] in ACTIVE:
            raise HubError(f"agent {a['name']} cannot be started from state {a['state']}")
        if a["profile_id"] != self._locked_profile_id(a["provider"]):
            raise HubError(f"agent {a['name']} is bound to {a['provider']}/{a['profile_name']}, "
                           "which is no longer the authorized account; create a new agent")
        adapter = self.adapter_factory(self, a)
        token = secrets.token_urlsafe(32)
        self.live_secrets.add(token)
        self.tokens[_hash(token)] = agent_id  # CLIs open their MCP connection during startup
        self._set_state(agent_id, "starting")
        try:
            reported = await adapter.start(mode=a["permission_mode"], resume_id=a["provider_session_id"],
                                           token=token, base_url=self.base_url)
            expected = adapter.expected_config(a["permission_mode"])
        except Exception as e:
            await self._halt(adapter, agent_id, "stopped", f"start failed: {type(e).__name__}: {e}")
            raise HubError(f"agent {a['name']} failed to start") from e
        if reported != expected:
            reason = f"native permission enforcement not verified: expected {expected}, CLI reported {reported}"
            await self._halt(adapter, agent_id, "refused", reason)
            raise HubError(reason)
        self.adapters[agent_id] = adapter
        self._set_state(agent_id, "idle")
        await self._pump(agent_id)

    async def stop_agent(self, agent_id, state="stopped", reason="stopped by the human"):
        adapter = self.adapters.pop(agent_id, None)
        await self._halt(adapter, agent_id, state, reason)

    async def _halt(self, adapter, agent_id, state, reason):
        for h in [h for h, aid in self.tokens.items() if aid == agent_id]:
            del self.tokens[h]
        self.adapters.pop(agent_id, None)
        for rid, fut in list(self.pending.items()):
            if self.db.execute("SELECT agent_id FROM permission_requests WHERE id=?", (rid,)).fetchone()[0] == agent_id:
                self._resolve(rid, False, f"agent {state}: {reason}", "builtin")
        self._set_state(agent_id, state, reason)
        if state == "refused":
            self._system(self.agent(agent_id)["room_id"], f"{self.agent(agent_id)['name']} refused: {reason}")
        if adapter:
            try:
                await adapter.stop()
            except Exception:
                log.exception("adapter stop failed")

    def _set_state(self, agent_id, state, reason=None):
        self.db.execute("UPDATE agents SET state=?, state_reason=? WHERE id=?", (state, reason, agent_id))
        self.human_events.put_nowait(("agent", agent_id))

    # ---- adapter events --------------------------------------------------------------------

    async def emit(self, agent_id, event: dict):
        """Called by adapters. Every event is sanitized before it is stored or acted on."""
        clean = sanitize(event, self.live_secrets)
        if clean is None:
            return  # raw private reasoning: never stored
        self.db.execute("INSERT INTO events(agent_id, type, payload_json) VALUES (?,?,?)",
                        (agent_id, str(clean.get("type", "raw")), json.dumps(clean)))
        kind, live = clean.get("type"), agent_id in self.adapters
        if kind == "session":
            self.db.execute("UPDATE agents SET provider_session_id=? WHERE id=?", (clean["session_id"], agent_id))
        elif kind == "state" and live and clean.get("state") in ("idle", "running"):
            self._set_state(agent_id, clean["state"])
            if clean["state"] == "idle":
                await self._pump(agent_id)
        elif kind == "text" and clean.get("text"):
            self._insert_message(self.agent(agent_id)["room_id"], agent_id, "agent", "chat", None, clean["text"][:MAX_TEXT])
        elif kind == "reasoning" and clean.get("text"):
            self._insert_message(self.agent(agent_id)["room_id"], agent_id, "agent", "reasoning", "provider",
                                 json.dumps({"summary": clean["text"][:2000]}))
        elif kind == "violation" and live:
            self._background(self.stop_agent(agent_id, "refused", f"unsupervised action: {clean.get('detail', '')}"))
        elif kind == "exit" and live:
            self._background(self.stop_agent(agent_id, "stopped", f"CLI exited: {clean.get('detail', '')}"))

    def _background(self, coro):
        task = asyncio.create_task(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    # ---- messages and routing (§4) -----------------------------------------------------------

    def _insert_message(self, room_id, sender_id, sender_kind, kind, source, body):
        mid = self.db.execute(
            "INSERT INTO messages(room_id, sender_agent_id, sender_kind, kind, source, body) VALUES (?,?,?,?,?,?)",
            (room_id, sender_id, sender_kind, kind, source, scrub(body, self.live_secrets))).lastrowid
        self.human_events.put_nowait(("message", mid))
        return mid

    def _system(self, room_id, text):
        return self._insert_message(room_id, None, "hub", "system", None, text)

    async def post(self, room_id, sender_id, to, text):
        """Send a chat message. sender_id None means the human. `to`: agent names, "all", "human"."""
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            raise HubError(f"message text must be 1..{MAX_TEXT} characters")
        if isinstance(to, str):
            to = [to]
        peers = {r["name"]: r["id"] for r in self.db.execute(
            "SELECT id, name FROM agents WHERE room_id=? AND id IS NOT ?", (room_id, sender_id))}
        unknown = set(to) - set(peers) - {"all", "human"}
        if unknown or not to:
            raise HubError(f"unknown recipient(s): {sorted(unknown) or '(none)'}; members: {sorted(peers)}")
        targets = list(peers.values()) if "all" in to else [peers[n] for n in to if n in peers]
        mid = self._insert_message(room_id, sender_id, "agent" if sender_id else "human", "chat", None, text)
        self.db.executemany("INSERT INTO deliveries(message_id, agent_id) VALUES (?,?)", [(mid, t) for t in targets])
        if sender_id is None:  # a human message resets the loop guard
            self.db.execute("UPDATE rooms SET auto_turns_left=auto_turn_budget, paused=0 WHERE id=?", (room_id,))
        for t in targets:
            await self._pump(t)
        return mid

    def _queued(self, agent_id):
        return self.db.execute(
            "SELECT m.*, s.name AS sender_name FROM deliveries d JOIN messages m ON m.id=d.message_id "
            "LEFT JOIN agents s ON s.id=m.sender_agent_id WHERE d.agent_id=? AND d.state='queued' ORDER BY m.id",
            (agent_id,)).fetchall()

    def _mark_delivered(self, agent_id, rows):
        self.db.executemany(
            "UPDATE deliveries SET state='delivered', delivered_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
            "WHERE message_id=? AND agent_id=?", [(r["id"], agent_id) for r in rows])

    async def resume_room(self, room_id):
        """Human action: continue a room the loop guard paused."""
        self.db.execute("UPDATE rooms SET auto_turns_left=auto_turn_budget, paused=0 WHERE id=?", (room_id,))
        for (aid,) in self.db.execute("SELECT id FROM agents WHERE room_id=?", (room_id,)).fetchall():
            await self._pump(aid)

    async def _pump(self, agent_id):
        """Deliver an agent's inbox: a new turn when idle; only human messages steer a running turn."""
        async with self._locks[agent_id]:
            adapter = self.adapters.get(agent_id)
            a = self.agent(agent_id)
            if not adapter or a["state"] not in ("idle", "running"):
                return  # attached and stopped agents are never pushed to
            rows = self._queued(agent_id)
            steer = a["state"] == "running"
            if steer:
                rows = [r for r in rows if r["sender_kind"] == "human"]
            if not rows:
                return
            if not steer and any(r["sender_kind"] == "agent" for r in rows):
                room = self.db.execute("SELECT * FROM rooms WHERE id=?", (a["room_id"],)).fetchone()
                if room["paused"]:
                    return
                if room["auto_turns_left"] <= 0:
                    self.db.execute("UPDATE rooms SET paused=1 WHERE id=?", (room["id"],))
                    self._system(room["id"], "Paused: agents used the turn budget without a human message. "
                                             "Send a message or resume the room to continue.")
                    return
                self.db.execute("UPDATE rooms SET auto_turns_left=auto_turns_left-1 WHERE id=?", (room["id"],))
            if not steer:
                self._set_state(agent_id, "running")
            try:
                await adapter.send("\n\n".join(envelope(r) for r in rows), steer=steer)
            except Exception:
                log.exception("delivery to agent %s failed; messages stay queued", agent_id)
                if not steer:
                    self._set_state(agent_id, "idle")
                return
            self._mark_delivered(agent_id, rows)

    # ---- room tools (called by the MCP server for an authenticated agent) ---------------------

    def read_messages(self, agent_id, include_reasoning=False):
        a = self.agent(agent_id)
        rows = self._queued(agent_id)
        self._mark_delivered(agent_id, rows)
        out = {
            "members": [dict(r) for r in self.db.execute(
                "SELECT a.name, p.provider, a.kind, a.state FROM agents a JOIN profiles p ON p.id=a.profile_id "
                "WHERE a.room_id=? ORDER BY a.id", (a["room_id"],))],
            "messages": [{"id": r["id"], "from": r["sender_name"] or r["sender_kind"], "role": r["sender_kind"],
                          "text": r["body"], "at": r["created_at"]} for r in rows],
        }
        if include_reasoning:
            out["reasoning"] = {}
            for peer in self.db.execute("SELECT id, name FROM agents WHERE room_id=? AND id!=?", (a["room_id"], agent_id)):
                recent = self.db.execute(
                    "SELECT source, body, created_at FROM messages WHERE sender_agent_id=? AND kind='reasoning' "
                    "ORDER BY id DESC LIMIT ?", (peer["id"], PEER_REASONING)).fetchall()
                out["reasoning"][peer["name"]] = [
                    {"source": r["source"], "at": r["created_at"], **json.loads(r["body"])} for r in reversed(recent)]
        return out

    def share_reasoning(self, agent_id, claim, why, evidence=None, assumptions=None, ask=None):
        """Store one structured reasoning record (§5)."""
        record = {"claim": claim, "why": why, "evidence": evidence or [], "assumptions": assumptions or []}
        if ask:
            record["ask"] = ask
        for field, limit in REASONING_LIMITS.items():
            value = record.get(field)
            if field in ("claim", "why") and not (isinstance(value, str) and value.strip()):
                raise HubError(f"`{field}` is required")
            if value is not None and (not isinstance(value, str) or len(value) > limit):
                raise HubError(f"`{field}` must be text of at most {limit} characters")
        for field in ("evidence", "assumptions"):
            items = record[field]
            if not isinstance(items, list) or len(items) > LIST_LIMIT or not all(
                    isinstance(i, str) and 0 < len(i) <= ITEM_LIMIT for i in items):
                raise HubError(f"`{field}` must be at most {LIST_LIMIT} items of 1..{ITEM_LIMIT} characters")
        return self._insert_message(self.agent(agent_id)["room_id"], agent_id, "agent", "reasoning", "self",
                                    json.dumps(record))

    # ---- permission broker (§9) -----------------------------------------------------------

    def _protected_paths(self):
        dirs = [str(self.home), "~/.agent-room", *[d for ds in DEFAULT_DIRS.values() for d in ds],
                *[r[0] for r in self.db.execute("SELECT config_dir FROM profiles WHERE config_dir != ''")]]
        return {d for d in dirs} | {os.path.expanduser(d) for d in dirs}

    def _decide_by_rule(self, a, tool, subject, input_text):
        """(allowed, reason, decided_by), or None when the human must decide."""
        if tool in {f"mcp__room__{t}" for t in ROOM_TOOLS}:
            return True, "room tool", "builtin"
        # shortcut: substring match on the serialized input; a path built at run time is not caught.
        if any(p in input_text for p in self._protected_paths()):
            return False, "touches Agent Room or provider credential storage", "builtin"
        rule = self.db.execute(
            "SELECT id, decision FROM permission_rules WHERE tool=? AND subject=? AND (scope='global' "
            "OR (scope='room' AND scope_id=?) OR (scope='agent' AND scope_id=?)) "
            "ORDER BY decision='deny' DESC LIMIT 1", (tool, subject, a["room_id"], a["id"])).fetchone()
        if rule:
            return rule["decision"] == "allow", "remembered rule", f"rule:{rule['id']}"
        return None

    async def request_permission(self, agent_id, tool, tool_input) -> tuple[bool, str]:
        """Block until the request is decided. Any failure is a deny."""
        rid = None
        try:
            a = self.agent(agent_id)
            clean = sanitize(tool_input, self.live_secrets)
            if not isinstance(tool, str) or not isinstance(clean, dict):
                return False, "denied: request could not be parsed"
            value = next((clean[k] for k in ("command", "file_path", "path") if isinstance(clean.get(k), str)), None)
            subject = value or json.dumps(clean, sort_keys=True)
            rid = self.db.execute("INSERT INTO permission_requests(agent_id, tool, subject, input_json) VALUES (?,?,?,?)",
                                  (agent_id, tool, subject, json.dumps(clean))).lastrowid
            ruled = self._decide_by_rule(a, tool, subject, json.dumps(tool_input))
            if ruled:
                allowed, reason, by = ruled
                self._record(rid, allowed, reason, by)
                return allowed, reason
            fut = asyncio.get_running_loop().create_future()
            self.pending[rid] = fut
            self.human_events.put_nowait(("permission", rid))
            return await fut
        except Exception:
            log.exception("permission broker error; denying")
            if rid and rid in self.pending:
                self._resolve(rid, False, "broker error", "builtin")
            return False, "denied: broker error"
        finally:
            if rid is not None and self.pending.pop(rid, None) is not None:
                self._record(rid, False, "request abandoned", "builtin", status="expired")

    def _record(self, rid, allowed, reason, by, status=None):
        self.db.execute(
            "UPDATE permission_requests SET status=?, decided_by=?, reason=?, "
            "decided_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=? AND status='pending'",
            (status or ("allowed" if allowed else "denied"), by, reason, rid))

    def _resolve(self, rid, allowed, reason, by):
        fut = self.pending.pop(rid, None)
        self._record(rid, allowed, reason, by)
        if fut and not fut.done():
            fut.set_result((allowed, reason))

    def decide(self, rid, allow: bool, remember=None, note=""):
        """Human action. `remember`: None, "agent", "room" or "global" for an exact-subject rule."""
        if rid not in self.pending:
            raise HubError(f"no pending request {rid}")
        req = self.db.execute("SELECT r.*, a.room_id FROM permission_requests r JOIN agents a ON a.id=r.agent_id "
                              "WHERE r.id=?", (rid,)).fetchone()
        if remember:
            scope_id = {"agent": req["agent_id"], "room": req["room_id"], "global": None}[remember]
            self.db.execute("INSERT INTO permission_rules(scope, scope_id, tool, subject, decision) VALUES (?,?,?,?,?)",
                            (remember, scope_id, req["tool"], req["subject"], "allow" if allow else "deny"))
        self._resolve(rid, allow, note or ("allowed by the human" if allow else "denied by the human"), "human")

    def add_rule(self, scope, scope_id, tool, subject, decision):
        """Human action: an exact-match rule (§9)."""
        self.db.execute("INSERT INTO permission_rules(scope, scope_id, tool, subject, decision) VALUES (?,?,?,?,?)",
                        (scope, scope_id, tool, scrub(subject, self.live_secrets), decision))

    async def close(self):
        for rid in list(self.pending):
            self._resolve(rid, False, "hub shutting down", "builtin")
        for agent_id in list(self.adapters):
            await self.stop_agent(agent_id, reason="hub shutting down")
        self.db.close()
