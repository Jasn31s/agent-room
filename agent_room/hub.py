"""The hub: store, account locks, launches, router and permission broker (ARCHITECTURE §4-§9)."""
import asyncio
import fcntl
import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
import unicodedata
from collections import defaultdict
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from .sanitize import REDACTED, TOKEN_PREFIX, persistable, sanitize, scrub

log = logging.getLogger("agent_room")

PROVIDERS = ("claude", "codex", "antigravity")
MODES = ("read-only", "strict", "workspace")
ACTIVE = ("starting", "idle", "running", "stopping")
SCOPES = ("global", "room", "agent")
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
TOOL_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,127}")
ROOM_TOOLS = ("send_message", "read_messages", "share_reasoning")
DB_NAME = "agent-room.db"
MAX_TEXT = 20_000
MAX_BUDGET = 1000
NOTE_LIMIT = 500
STOP_TIMEOUT = 10  # seconds close() waits for adapters to confirm they stopped
REASONING_LIMITS = {"claim": 500, "why": 2000, "ask": 1000}
LIST_LIMIT, ITEM_LIMIT = 10, 1000
PEER_REASONING = 5
PEER_REASONING_CHARS = 2000
CUT = " …[cut]"
# Where providers keep credentials when a profile uses the default location.
DEFAULT_DIRS = {"claude": ["~/.claude", "~/.claude.json"], "codex": ["~/.codex"], "antigravity": ["~/.gemini"]}
# Normalized action types (§9): tool name -> (type, field that holds the subject; None = the whole input).
# The gate and the adapters present native requests under these names. A tool that is not listed here and
# is not an MCP tool cannot be classified, so it is denied rather than queued. Add one with a test.
ACTIONS = {
    "Bash": ("command", "command"),                    # Claude Code
    "Edit": ("file_change", "file_path"),
    "Write": ("file_change", "file_path"),
    "NotebookEdit": ("file_change", "notebook_path"),
    "Read": ("file_read", "file_path"),
    "Glob": ("file_read", None),
    "Grep": ("file_read", None),
    "WebFetch": ("network", "url"),
    "WebSearch": ("network", "query"),
    "commandExecution": ("command", "command"),        # Codex
    "fileChange": ("file_change", "path"),
}
COMMAND_LABELS = ("description", "timeout")  # Bash fields that describe or bound a command without changing it


class HubError(Exception):
    """A refusal to report to whoever asked: the human or an agent. Its text never carries a credential."""

    def __init__(self, message):
        super().__init__(scrub(str(message)))


class Launch:
    """One start of one spawned agent.

    It owns the adapter from before the first await until the adapter confirms it has stopped.
    While a launch exists, its provider account stays reserved (§6, §9).
    """

    def __init__(self, agent_id, adapter, token):
        self.agent_id, self.adapter, self.token_hash = agent_id, adapter, _hash(token)
        self.verified = False   # the CLI reported exactly the expected permission settings
        self.halted = False     # fenced: no token, no deliveries, no approvals, its events are ignored
        self.final = self.reason = None  # the state to record once exit is confirmed
        self.starter = None     # task running adapter.start()
        self.ending = None      # task confirming exit; None again after a failed stop so it can be retried
        self.requests = set()   # ids of its pending permission requests


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def _norm(text: str) -> str:
    """One spelling for path comparison: macOS file names ignore case and Unicode composition."""
    return unicodedata.normalize("NFC", text).casefold()


def _strings(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from _strings(k)
            yield from _strings(v)
    elif isinstance(o, (list, tuple)):
        for v in o:
            yield from _strings(v)
    elif isinstance(o, str):
        yield o


def _action(tool):
    """(type, subject field) for a tool name, or None when it cannot be classified (§9)."""
    if not isinstance(tool, str) or not TOOL_NAME.fullmatch(tool):
        return None
    return ("mcp_tool", None) if tool.startswith("mcp__") else ACTIONS.get(tool)


def _subject(action, field, clean):
    """The text a remembered rule must equal: what identifies the action, after redaction (§9)."""
    if field is None:
        return json.dumps(clean, sort_keys=True)
    if action == "command":  # a sandbox override or extra network hosts make it a different action
        extras = {k: v for k, v in clean.items()
                  if k != field and k not in COMMAND_LABELS and v is not False and v is not None}
        if extras:
            return json.dumps({field: clean[field], **extras}, sort_keys=True)
    return clean[field]


def _typed(config):
    return {k: (type(v).__name__, v) for k, v in config.items()}


def _config_problem(expected, reported):
    """Why a launch's reported permission settings cannot be accepted, or None (§9).

    The details name expected fields only, so nothing a CLI reports is echoed unexamined.
    """
    checkable = (isinstance(expected, dict) and len(expected) > 1
                 and isinstance(expected.get("version"), str) and expected["version"]
                 and all(isinstance(k, str) and type(v) in (str, bool, int) and v != "" for k, v in expected.items()))
    if not checkable:  # an adapter that declares nothing to check must not verify anything
        return "the adapter declared no checkable settings"
    if not isinstance(reported, dict):
        return "the CLI reported no settings"
    wanted = sorted(expected)
    expected, reported = _typed(expected), _typed(reported)
    if reported != expected:
        differing = [k for k in wanted if reported.get(k) != expected[k]]
        extra = len(reported.keys() - expected.keys())
        return ("mismatch in " + ", ".join(differing) if differing else "unexpected settings") + (
            f" (+{extra} unexpected field(s))" if extra and differing else "")
    return None


def _bounded(record):
    """A peer's view of one reasoning record: at most PEER_REASONING_CHARS of content, cut visibly (§5)."""
    texts = [record[k] for k in ("claim", "why", "ask") if k in record] + record["evidence"] + record["assumptions"]

    def size(cap):
        return sum(len(t) if len(t) <= cap else cap + len(CUT) for t in texts)

    if size(PEER_REASONING_CHARS) <= PEER_REASONING_CHARS:
        return record
    cap = max(c for c in range(PEER_REASONING_CHARS) if size(c) <= PEER_REASONING_CHARS)

    def cut(t):
        return t if len(t) <= cap else t[:cap] + CUT

    out = {k: cut(v) if isinstance(v, str) else [cut(i) for i in v] for k, v in record.items()}
    return {**out, "truncated": True}


def _private_home(home: Path):
    """Create the data directory, or accept an existing one only if it can safely be made private (§7)."""
    if not home.exists():
        home.mkdir(mode=0o700, parents=True)
    info = home.stat()
    if not home.is_dir() or info.st_uid != os.geteuid():
        raise HubError(f"{home} is not a directory owned by this user")
    if info.st_mode & 0o077:
        if any(home.iterdir()) and not (home / DB_NAME).exists():
            raise HubError(f"{home} is open to other users and is not an Agent Room directory")
        home.chmod(0o700)
    for name in (DB_NAME, "hub.lock"):  # created private; SQLite gives -wal and -shm the database's mode
        os.close(os.open(home / name, os.O_RDWR | os.O_CREAT, 0o600))
        os.chmod(home / name, 0o600)


def _own(home: Path) -> int:
    """Take the home's exclusive lock, held until close() or process death.

    A second hub would treat the first as crashed and reset its live state (§7).
    """
    fd = os.open(home / "hub.lock", os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise HubError(f"another Agent Room hub already owns {home}") from None
    return fd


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
        self.home = Path(os.path.abspath(os.path.expanduser(home)))  # absolute: it is matched as text (§9)
        _private_home(self.home)
        self._lock_fd = _own(self.home)
        try:
            self.db = connect(self.home / DB_NAME)
            # V1 restart (§7): nothing is relaunched; an interrupted approval is not an approval.
            with self._tx():
                self.db.execute(
                    "UPDATE permission_requests SET status='expired', decided_by='builtin', reason='hub restarted', "
                    "decided_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE status='pending'")
                self.db.execute("UPDATE agents SET state='stopped', state_reason='hub restarted' "
                                f"WHERE kind='spawned' AND state IN {ACTIVE}")
        except BaseException:
            os.close(self._lock_fd)
            raise
        self.adapter_factory = adapter_factory
        self.base_url = ""            # set by the server once it listens
        self.closing = False
        self._closed = None           # the one task that performs close()
        self.launches = {}            # agent_id -> Launch, from before its first await until exit is confirmed
        self.adapters = {}            # agent_id -> adapter, for verified launches that may receive turns
        self.tokens = {}              # sha256(launch token) -> agent_id, for launches that are not fenced
        self.pending = {}             # permission request id -> Future[(allowed, reason)]
        self._bg = set()              # tasks the hub owns: deliveries and exit confirmations
        self._delivering = {}         # agent_id -> "look again" flag of its one delivery task
        self._resets = defaultdict(int)  # room_id -> number of human budget resets, to void stale refunds

    @contextmanager
    def _tx(self):
        """One short transaction. Never held across an await."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def _open(self):
        if self.closing:
            raise HubError("the hub is shutting down")

    def _background(self, coro):
        task = asyncio.create_task(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)
        return task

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

    def agent_for_token(self, token):
        """Whose connection a bearer token is, or None. Running a tool also needs `caller()`.

        A fenced launch has no token, and a binding whose provider lock has moved is void.
        """
        if self.closing or not isinstance(token, str):
            return None
        h = _hash(token)
        agent_id = self.tokens.get(h)
        if agent_id is None:
            row = self.db.execute(
                "SELECT id FROM agents WHERE kind='attached' AND state='attached' AND attach_token_hash=?",
                (h,)).fetchone()
            if not row:
                return None
            agent_id = row[0]
        a = self.agent(agent_id)
        return a if a["profile_id"] == self._locked_profile_id(a["provider"]) else None

    def caller(self, token):
        """The agent allowed to run a room tool with this token (§8, §9).

        An attached session, or a spawned agent whose launch has been verified. A launch that is
        still starting may connect and list tools, but may not use them.
        """
        a = self.agent_for_token(token)
        if a is None:
            raise HubError("not authorized")
        launch = self.launches.get(a["id"])
        if a["kind"] == "spawned" and not (launch and launch.verified and not launch.halted):
            raise HubError("not authorized: this launch has not been verified yet (still starting)")
        return a

    # ---- profiles and the provider-level account lock (§6) -------------------------------

    def add_profile(self, provider, name, config_dir="", binary_path=""):
        if provider not in PROVIDERS or not isinstance(name, str) or not NAME.fullmatch(name):
            raise HubError(f"bad profile {provider}/{name}")
        if provider == "antigravity" and self.db.execute(
                "SELECT 1 FROM profiles WHERE provider='antigravity'").fetchone():
            raise HubError("Antigravity supports one account per Mac; a second profile is refused")
        if config_dir:  # absolute, because requests are compared with it as text (§9)
            config_dir = os.path.abspath(os.path.expanduser(config_dir))
        return self.db.execute("INSERT INTO profiles(provider, name, config_dir, binary_path) VALUES (?,?,?,?)",
                               (provider, name, config_dir, binary_path)).lastrowid

    def lock_provider(self, provider, profile_name):
        """Human action: authorize exactly one account for a provider."""
        self._open()
        prof = self.db.execute("SELECT id FROM profiles WHERE provider=? AND name=?", (provider, profile_name)).fetchone()
        if not prof:
            raise HubError(f"no profile {provider}/{profile_name}")
        # A launch reserves its account until the adapter confirms it has stopped, so two accounts of
        # one provider never run at once, even while a stop is slow or has failed.
        running = sorted(a["name"] for a in map(self.agent, self.launches) if a["provider"] == provider)
        if running:
            raise HubError(f"{provider} agent(s) {', '.join(running)} have not been confirmed stopped; "
                           "the account lock cannot change until they are")
        self.db.execute("INSERT OR REPLACE INTO provider_locks(provider, profile_id) VALUES (?,?)", (provider, prof[0]))

    # ---- rooms and agents ----------------------------------------------------------------

    def create_room(self, name, project_path, auto_turn_budget=10):
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise HubError(f"bad room name {name!r}")
        if type(auto_turn_budget) is not int or not 1 <= auto_turn_budget <= MAX_BUDGET:
            raise HubError(f"auto_turn_budget must be a whole number from 1 to {MAX_BUDGET}")
        return self.db.execute("INSERT INTO rooms(name, project_path, auto_turn_budget, auto_turns_left) VALUES (?,?,?,?)",
                               (name, project_path, auto_turn_budget, auto_turn_budget)).lastrowid

    def create_agent(self, room_id, name, provider, profile_name, mode="strict", kind="spawned"):
        """Bind an agent to the provider's locked profile, named explicitly. Returns (id, attach token or None)."""
        if (not isinstance(name, str) or not NAME.fullmatch(name) or name in ("all", "human", "hub")
                or mode not in MODES or kind not in ("spawned", "attached")):
            raise HubError(f"bad agent {name!r} / mode {mode!r} / kind {kind!r}")
        prof = self.db.execute(
            "SELECT p.id FROM profiles p JOIN provider_locks l ON l.profile_id=p.id WHERE p.provider=? AND p.name=?",
            (provider, profile_name)).fetchone()
        if not prof:
            raise HubError(f"profile {provider}/{profile_name} is not the authorized account for {provider}")
        if kind == "attached" and provider != "codex":
            raise HubError("only Codex Desktop sessions can attach in V1")
        agent_id = self.db.execute(
            "INSERT INTO agents(room_id, profile_id, name, kind, permission_mode, state) VALUES (?,?,?,?,?,'stopped')",
            (room_id, prof[0], name, kind, mode)).lastrowid
        return agent_id, (self.issue_attach_token(agent_id) if kind == "attached" else None)

    def issue_attach_token(self, agent_id):
        """Human action: give an attached agent a new token. Any earlier one stops working. Shown once."""
        if self.agent(agent_id)["kind"] != "attached":
            raise HubError("only attached agents have attach tokens")
        token = _new_token()
        self.db.execute("UPDATE agents SET attach_token_hash=?, state='attached', state_reason=NULL WHERE id=?",
                        (_hash(token), agent_id))
        return token

    def revoke_attach_token(self, agent_id):
        """Human action: cut an attached session off."""
        if self.agent(agent_id)["kind"] != "attached":
            raise HubError("only attached agents have attach tokens")
        self.db.execute("UPDATE agents SET attach_token_hash=NULL, state='stopped', "
                        "state_reason='attach token revoked by the human' WHERE id=?", (agent_id,))

    # ---- launches: start, verify, fence, stop (§9) -----------------------------------------

    async def start_agent(self, agent_id):
        """Human action. Runs the agent only if its CLI reports the expected permission settings."""
        self._open()
        a = self.agent(agent_id)
        if a["kind"] != "spawned" or a["state"] in ACTIVE or agent_id in self.launches:
            raise HubError(f"agent {a['name']} cannot be started from state {a['state']}"
                           + (" (its last stop is unconfirmed)" if agent_id in self.launches else ""))
        if a["profile_id"] != self._locked_profile_id(a["provider"]):
            raise HubError(f"agent {a['name']} is bound to {a['provider']}/{a['profile_name']}, "
                           "which is no longer the authorized account; create a new agent")
        token = _new_token()
        launch = Launch(agent_id, self.adapter_factory(self, a), token)
        self.launches[agent_id] = launch            # owned before the first await
        self.tokens[launch.token_hash] = agent_id   # CLIs connect to MCP while starting; tools need caller()
        self._set_state(agent_id, "starting")
        launch.starter = asyncio.create_task(launch.adapter.start(
            mode=a["permission_mode"], resume_id=a["provider_session_id"], token=token, base_url=self.base_url,
            emit=partial(self.emit, agent_id, launch=launch)))
        halted = HubError(f"agent {a['name']} was halted while starting")
        try:
            reported = await launch.starter
            expected = launch.adapter.expected_config(a["permission_mode"])
        except asyncio.CancelledError:
            if not launch.halted:  # else a stop, refusal or shutdown cancelled the start and confirms the exit
                await asyncio.shield(self._end(launch, "stopped", "start cancelled"))
            if asyncio.current_task().cancelling():
                raise              # our caller was cancelled: cleaned up first, now let it propagate
            raise halted from None
        except Exception as e:
            if launch.halted:
                raise halted from None
            log.error("agent %s failed to start: %s", a["name"], scrub(repr(e)))
            await asyncio.shield(self._end(launch, "stopped", f"start failed ({type(e).__name__})"))
            raise HubError(f"agent {a['name']} failed to start ({type(e).__name__})") from None
        if launch.halted or self.launches.get(agent_id) is not launch:
            raise halted
        problem = _config_problem(expected, reported)
        if not problem and a["profile_id"] != self._locked_profile_id(a["provider"]):
            problem = "the account lock changed during startup"
        if problem:
            reason = "native permission enforcement not verified: " + problem
            await asyncio.shield(self._end(launch, "refused", reason))
            raise HubError(reason)
        launch.verified = True
        self.adapters[agent_id] = launch.adapter
        self._set_state(agent_id, "idle")
        await self._kick(agent_id)

    async def stop_agent(self, agent_id, reason="stopped by the human"):
        """Human action. Returns once the adapter has confirmed the stop; raises if it did not."""
        launch = self.launches.get(agent_id)
        if launch and not await asyncio.shield(self._end(launch, "stopped", reason)):
            raise HubError(f"agent {self.agent(agent_id)['name']} did not confirm it stopped; "
                           "its account stays reserved. Stop it again to retry.")

    def _end(self, launch, final, reason):
        """Fence a launch at once and return the one task that confirms its exit.

        Fencing is synchronous: when this returns the launch has no token, receives no deliveries,
        has no pending approvals and its events are ignored. Only the process cleanup is deferred.
        """
        if not launch.halted:
            launch.halted, launch.final, launch.reason = True, final, reason
            self.tokens.pop(launch.token_hash, None)
            if self.adapters.get(launch.agent_id) is launch.adapter:
                del self.adapters[launch.agent_id]
            for rid in list(launch.requests):
                self._settle(rid, False, f"agent {final}", "builtin")
            self._set_state(launch.agent_id, "refused" if final == "refused" else "stopping", reason)
            if final == "refused":
                a = self.agent(launch.agent_id)
                self._system(a["room_id"], f"{a['name']} refused: {reason}")
        if launch.ending is None:
            launch.ending = self._background(self._confirm_exit(launch))
        return launch.ending

    async def _confirm_exit(self, launch):
        """Stop a fenced launch's adapter. Only a confirmed stop releases the launch and its account."""
        if launch.starter and not launch.starter.done():
            launch.starter.cancel()
        await asyncio.gather(launch.starter, return_exceptions=True)
        try:
            await launch.adapter.stop()
        except Exception as e:
            log.error("agent %s did not stop (%s); its account stays reserved", launch.agent_id, scrub(repr(e)))
            launch.ending = None  # the handle is kept so the stop can be retried
            self._set_state(launch.agent_id, "refused" if launch.final == "refused" else "stopping",
                            f"{launch.reason}; stop failed ({type(e).__name__}), the process may still be running")
            return False
        if self.launches.get(launch.agent_id) is launch:
            del self.launches[launch.agent_id]
        self._set_state(launch.agent_id, launch.final, launch.reason)
        return True

    def _set_state(self, agent_id, state, reason=None):
        self.db.execute("UPDATE agents SET state=?, state_reason=? WHERE id=?", (state, reason, agent_id))

    # ---- adapter events --------------------------------------------------------------------

    async def emit(self, agent_id, event, launch=None):
        """Called by adapters, which pass the launch they belong to.

        An event is acted on only for the agent's current, unfenced launch, so a launch that outlives
        its stop cannot touch the next one. Only the allowlisted part of an event is stored (§7).
        """
        current = self.launches.get(agent_id)
        if self.closing or current is None or current.halted or launch not in (None, current):
            return
        clean = persistable(event)
        if clean is None:
            return
        self.db.execute("INSERT INTO events(agent_id, type, payload_json) VALUES (?,?,?)",
                        (agent_id, clean["type"], json.dumps(clean)))
        kind = clean["type"]
        if kind == "session":
            self.db.execute("UPDATE agents SET provider_session_id=? WHERE id=?", (clean["session_id"], agent_id))
        elif kind == "violation":
            self._end(current, "refused", ("unsupervised action: " + clean["detail"]).rstrip(": "))
        elif kind == "exit":
            self._end(current, "stopped", ("CLI exited: " + clean["detail"]).rstrip(": "))
        elif not current.verified:
            return  # an unverified launch has no effect on the room
        elif kind == "state":
            self._set_state(agent_id, clean["state"])
            if clean["state"] == "idle":
                await self._kick(agent_id)
        elif kind == "text":
            self._insert_message(self.agent(agent_id)["room_id"], agent_id, "agent", "chat", None, clean["text"])
        elif kind == "reasoning":
            self._insert_message(self.agent(agent_id)["room_id"], agent_id, "agent", "reasoning", "provider",
                                 json.dumps({"summary": clean["text"]}))

    # ---- messages and routing (§4) -----------------------------------------------------------

    def _insert_message(self, room_id, sender_id, sender_kind, kind, source, body):
        return self.db.execute(
            "INSERT INTO messages(room_id, sender_agent_id, sender_kind, kind, source, body) VALUES (?,?,?,?,?,?)",
            (room_id, sender_id, sender_kind, kind, source, scrub(body))).lastrowid

    def _system(self, room_id, text):
        return self._insert_message(room_id, None, "hub", "system", None, text)

    def _members(self, room_id):
        return [r[0] for r in self.db.execute("SELECT id FROM agents WHERE room_id=? ORDER BY id", (room_id,))]

    async def post(self, room_id, sender_id, to, text):
        """Send a chat message and return its id once it is stored.

        sender_id None means the human. `to`: agent names, "all", "human". Delivery runs in its own
        task per recipient, so a slow or failing recipient never holds the sender up (§4).
        """
        self._open()
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            raise HubError(f"message text must be 1..{MAX_TEXT} characters")
        to = [to] if isinstance(to, str) else to
        if not isinstance(to, (list, tuple)) or not to or not all(isinstance(n, str) for n in to):
            raise HubError("recipients must be agent names, \"all\" or \"human\"")
        if not self.db.execute("SELECT 1 FROM rooms WHERE id=?", (room_id,)).fetchone():
            raise HubError(f"no room {room_id}")
        if sender_id is not None and self.agent(sender_id)["room_id"] != room_id:
            raise HubError("the sender is not a member of that room")
        peers = {r["name"]: r["id"] for r in self.db.execute(
            "SELECT id, name FROM agents WHERE room_id=? AND id IS NOT ?", (room_id, sender_id))}
        unknown = set(to) - set(peers) - {"all", "human"}
        if unknown:
            raise HubError(f"unknown recipient(s): {sorted(unknown)}; members: {sorted(peers)}")
        targets = list(peers.values()) if "all" in to else list(dict.fromkeys(peers[n] for n in to if n in peers))
        with self._tx():  # the message, every delivery and the budget reset land together or not at all
            mid = self._insert_message(room_id, sender_id, "agent" if sender_id else "human", "chat", None, text)
            self.db.executemany("INSERT INTO deliveries(message_id, agent_id) VALUES (?,?)", [(mid, t) for t in targets])
            if sender_id is None:  # a human message resets the loop guard
                self.db.execute("UPDATE rooms SET auto_turns_left=auto_turn_budget, paused=0 WHERE id=?", (room_id,))
        if sender_id is None:
            self._resets[room_id] += 1
            targets = self._members(room_id)  # the reset also releases what the pause was holding
        await self._kick(*targets)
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
        self._open()
        self.db.execute("UPDATE rooms SET auto_turns_left=auto_turn_budget, paused=0 WHERE id=?", (room_id,))
        self._resets[room_id] += 1
        await self._kick(*self._members(room_id))

    def _release(self, room_id, rows):
        """The one pause policy, for push and pull alike (§4): which queued rows may be handed over now.

        Handing an agent messages written by other agents costs one turn credit. Without a credit
        the room pauses and those messages stay queued. Returns (rows, reservation to refund).
        """
        if not any(r["sender_kind"] == "agent" for r in rows):
            return rows, None
        if self.db.execute("UPDATE rooms SET auto_turns_left=auto_turns_left-1 "
                           "WHERE id=? AND paused=0 AND auto_turns_left>0", (room_id,)).rowcount:
            return rows, self._resets[room_id]
        if self.db.execute("UPDATE rooms SET paused=1 WHERE id=? AND paused=0", (room_id,)).rowcount:
            self._system(room_id, "Paused: agents used the turn budget without a human message. "
                                  "Send a message or resume the room to continue.")
        return [r for r in rows if r["sender_kind"] != "agent"], None

    async def _kick(self, *agent_ids):
        """Start each inbox's delivery task, then yield once.

        A fast adapter has accepted by the time the caller continues; a slow one is never waited for.
        """
        if any([self._deliver_soon(agent_id) for agent_id in agent_ids]):
            await asyncio.sleep(0)

    def _deliver_soon(self, agent_id):
        if agent_id not in self.adapters:
            return False  # attached, stopped, starting and fenced agents are never pushed to
        if agent_id in self._delivering:
            self._delivering[agent_id] = True  # its one delivery task will look again
        else:
            self._delivering[agent_id] = False
            self._background(self._deliver(agent_id))
        return True

    async def _deliver(self, agent_id):
        """The one delivery task of a recipient. It owns acknowledgement, failure and cancellation."""
        try:
            again = True
            while again:
                self._delivering[agent_id] = False
                await self._pump(agent_id)
                again = self._delivering[agent_id]
        except Exception as e:
            log.error("delivery to agent %s failed: %s", agent_id, scrub(repr(e)))
        finally:
            del self._delivering[agent_id]

    async def _pump(self, agent_id):
        """Hand an agent its inbox: a new turn when idle; only human messages join a running turn."""
        launch = self.launches.get(agent_id)
        if not launch or not launch.verified or launch.halted:
            return
        a = self.agent(agent_id)
        if a["state"] not in ("idle", "running"):
            return
        steer = a["state"] == "running"
        rows, reservation = self._queued(agent_id), None
        if steer:
            rows = [r for r in rows if r["sender_kind"] == "human"]
        else:
            rows, reservation = self._release(a["room_id"], rows)
        if not rows:
            return
        if not steer:
            self._set_state(agent_id, "running")
        try:
            await launch.adapter.send("\n\n".join(envelope(r) for r in rows), steer=steer)
        except Exception as e:  # by contract send() raises only when the CLI did not accept the turn
            log.error("agent %s did not accept a delivery (%s); its messages stay queued", a["name"], scrub(repr(e)))
            if reservation == self._resets[a["room_id"]]:  # unless a human reset the budget meanwhile
                self.db.execute("UPDATE rooms SET auto_turns_left=MIN(auto_turns_left+1, auto_turn_budget) "
                                "WHERE id=?", (a["room_id"],))
            if not steer and not launch.halted:
                self._set_state(agent_id, "idle")
            return
        if not launch.halted:  # a launch fenced mid-send may never run the turn: redeliver on the next start
            self._mark_delivered(agent_id, rows)

    # ---- room tools (called by the MCP server for an authorized caller) -----------------------

    def read_messages(self, agent_id, include_reasoning=False):
        a = self.agent(agent_id)
        rows, _ = self._release(a["room_id"], self._queued(agent_id))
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
                    {"source": r["source"], "at": r["created_at"],
                     **(_bounded(json.loads(r["body"])) if r["source"] == "self" else json.loads(r["body"]))}
                    for r in reversed(recent)]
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
                                    json.dumps(sanitize(record)))

    # ---- permission broker (§9) -----------------------------------------------------------

    def _touches_protected(self, tool_input):
        """True if any string in a request names Agent Room's or a provider's credential storage.

        shortcut: literal text only, compared case- and composition-insensitively; a path assembled
        at run time is the provider sandbox's job.
        """
        dirs = [str(self.home), "~/.agent-room", *[d for ds in DEFAULT_DIRS.values() for d in ds],
                *[r[0] for r in self.db.execute("SELECT config_dir FROM profiles WHERE config_dir != ''")]]
        home = os.path.expanduser("~")
        forms = set()
        for d in dirs:
            for full in {os.path.expanduser(d), os.path.realpath(os.path.expanduser(d))}:
                forms.add(full)
                if full.startswith(home + os.sep):
                    forms.update(prefix + full[len(home):] for prefix in ("~", "$HOME", "${HOME}"))
        needles = {_norm(f) for f in forms}
        return any(needle in _norm(text) for text in _strings(tool_input) for needle in needles)

    def _decide_by_rule(self, a, action, tool, subject, tool_input):
        """(allowed, reason, decided_by) without the human, or None when only the human can decide.

        Order: hard denies, remembered denies, built-in allows, remembered allows.
        """
        if action == "file_change" and a["permission_mode"] == "read-only":
            return False, "read-only agents cannot change files", "builtin"
        if self._touches_protected(tool_input):
            return False, "touches Agent Room or provider credential storage", "builtin"
        rule = self.db.execute(
            "SELECT id, decision FROM permission_rules WHERE tool=? AND subject=? AND (scope='global' "
            "OR (scope='room' AND scope_id=?) OR (scope='agent' AND scope_id=?)) "
            "ORDER BY decision='deny' DESC LIMIT 1", (tool, subject, a["room_id"], a["id"])).fetchone()
        allowed = bool(rule) and rule["decision"] == "allow"
        if rule and not allowed:
            return False, "remembered rule", f"rule:{rule['id']}"
        if tool in {f"mcp__room__{t}" for t in ROOM_TOOLS}:
            return True, "room tool", "builtin"
        if allowed and REDACTED not in subject:  # a redacted subject no longer identifies one action
            return True, "remembered rule", f"rule:{rule['id']}"
        return None

    async def request_permission(self, agent_id, tool, tool_input) -> tuple[bool, str]:
        """Block until the request is decided. Whatever cannot be classified, stored or decided is denied."""
        rid = launch = None
        unfinished = "the decision could not be stored"  # why its row would still be pending at the end
        try:
            self._open()
            a = self.agent(agent_id)
            launch = self.launches.get(agent_id)
            kind = _action(tool)
            clean = sanitize(tool_input) if isinstance(tool_input, dict) else None
            if not (launch and launch.verified and not launch.halted):
                problem = "the agent has no verified launch"
            elif kind is None or not isinstance(clean, dict):
                problem = "the request could not be classified"
            elif kind[1] and not (isinstance(tool_input.get(kind[1]), str) and tool_input[kind[1]].strip()):
                problem = f"`{kind[1]}` is missing or is not text"
            else:
                problem = None
            subject = "" if problem else _subject(*kind, clean)
            rid = self.db.execute(
                "INSERT INTO permission_requests(agent_id, tool, subject, input_json) VALUES (?,?,?,?)",
                (agent_id, scrub(str(tool))[:128], subject, json.dumps(clean))).lastrowid
            ruled = (False, problem, "builtin") if problem else self._decide_by_rule(a, kind[0], tool, subject, tool_input)
            if ruled:
                allowed, reason, by = ruled
                self._record(rid, allowed, reason, by)
                return allowed, reason
            fut = asyncio.get_running_loop().create_future()
            self.pending[rid] = fut
            launch.requests.add(rid)
            return await fut
        except Exception as e:
            log.error("permission broker error, denying: %s", scrub(repr(e)))
            unfinished = "broker error"
            return False, "denied: broker error"
        finally:
            if rid is not None:
                launch and launch.requests.discard(rid)
                if self.pending.pop(rid, None) is not None:  # cancelled while waiting: nobody got an answer
                    self._record_quietly(rid, False, "request abandoned", "builtin", "expired")
                elif not self.closing:  # no row may stay pending; a no-op when it was decided and stored
                    self._record_quietly(rid, False, unfinished, "builtin")

    def _record(self, rid, allowed, reason, by, status=None):
        """Move a request out of `pending`; True if this call did it."""
        return self.db.execute(
            "UPDATE permission_requests SET status=?, decided_by=?, reason=?, "
            "decided_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=? AND status='pending'",
            (status or ("allowed" if allowed else "denied"), by, reason, rid)).rowcount == 1

    def _record_quietly(self, rid, allowed, reason, by, status=None):
        try:
            self._record(rid, allowed, reason, by, status)
        except sqlite3.Error as e:  # a restart expires whatever could not be recorded
            log.error("could not record the outcome of request %s (%s)", rid, type(e).__name__)

    def _settle(self, rid, allowed, reason, by, status=None):
        """Finish a request without the human: record it if storage permits, then release its waiter."""
        fut = self.pending.pop(rid, None)
        self._record_quietly(rid, allowed, reason, by, status)
        if fut and not fut.done():
            fut.set_result((allowed, reason))

    def deny_pending(self, reason):
        """Answer every waiting request with a deny, so nothing blocks on a human who is not coming."""
        for rid in list(self.pending):
            self._settle(rid, False, reason, "builtin")

    def decide(self, rid, allow, remember=None, note=""):
        """Human action. `allow` must be True or False. `remember`: None, "agent", "room" or "global".

        Returns the id of the remembered rule, or None. An allow is not remembered when the request's
        subject was redacted: it would then cover every action that redacts to the same text.
        """
        self._open()
        if not isinstance(allow, bool) or remember not in (None, *SCOPES) or not isinstance(note, str):
            raise HubError("a decision is True or False, with an optional scope to remember and a text note")
        fut = self.pending.get(rid)
        if fut is None:
            raise HubError(f"no pending request {rid}")
        if fut.done():  # its waiter was cancelled and has not cleaned up yet: nobody would receive the answer
            self._settle(rid, False, "request abandoned", "builtin", "expired")
            raise HubError(f"request {rid} was abandoned before it was decided")
        reason = scrub(note)[:NOTE_LIMIT] or ("allowed by the human" if allow else "denied by the human")
        req = self.db.execute("SELECT r.*, a.room_id FROM permission_requests r JOIN agents a ON a.id=r.agent_id "
                              "WHERE r.id=?", (rid,)).fetchone()
        rule_id = None
        try:
            with self._tx():  # the decision and its rule are stored together or not at all
                if not self._record(rid, allow, reason, "human"):
                    raise HubError(f"request {rid} is no longer pending")
                if remember and not (allow and REDACTED in req["subject"]):
                    scope_id = {"agent": req["agent_id"], "room": req["room_id"], "global": None}[remember]
                    rule_id = self.db.execute(
                        "INSERT INTO permission_rules(scope, scope_id, tool, subject, decision) VALUES (?,?,?,?,?)",
                        (remember, scope_id, req["tool"], req["subject"], "allow" if allow else "deny")).lastrowid
        except Exception:
            self._settle(rid, False, "denied: the decision could not be stored", "builtin")
            raise
        del self.pending[rid]
        fut.set_result((allow, reason))  # only after the commit
        return rule_id

    def add_rule(self, scope, scope_id, tool, subject, decision):
        """Human action: an exact-match rule (§9). Stored redacted; an allow must survive redaction unchanged."""
        if (scope not in SCOPES or decision not in ("allow", "deny") or (scope == "global") != (scope_id is None)
                or not (isinstance(tool, str) and isinstance(subject, str))):
            raise HubError("bad rule")
        safe_tool, safe_subject = scrub(tool)[:128], scrub(subject)
        if decision == "allow" and ((safe_tool, safe_subject) != (tool, subject) or REDACTED in subject):
            raise HubError("an allow rule must name one exact action; this one contains a credential or a redaction")
        return self.db.execute("INSERT INTO permission_rules(scope, scope_id, tool, subject, decision) VALUES (?,?,?,?,?)",
                               (scope, scope_id, safe_tool, safe_subject, decision)).lastrowid

    # ---- shutdown (§7) -----------------------------------------------------------------------

    async def close(self):
        """Stop accepting work, deny what is waiting, stop every agent, then close the database."""
        if self._closed is None:
            self._closed = asyncio.ensure_future(self._close())
        await asyncio.shield(self._closed)

    async def _close(self):
        self.closing = True
        self.deny_pending("hub shutting down")
        await asyncio.sleep(0)  # let the released waiters finish while the database is still open
        exits = [self._end(launch, "stopped", "hub shutting down") for launch in list(self.launches.values())]
        for task in self._bg - set(exits):  # deliveries to launches that are now fenced
            task.cancel()
        if exits:
            _, late = await asyncio.wait(exits, timeout=STOP_TIMEOUT)
            for task in late:
                log.error("an agent did not confirm it stopped within %ss", STOP_TIMEOUT)
                task.cancel()
        for result in await asyncio.gather(*self._bg, return_exceptions=True):
            if isinstance(result, Exception):
                log.error("background task failed during shutdown: %s", scrub(repr(result)))
        self.db.close()
        os.close(self._lock_fd)
