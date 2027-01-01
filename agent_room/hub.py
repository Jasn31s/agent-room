"""The hub: store, account locks, launches, router and permission broker (ARCHITECTURE §4-§9).

Two rules order every change that touches both memory and SQLite (§7):

- Grant after commit. What extends authority (an allow, a remembered rule, a verified launch, a
  message handed over, a credit spent) takes effect only once the transaction that records it has
  committed and has changed exactly the row it meant to.
- Revoke before write. What removes authority (a fence, a deny, an expiry, a shutdown) happens in
  memory first and cannot be stopped by a failed write. Recording it is best effort; the next start
  settles what could not be recorded.
"""
import asyncio
import fcntl
import hashlib
import json
import logging
import os
import pwd
import re
import secrets
import sqlite3
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext, suppress
from functools import partial
from itertools import count
from pathlib import Path

from . import fence, files, github, ponytail, verify as git
from .sanitize import REDACTED, TOKEN_PREFIX, persistable, sanitize, scrub
from .terminal import Terminal

log = logging.getLogger("agent_room")

PROVIDERS = ("claude", "codex", "antigravity")
MODES = ("read-only", "strict", "workspace")
TURBO = "turbo"  # `workspace`, and the hub answers what is left to ask, all but RESERVED (§9)
ACTIVE = ("starting", "idle", "running", "stopping")
SCOPES = ("global", "room", "agent")
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
TOOL_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,127}")
# mcp__<server>__<tool>: a server name has no double underscore, and both parts must be there.
MCP_TOOL = re.compile(r"mcp__[A-Za-z0-9][A-Za-z0-9.:-]*(?:_[A-Za-z0-9.:-]+)*__[A-Za-z0-9][A-Za-z0-9_.:-]*")
# The room's own tools and the arguments each takes (server.py). ROOM_TEXT are the ones that are text.
ROOM_ARGS = {"send_message": ("to", "text"), "read_messages": ("include_reasoning",),
             "share_reasoning": ("claim", "why", "evidence", "assumptions", "ask"), "request_verification": ("ref",),
             "add_agents": ("name", "count"), "run": ("command", "packages")}
ROOM_TEXT = ("text", "claim", "why", "ask", "ref", "name", "command")
ROOM_TOOLS = tuple(ROOM_ARGS)
ROOM = frozenset(f"mcp__room__{t}" for t in ROOM_TOOLS)
DB_NAME = "agent-room.db"
MAX_TEXT = 20_000
MAX_BUDGET = 1000
NOTE_LIMIT = 500
STOP_TIMEOUT = 10  # seconds close() waits for adapters to confirm they stopped
INTERRUPT_TIMEOUT = 10  # seconds an interrupted turn has to end
INTERRUPTED = "the human interrupted the turn"
VERIFY_TIMEOUT = 900  # seconds for a run's checkout, setup and tests. shortcut: one limit; a room setting when a project needs more
RUN_TIMEOUT = 600  # seconds for one command of a Turbo agent in the sandbox. server.py tells the agents, and adapters/ their programs
RUN_OUTPUT = 30_000  # characters of its output that the agent gets: the end
UNFINISHED = "('waiting', 'queued', 'running')"
CANCELLED = ("cancelled", None)
LONGEST = 12 * 60  # minutes that a task can keep an agent going: any number, but never none
ROUND = 30  # seconds after which an agent with a task is looked at again, if nothing has called for it
PERSISTENT = ("\n\n(Go on until this is done, without waiting for me. Commit before you end a turn{}. When nothing is left to do, "
              "when you need me, or when it cannot be done: say so, and end your turn without a new commit.)")
REASONING_LIMITS = {"claim": 500, "why": 2000, "ask": 1000}
LIST_LIMIT, ITEM_LIMIT = 10, 1000
PEER_REASONING = 5
PEER_REASONING_CHARS = 2000
CUT = " …[cut]"
TERMINALS = 8  # that the human can have open at a time
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/\[\]-]{0,99}")  # it becomes an argument of a program, and must not be read as an option
EFFORTS = ("low", "medium", "high", "xhigh", "max")  # how hard an agent thinks, in words that Claude Code and Codex share
AT_ONCE = 10  # agents that one press or one call adds
PROJECTS = "~/Agent-Room"  # where what get_project() gets is put. No space in it: some build tools cannot take one
TEAM = 12     # agents running in a room, above which a lead adds none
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
    "execute": ("command", "command"),                 # ACP tool kinds (Antigravity); a file kind is asked per path
    "edit": ("file_change", "path"),
    "delete": ("file_change", "path"),
    "move": ("file_change", "path"),
    "read": ("file_read", "path"),
    "search": ("file_read", None),
    "fetch": ("network", "url"),
    "mcp__room__run": ("command", "command"),          # in the sandbox (§10.4). The room's other tools are listed in ROOM_ARGS alone
    "verify": ("verify", None),                        # only the hub itself asks this: run a room's commands on a commit (§10.1)
}
# The only command fields whose meaning is known well enough to leave out of a command's identity:
# labels that describe or bound it, and flags whose value False is the documented default.
COMMAND_LABELS = ("description", "timeout")
COMMAND_FLAGS = ("run_in_background", "dangerouslyDisableSandbox")
# What a Turbo agent still asks the human for: money, publishing, other machines, an administrator's rights, logins, and deleting (§9).
# What only deletes in the project is not asked at all: the sandbox runs it. Quotes and backslashes are taken out first.
# shortcut: words in a command's text. A script, or another way to say it, gets past them. What would hold is a sandbox for the whole agent.
RESERVED = re.compile(r"""
    (?:^|[\s;&|()`{=/])(?:
        sudo|su|doas|osascript|launchctl|crontab|at|dscl|diskutil|csrutil|spctl|tccutil|systemsetup|nvram|shutdown|reboot
        |rm|rmdir|unlink|shred|dd|mkfs\S*
        |ssh|scp|sftp|rsync|mail|sendmail|mutt|msmtp
        |gh|glab|hub|vercel|netlify|fly|flyctl|heroku|wrangler|firebase|surge|terraform|tofu|pulumi|kubectl|helm|aws|gcloud|az|doctl|hcloud
        |twine|vsce|ovsx)(?=[\s;&|)`}<>]|$)
    |\s-delete\b|\bsecurity\s+[a-z]+-|\bsecurity\s+(?:export|import|authorizationdb)\b
    |\bgit(?:\s+-\S+(?:\s+[^-\s]\S*)??)*\s+(?:push|send-email|credential)\b
    |\b(?:npm|pnpm|yarn|bun|npx|cargo|uv|poetry|hatch|flit|gem|flutter|dart|docker|podman|mvn|gradle\w?)\b[^;&|\n]{0,300}\s(?:publish|push|upload|login|adduser|owner|token)\b
    |(?<![-\w])deploy|\brun\s+\S*(?:release|publish)
    |stripe|paypal|venmo|braintree|coinbase|checkout\.|purchase|payment|payout|billing|\b(?:pay|buy|donate)\b
    """, re.X | re.I)
PRIVATE = re.compile(r"""  # places of logins, and what macOS or the human's shell runs by itself. In a command too
    \.(?:ssh|aws|gnupg|azure|kube|netrc|npmrc|pypirc|git-credentials|zshrc|zshenv|zprofile|zlogin|bashrc|bash_profile|profile|gitconfig)\b
    |\.docker/config|\.config/(?:gh|gcloud|git|fish)\b|\.cargo/credentials|\bKeychains?\b|\bLaunch(?:Agents|Daemons)\b
    """, re.X | re.I)
SYSTEM = re.compile(r"/(?:private/)?etc/|/(?:Library|System|usr|bin|sbin|opt|Applications)/", re.I)  # where a file belongs to the whole Mac
_SLASHES = re.compile(r"/(?:\.?/)+")  # `//` and `/./` spell the same path as `/`
REASONING = {"sender_kind": "agent", "kind": "reasoning"}  # stands for peers' reasoning where the pause policy decides a hand-over (§4)
IN_FORCE = "kind='attached' AND state='attached' AND attach_token_hash IS NOT NULL"  # the rows that hold an attach token


class HubError(Exception):
    """A refusal to report to whoever asked: the human or an agent. Its text never carries a credential."""

    def __init__(self, message):
        super().__init__(scrub(str(message)))


class Launch:
    """One start of one spawned agent.

    It owns the adapter from before the first await until the adapter confirms it has stopped, and
    with it everything done on the launch's behalf: the task that starts it, the one task that
    delivers to it and the approvals it is waiting for. Fencing ends all three. While a launch
    exists, its provider account stays reserved (§6, §9).
    """

    def __init__(self, agent_id, adapter, token):
        self.agent_id, self.adapter, self.token_hash = agent_id, adapter, _hash(token)
        self.verified = False   # the CLI reported exactly the expected permission settings
        self.halted = False     # fenced: no token, no deliveries, no approvals, its events are ignored
        self.final = self.reason = None  # the state to record once exit is confirmed
        self.starter = None     # task running adapter.start(); None if the start never got that far
        self.delivery = None    # its one delivery task, while there is something to deliver
        self.ending = None      # task confirming exit; None again after a failed stop so it can be retried
        self.requests = set()   # ids of its pending permission requests
        self.offering = False   # a new turn is being sent to it right now
        self.coming = set()     # ids of the messages that its CLI has, and takes into the running turn by itself
        self.interrupts = 0     # how often the human has ended a turn of it
        self.interrupting = False  # the human is ending its turn: it is allowed nothing and delivered nothing
        self.left = ""          # the warning that something its CLI had started may still run, once that is known
        self.job = None         # the task that persist() keeps it going on. It ends with the launch, and nothing starts it again
        self.commands = set()   # the tasks of its commands in the sandbox (§10.4)
        self.turn = asyncio.Lock()  # which take turns
        self.ponytail = None    # the level of ponytail that its agent has been told
        self.thinking = asyncio.Lock()  # one change of its model at a time: the last one is the one that stays

    @property
    def child(self):
        """Its CLI's process, which knows what the CLI has started (adapters/process.py). None if its adapter has none."""
        return getattr(self.adapter, "child", None)


class Run:
    """One verification that has not ended (§10.1). `launch` asked for it; None means the human did. `outside`: and wants it outside the wall."""

    def __init__(self, launch, outside=False):
        self.launch, self.outside = launch, outside
        self.begun = False  # from then on it does not depend on its agent any more
        self.stopped = None  # (state, reason) once the human, or the end of its launch, has ended it
        self.told = True    # whether its agent is told how it ended
        self.task = None


def _failed(e) -> bool:
    """Whether an exception out of an adapter's call means that the call failed.

    Any Exception does, and so does a CancelledError the adapter let escape. But if this task is
    itself being cancelled, or the interpreter is exiting, the exception is not the adapter's.
    """
    return isinstance(e, Exception) or (isinstance(e, asyncio.CancelledError) and not asyncio.current_task().cancelling())


def _ref(value) -> bool:
    """A row is referred to by a whole number, and one SQLite can hold; anything else refers to nothing (§7)."""
    return type(value) is int and -2 ** 63 <= value < 2 ** 63


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def _norm(text: str) -> str:
    """One spelling for path comparison: macOS file names ignore case and Unicode composition."""
    return unicodedata.normalize("NFC", text).casefold()


def _reason(text):
    """Why something happened, as it may be stored or shown: scrubbed and bounded, whoever supplied it (§7)."""
    return None if text is None else scrub(str(text))[:NOTE_LIMIT]


def _plain(text) -> bool:
    """Text the hub stores as written (a name, a path) must not look like a credential (§7)."""
    return isinstance(text, str) and scrub(text) == text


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
    if not isinstance(tool, str) or not TOOL_NAME.fullmatch(tool) or not _plain(tool):
        return None
    if tool.startswith("mcp__") and not MCP_TOOL.fullmatch(tool):
        return None  # an incomplete MCP name: it says neither which server nor which tool
    return ACTIONS.get(tool) or (("mcp_tool", None) if tool.startswith("mcp__") else None)


def _subject(action, field, clean):
    """The text a remembered rule must equal: what identifies the action, after redaction (§9).

    One form per action type, so two different requests never read the same. A command is always
    the JSON of everything that can change what it does; a path, URL or query is that text; any
    other tool is the JSON of its whole input.
    """
    if action == "verify":  # the commands: a rule is for whatever commit they are run on
        return json.dumps({k: v for k, v in clean.items() if k != "commit"}, sort_keys=True)
    if field is None:
        return json.dumps(clean, sort_keys=True)
    if action == "command":  # a sandbox override or extra network hosts make it a different action
        return json.dumps({k: v for k, v in clean.items()
                           if k not in COMMAND_LABELS and not (k in COMMAND_FLAGS and v is False)}, sort_keys=True)
    return clean[field]


def _room_call(tool, args):
    """A room tool's arguments as the tool itself receives them (§9).

    A request for a room call and the call are then judged on the same input: the MCP layer drops
    an argument the tool does not have and reads JSON text given for a list, and an option left at
    its default is not sent.
    """
    call = {}
    for name in ROOM_ARGS[tool[len("mcp__room__"):]]:
        value = args.get(name)
        if isinstance(value, str) and name not in ROOM_TEXT:
            try:
                parsed = json.loads(value)
            except (ValueError, RecursionError):
                parsed = value
            value = value if isinstance(parsed, (str, int, float)) else parsed  # as the MCP SDK reads it
        if name == "to" and isinstance(value, str):
            value = [value]
        if value is not None and value is not False and (name, value) not in (("ref", "HEAD"), ("count", 1)):  # those are defaults
            call[name] = value
    return call


def _identify(tool, tool_input):
    """Classify one tool call: (action type, subject, sanitized input, problem, the input as judged).

    The single place where a call gets its type and its identity, whatever route it is judged on:
    a permission request, a rule the human writes, or a room tool call itself (§9).
    """
    kind = _action(tool)
    if tool in ROOM and isinstance(tool_input, dict):
        tool_input = _room_call(tool, tool_input)
    clean = sanitize(tool_input) if isinstance(tool_input, dict) else None
    if kind is None or not isinstance(clean, dict):
        problem = "the request could not be classified"
    elif kind[1] and not (isinstance(tool_input.get(kind[1]), str) and tool_input[kind[1]].strip()):
        problem = f"`{kind[1]}` is missing or is not text"
    else:
        problem = None
    return kind and kind[0], "" if problem else _subject(*kind, clean), clean, problem, tool_input


def _rule_subject(tool, subject):
    """A rule's subject in the form requests are compared in, so a rule and a request cannot differ in spelling.

    `subject` names the action the way a request does: the command line, path, URL or query as
    text, or the tool's whole input as a mapping (for a tool without such a field, also as JSON).
    """
    kind = _action(tool)
    if kind is None:
        raise HubError("a rule must name a tool the broker can classify")
    if isinstance(subject, str):
        try:
            subject = {kind[1]: subject} if kind[1] else json.loads(subject)
        except (ValueError, RecursionError):
            raise HubError("a rule for this tool must give the tool's input as JSON") from None
    _, canonical, _, problem, _ = _identify(tool, subject)
    if problem:
        raise HubError(f"bad rule: {problem}")
    return canonical


def _choice(choice):
    """Whether this is what a human can choose for an agent. `box`: that Turbo is the one of the sandbox (§10.4), and the commit its copy was made from."""
    return (isinstance(choice, dict) and choice.keys() <= {"model", "effort", "lead", TURBO, "box"} and choice.get("lead", True) is choice.get(TURBO, True) is True
            and ("box" not in choice or TURBO in choice and isinstance(choice["box"], str) and bool(re.fullmatch("|[0-9a-f]{40}", choice["box"])))
            and choice.get("effort", EFFORTS[0]) in EFFORTS
            and isinstance(model := choice.get("model", "x"), str) and bool(MODEL.fullmatch(model)) and _plain(model))


def _pulled(kept):
    """Whether this is what was kept of a pull request."""
    return (isinstance(kept, dict) and kept.keys() == {"pull", "tree"} and isinstance(kept["tree"], str) and isinstance(pull := kept["pull"], dict)
            and isinstance(pull.get("number"), int) and isinstance(pull.get("url"), str) and pull["url"].startswith(f"{github.SITE}/"))


def _why(e):
    """What the human reads when git or the disk has failed. A time limit has no words of its own."""
    return str(e) or "git took too long on this project. Try again when this computer is less busy"


def _typed(config):
    return {k: (type(v).__name__, v) for k, v in config.items()}


def _config_problem(expected, reported):
    """Why a launch's reported permission settings cannot be accepted, or None (§9).

    The details name expected fields only, so nothing a CLI reports is echoed unexamined.
    """
    checkable = (isinstance(expected, dict) and len(expected) > 1
                 and isinstance(expected.get("version"), str)
                 and all(isinstance(k, str) and k.strip() and type(v) in (str, bool, int)
                         and (type(v) is not str or v.strip()) for k, v in expected.items()))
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


def _one_project(folder, error):
    """Without git, agents work on the files themselves, and a home folder holds everything: keys, logins, and what starts by itself."""
    home = Path.home().resolve()
    with suppress(OSError):  # compared as files, because a Mac takes `Code` and `code` for the same. One that is gone fails later
        if any(os.path.samefile(folder, path) for path in (home, *home.parents)):
            raise error(f"{folder} is your home folder, or a folder around it. Agents would work on everything you have. Choose the folder of one project")


def _private_home(home: Path):
    """Create the data directory, or accept an existing one only if it can safely be made private (§7).

    Nothing in here opens the database file: in a process that already runs a hub on this home, opening
    and closing that file would drop the locks SQLite holds on it. The file is made in connect(), under the home's lock.
    """
    if not home.exists():
        home.mkdir(mode=0o700, parents=True)
    info = home.stat()
    if not home.is_dir() or info.st_uid != os.geteuid():
        raise HubError(f"{home} is not a directory owned by this user")
    for name in git.FOLDERS:
        if os.path.lexists(home / name) and not (home / DB_NAME).exists():  # it would be deleted
            raise HubError(f"{home} is not an Agent Room directory, and {name} in it is in the way")
    if info.st_mode & 0o077:
        if any(home.iterdir()) and not (home / DB_NAME).exists():
            raise HubError(f"{home} is open to other users and is not an Agent Room directory")
        home.chmod(0o700)


def _own(home: Path) -> int:
    """Take the home's exclusive lock, held until close() or process death.

    A second hub would treat the first as crashed and reset its live state (§7). The lock is on the
    directory itself: a lock file could be deleted and made again under a running hub.
    """
    fd = os.open(home, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise HubError(f"another Agent Room hub already owns {home}. It is still running, or still stopping its agents: quit it or wait a little, then try again") from None
    return fd


def _layout(db):
    """What makes a database this version's: its schema number and everything in it, exactly as written.

    Everything: no name is left out. A name beginning with `sqlite_` is reserved, not impossible, and
    a trigger stored under one would be opened with the database.
    """
    return (db.execute("PRAGMA user_version").fetchone()[0],
            list(map(tuple, db.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"))))


def connect(path: Path) -> sqlite3.Connection:
    """Open this version's database, creating its schema if the file is empty (§7).

    There are no migrations. A database with any other schema (an experimental earlier one, a
    later one, another program's, a file that is not a database) is refused and left as it was.
    It is examined read-only, so that not even its write-ahead log is folded in; and where no log
    or journal holds anything, without SQLite's own bookkeeping files, so that nothing appears
    beside it. A journal that would have to be rolled back first makes it unreadable that way,
    which is a refusal too.
    """
    schema = (Path(__file__).parent / "schema.sql").read_text()
    blank = sqlite3.connect(":memory:")
    try:
        blank.executescript(schema)
        ours = _layout(blank)
    finally:
        blank.close()
    if path.is_symlink():  # its log would lie beside another file, where the hub does not look
        raise HubError(f"{path} is a symbolic link; the database must be a file in its home")
    wal, journal = Path(f"{path}-wal"), Path(f"{path}-journal")
    beside = [f.name for f in (wal, journal) if f.exists() and f.stat().st_size]
    size = path.stat().st_size if path.exists() else 0
    found = None if size else (0, [])  # no file, or an empty one: nothing to examine
    if size >= 512:  # less is no database, and SQLite would take it for an empty one
        try:
            look = sqlite3.connect(f"{path.as_uri()}?{'mode=ro' if beside else 'immutable=1'}", uri=True)
            try:
                found = _layout(look)
            finally:
                look.close()
        except sqlite3.DatabaseError:
            pass  # not a database, or one that cannot be read: refused like any other that is not ours
    # An empty file is ours to fill, but not while another database's log or journal lies beside it: SQLite
    # deletes or overwrites that the moment it opens the file, even read-only.
    orphaned = beside and not size
    if orphaned or found not in (ours, (0, [])):
        what = (f"it is empty, but {' and '.join(beside)} beside it belong to another database" if orphaned
                else "it is not a readable SQLite database" if found is None
                else f"it has schema {found[0]}, and this version opens schema {ours[0]} only" if found[0] != ours[0]
                else f"it is marked schema {ours[0]} but its tables are not that schema's")
        raise HubError(
            f"{path} is not a database this version of Agent Room can open: {what}. V1 does not migrate earlier "
            "or experimental databases, and nothing in the file was changed. Move the directory aside, or point "
            "AGENT_ROOM_HOME at a new one, to start with an empty database.")
    os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))  # made private; SQLite gives -wal and -shm its mode
    os.chmod(path, 0o600)
    db = sqlite3.connect(path, isolation_level=None)
    try:
        db.row_factory = sqlite3.Row
        if found != ours:  # an empty file's switch to WAL goes through a journal file, which a crash would leave behind
            db.execute("PRAGMA journal_mode=MEMORY")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=NORMAL")
        if found != ours:
            db.executescript(f"BEGIN;\n{schema}\nCOMMIT;")  # all of it or none: a crash leaves the file empty
    except BaseException:
        db.close()
        raise
    return db


def _body(row):
    """What an agent reads of a message."""
    return ponytail.spelled_out(row["body"]) if row["sender_kind"] == "human" else row["body"]


def envelope(row) -> str:
    """Wrap a message so its sender cannot be forged by text inside it."""
    body = re.sub(r"(?i)<(/?)room-message", r"&lt;\1room-message", _body(row))
    sender = row["sender_name"] or row["sender_kind"]
    return (f'<room-message id="m_{row["id"]}" from="{sender}" role="{row["sender_kind"]}" '
            f'at="{row["created_at"]}">\n{body}\n</room-message>')


LOOKS = ("default", "developer", "vibe", "clean")  # static/looks has a file for each


class Hub:
    def __init__(self, home: Path, adapter_factory, live=False, only_turbo=False):
        """`adapter_factory(hub, agent_row)` returns the adapter for a spawned agent. `live`: the human has switched the real programs on.
        `only_turbo`: this account administers the Mac, so a real AI works only in the sandbox here (§11)."""
        self.home = Path(os.path.abspath(os.path.expanduser(home)))  # absolute: it is matched as text (§9)
        _private_home(self.home)
        self._lock = _own(self.home)
        self.adapter_factory, self.live, self.only_turbo = adapter_factory, live, live and only_turbo
        self.needs_git = only_turbo  # also while the real AIs are off: the Mac app turns them on later, and a room is what it was when it was made
        self.base_url = ""            # set by the server once it listens
        kept = self.home / "look"     # not in the database: that has one schema, and an existing one must still open
        look = kept.read_text(errors="replace") if kept.is_file() else ""  # a damaged file must not keep the hub from starting
        self.look = look if look in LOOKS else LOOKS[0]
        self.choices = self._kept("choices", _choice)  # agent_id -> what the human chose for it: `model`, `effort`, `lead`, `turbo`, and `box`
        self.levels = self._kept("ponytail", ponytail.LEVELS.__contains__)  # room_id -> its level of ponytail, if that is not the usual one
        self.spent = {}               # agent_id -> what its turns took so far, from its events: see _count()
        self._began = {}              # agent_id -> when its running turn began
        self.closing = False
        self._closed = None           # the task of the latest close(); a close that could not finish may be retried
        self.launches = {}            # agent_id -> Launch, from before its first await until exit is confirmed
        self.adapters = {}            # agent_id -> adapter, for verified launches that may receive turns
        self.tokens = {}              # sha256(launch token) -> agent_id, for launches that are not fenced
        self.pending = {}             # permission request id -> Future[(allowed, reason)]
        self._asked = {}              # the same ids -> the call as it was judged, to judge it again when it is decided
        self._withheld = set()        # requests the human allowed but that were not answered so, until that is on record
        self._disk = ThreadPoolExecutor(4)  # for the human's files. Threads of their own: on a network folder that does not answer they wait for good
        self._bg = set()              # tasks the hub owns: deliveries and exit confirmations
        self._delivering = {}         # Launch -> "look again" flag of its one delivery task
        self._resets = defaultdict(int)  # room_id -> number of human budget resets, to void stale refunds
        self._held = defaultdict(set)    # room_id -> inboxes the pause turned away, offered a returned credit once
        self._relaunch = set()           # agent_ids whose CLI exited because of an interrupt, and that nobody stopped since
        self._attached = {}              # sha256(attach token) -> agent_id, for the attach tokens in force
        self._later = set()              # message ids: the human wants them read only when the agent is done with what it does now
        self._runs = {}                  # test_runs id -> Run, for the runs this hub has not seen end
        self._outward = defaultdict(asyncio.Lock)  # agent_id -> one thing at a time is done with its work for GitHub, also if the human closes the dialog and opens it again
        self._offers = {}                # agent_id -> what the human was shown last of its work for GitHub
        self._sent = self._kept("pulls", _pulled)  # agent_id -> the pull request that is open for its work, and the tree that went there
        self._signing = None             # the task in which GitHub's own program signs the human in
        self._wall = None                # the task of the look at the wall (§10.3), from its first use on
        self._turn = asyncio.Lock()      # one run at a time: they share a folder, and must not disturb each other
        self.terminals, self._numbers = {}, count(1)  # number -> Terminal, until the human closes it. Nothing of it is ever stored
        self.bell = asyncio.Event()      # set, and replaced, when a terminal has something new
        self._db = None
        try:
            self._db = connect(self.home / DB_NAME)
            # V1 restart (§7): nothing is relaunched; an interrupted approval is not an approval. An agent the
            # last hub did not confirm stopped keeps its account reserved (exit_confirmed stays 0, §6).
            with self._tx():
                self.db.execute(
                    "UPDATE permission_requests SET status='expired', decided_by='builtin', reason='hub restarted', "
                    "decided_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE status='pending'")
                self.db.execute("UPDATE agents SET state='stopped', state_reason='hub restarted before this agent "
                                f"was confirmed stopped' WHERE kind='spawned' AND state IN {ACTIVE}")
            self._attached = {row[0]: row[1] for row in self.db.execute(f"SELECT attach_token_hash, id FROM agents WHERE {IN_FORCE}")}
            for agent_id, event in self.db.execute("SELECT agent_id, payload_json FROM events WHERE type IN ('session', 'usage') ORDER BY id"):
                with suppress(ValueError, LookupError, TypeError, AttributeError):  # a damaged one is missing in a sum, and no reason not to open
                    self._count(agent_id, json.loads(event))
            self._settle_runs()
            git.tidy(self.home)
            if live:
                self._drop_rehearsed()
            for agent_id in [n for n, choice in self.choices.items() if live and choice.get(TURBO) and "box" not in choice]:  # and it does not come back by itself
                self._keep_choice(agent_id, {k: v for k, v in self.choices[agent_id].items() if k != TURBO})
                if a := self.db.execute("SELECT room_id, name FROM agents WHERE id=?", (agent_id,)).fetchone():
                    self._system(a["room_id"], f"{a['name']} went back from Turbo to Auto, because the real AIs are on: with them Turbo is only for an agent that is "
                                                "added with it, and works in the sandbox from its start.")
        except BaseException:
            if self._closed is not None:  # a quarantine in here scheduled a close of what is released right now:
                self._closed.cancel()     # run later, it would close this descriptor's number under whoever has it then
            if self._db is not None:
                self._db.close()
            os.close(self._lock)
            raise

    @property
    def db(self) -> sqlite3.Connection:
        """The one connection. Once the hub is closed there is none, and whatever needs it is refused."""
        if self._db is None:
            raise HubError("the hub is closed")
        return self._db

    @contextmanager
    def _tx(self):
        """One short transaction, never held across an await.

        Its commit is part of it: if anything fails, the commit included, nothing of it stays
        visible. A connection that cannot be rolled back is not trusted again (see _quarantine).
        """
        self.db.execute("BEGIN IMMEDIATE")
        if not self.db.in_transaction:  # a BEGIN that returned and began nothing: each write would commit on its own
            raise sqlite3.OperationalError("the transaction did not begin")
        try:
            yield
            self.db.execute("COMMIT")
            if self.db.in_transaction:  # a commit that returned and committed nothing is a failed commit
                raise sqlite3.OperationalError("the commit did not end its transaction")
        except BaseException:
            try:
                if self.db.in_transaction:  # SQLite has already rolled back after some errors
                    self.db.execute("ROLLBACK")
            finally:
                if self.db.in_transaction:
                    self._quarantine()
            raise

    def _quarantine(self):
        """A transaction could not be rolled back, so this connection may show what was never stored.

        Nothing more is granted through it: the hub refuses all work and shuts down. Closing the
        connection discards the transaction, and the next start recovers from what was committed.
        """
        log.critical("storage failure: a transaction could not be rolled back; the hub is shutting down")
        self.closing = True
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop is running: whoever owns the hub closes it
        if self._closed is None or self._closed.done():
            self._closed = asyncio.ensure_future(self._close())
            self._closed.add_done_callback(lambda task: task.cancelled() or task.exception())  # reported by close()

    def _write(self, sql, params=(), rows=1):
        """Run one INSERT or UPDATE that must change exactly `rows` rows, and return its cursor.

        A write that silently changed nothing is a failed write. Otherwise an insert that stored no
        row would hand back an earlier row's id, and an update that changed nothing would count as
        a recorded grant or a completed revocation.
        """
        # Counted on the connection: a statement that was skipped leaves the cursor's own count, and its
        # lastrowid, as the statement before it set them.
        before = self.db.total_changes
        cursor = self.db.executemany(sql, params) if isinstance(params, list) else self.db.execute(sql, params)
        changed = self.db.total_changes - before
        if changed != rows:
            raise sqlite3.IntegrityError(f"a write changed {changed} row(s) instead of {rows}")
        return cursor

    def _holds(self, table, row_id, **columns) -> bool:
        """Whether a row holds what a write that carries authority just put there.

        Read back, because a statement can report a change it did not make. Asked after the four writes
        whose effect is a grant or a reservation: a decision, an agent's state, a turn credit, an attach token.
        """
        row = self.db.execute(f"SELECT {', '.join(columns)} FROM {table} WHERE id=?", (row_id,)).fetchone()
        return row is not None and tuple(row) == tuple(columns.values())

    def _best_effort(self, what, write, *args):
        """A write that follows a revocation already made in memory. Its failure is reported, never raised."""
        try:
            return write(*args)
        except Exception as e:
            log.error("storage: could not record %s (%s)", what, type(e).__name__)

    def _settle(self):
        """Bring the record of requests in line with what was answered, now that storage may work again.

        A request without a waiter never stays pending: a deny that could not be recorded when it was
        given is recorded now, judged by what the table holds, so it does not depend on the failure
        having been seen. And an allow that was never handed over does not stay on record as one.
        """
        if self.db.in_transaction:  # left open by a quarantine: what was written in it would be thrown away
            return
        waiting, withheld = (",".join(map(str, sorted(ids))) for ids in (self.pending, self._withheld))  # the hub's own row ids
        self.db.execute(
            "UPDATE permission_requests SET status='denied', decided_by='builtin', reason='denied; it could not be "
            f"recorded at the time', decided_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
            f"WHERE status='pending' AND id NOT IN ({waiting})")
        self.db.execute("UPDATE permission_requests SET status='expired', reason='allowed by the human, but not handed over' "
                        f"WHERE status='allowed' AND id IN ({withheld})")
        self._withheld = {row[0] for row in self.db.execute(  # owed until the table shows it, not until a write returned
            f"SELECT id FROM permission_requests WHERE status='allowed' AND id IN ({withheld})")}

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
        """The agent a number refers to. SQLite would take the text '1' for agent 1 where this process's own
        registries would not, and cannot bind a list at all: a reference that is not a whole number is to nothing."""
        row = _ref(agent_id) and self.db.execute(
            "SELECT a.*, p.provider, p.name AS profile_name, p.binary_path, p.config_dir FROM agents a JOIN profiles p ON p.id=a.profile_id "
            "WHERE a.id=?", (agent_id,)).fetchone()
        if not row:
            raise HubError(f"no agent {agent_id!r}")
        return row

    def _room(self, room_id):
        if not _ref(room_id) or not self.db.execute("SELECT 1 FROM rooms WHERE id=?", (room_id,)).fetchone():
            raise HubError(f"no room {room_id!r}")

    def _locked_profile_id(self, provider):
        row = self.db.execute("SELECT profile_id FROM provider_locks WHERE provider=?", (provider,)).fetchone()
        return row and row[0]

    def agent_for_token(self, token):
        """Whose connection a bearer token is, or None. Running a tool also needs `caller()`.

        A token is looked up in memory only: a fenced launch has none, and a revoked or replaced
        attach token is taken out there first, whatever storage does (§7). A binding whose provider
        lock has moved is void, and one that cannot be checked is not one.
        """
        if self.closing or not isinstance(token, str) or not token.isascii():  # every token the hub issues is ASCII
            return None
        h = _hash(token)
        agent_id = self.tokens.get(h, self._attached.get(h))
        if agent_id is None:
            return None
        try:
            a = self.agent(agent_id)
            return a if a["profile_id"] == self._locked_profile_id(a["provider"]) else None
        except (sqlite3.Error, HubError) as e:  # storage does not answer, or answers that there is no such agent
            log.error("storage: could not check a token (%s)", type(e).__name__)
            return None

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
        self._open()
        if config_dir and isinstance(config_dir, str):  # absolute, because requests are compared with it as text (§9)
            config_dir = os.path.expanduser(config_dir)
            if config_dir.startswith("~"):  # it would be taken for a directory of that name under where the hub runs
                raise HubError(f"bad profile {provider}/{name}: its directory names a user that does not exist")
            config_dir = os.path.abspath(config_dir)
        if (provider not in PROVIDERS or not isinstance(name, str) or not NAME.fullmatch(name)
                or not (_plain(name) and _plain(config_dir) and _plain(binary_path))):  # judged in the form that is stored
            raise HubError(f"bad profile {provider}/{name}")
        if self.db.execute("SELECT 1 FROM profiles WHERE provider=? AND name=?", (provider, name)).fetchone():
            raise HubError(f"profile {provider}/{name} already exists")
        if provider == "antigravity" and self.db.execute(
                "SELECT 1 FROM profiles WHERE provider='antigravity'").fetchone():
            raise HubError("Antigravity supports one account per Mac; a second profile is refused")
        return self._write("INSERT INTO profiles(provider, name, config_dir, binary_path) VALUES (?,?,?,?)",
                           (provider, name, config_dir, binary_path)).lastrowid

    def lock_provider(self, provider, profile_name):
        """Human action: authorize exactly one account for a provider."""
        self._open()
        prof = isinstance(provider, str) and isinstance(profile_name, str) and self.db.execute(
            "SELECT id FROM profiles WHERE provider=? AND name=?", (provider, profile_name)).fetchone()
        if not prof:
            raise HubError(f"no profile {provider}/{profile_name}")
        running = self._unconfirmed(provider)
        if running:
            raise HubError(f"{provider} agent(s) {', '.join(running)} have not been confirmed stopped; "
                           "the account lock cannot change until they are")
        self._write("INSERT OR REPLACE INTO provider_locks(provider, profile_id) VALUES (?,?)", (provider, prof[0]))

    def _unconfirmed(self, provider):
        """Names of the provider's agents whose account is still reserved.

        A launch reserves its account from before its process exists until its exit is confirmed. That
        is kept in the database, so it outlives a slow stop, a failed stop and the hub itself (§6).
        """
        return [r[0] for r in self.db.execute(
            "SELECT a.name FROM agents a JOIN profiles p ON p.id=a.profile_id "
            "WHERE p.provider=? AND NOT a.exit_confirmed ORDER BY a.name", (provider,))]

    def confirm_stopped(self, agent_id):
        """Human action: state that an agent's process is gone when the hub could not confirm it itself.

        That is the case after the hub crashed, or exited while the agent's stop had failed. The
        hub cannot check, so this is the human's word; it releases the agent's account (§6).
        """
        self._open()
        a = self.agent(agent_id)
        if agent_id in self.launches:
            raise HubError(f"agent {a['name']} still has a launch in this hub; stop it instead")
        self.db.execute("UPDATE agents SET exit_confirmed=1, state_reason='confirmed stopped by the human' "
                        "WHERE id=? AND NOT exit_confirmed", (agent_id,))

    # ---- rooms and agents ----------------------------------------------------------------

    async def get_project(self, address):
        """Human action: get a public project from its address on GitHub or the like. Returns its folder, which a room can then be made for (§10.1).
        For a folder that is here already it sees to it that Turbo can work there (§11)."""
        self._open()
        if not isinstance(address, str) or not _plain(address):
            raise HubError("that is no address of a project")
        try:
            if address.startswith("/"):
                _one_project(address, HubError)
                return await git.begin(self.home, address)
            return await git.clone(self.home, address, os.path.expanduser(PROJECTS))
        except (git.GitError, OSError) as e:
            raise HubError(str(e) if isinstance(e, git.GitError) else f"the project could not be stored ({type(e).__name__})") from None

    def create_room(self, name, project_path, auto_turn_budget=10):
        self._open()
        if not isinstance(name, str) or not NAME.fullmatch(name) or not (_plain(name) and _plain(project_path)):
            raise HubError(f"bad room name {name!r} or project path")
        if type(auto_turn_budget) is not int or not 1 <= auto_turn_budget <= MAX_BUDGET:
            raise HubError(f"auto_turn_budget must be a whole number from 1 to {MAX_BUDGET}")
        if self.db.execute("SELECT 1 FROM rooms WHERE name=?", (name,)).fetchone():
            raise HubError(f"room {name} already exists")
        # Both are settled here for good: agents that share a plain folder can make a .git in it themselves (§11), and the next
        # hub may be started in another folder, where a relative path means another project.
        repository = os.path.lexists(os.path.join(os.path.expanduser(project_path), ".git"))
        path = os.path.abspath(os.path.expanduser(project_path))
        if not os.path.isdir(path):  # a room keeps its path for good
            raise HubError(f"there is no folder {path}")
        if not repository:
            _one_project(path, HubError)
        with self._tx():
            room_id = self._write(
                "INSERT INTO rooms(name, project_path, auto_turn_budget, auto_turns_left, repository) VALUES (?,?,?,?,?)",
                (name, path, auto_turn_budget, auto_turn_budget, repository)).lastrowid
            self.levels = self._keep("ponytail", self.levels, room_id, None)
        return room_id

    def set_commands(self, room_id, test_command, setup_command=""):
        """Human action: what a verification runs in this room (§10.1). Agents cannot change it."""
        self._open()
        self._room(room_id)
        if not (_plain(test_command) and _plain(setup_command)):
            raise HubError("a command must be text, and must not contain a credential")
        self._write("UPDATE rooms SET test_command=?, setup_command=? WHERE id=?", (test_command, setup_command, room_id))

    def _drop_rehearsed(self):
        """What the human has allowed "every time" counts for the real programs only if they were on then: simulated agents do nothing,
        so a yes to them is soon given. Whatever is not known to have been given to the real ones is asked again."""
        try:
            real = {int(n) for n in (self.home / "live-rules").read_text().split()}
        except (OSError, ValueError):
            real = set()
        with self._tx():
            old = [r for r in self.db.execute("SELECT id, scope, scope_id FROM permission_rules WHERE decision='allow' "
                                              "AND NOT (scope='agent' AND scope_id IS NULL)").fetchall() if r["id"] not in real]
            told = {row[0] for r in old for row in self.db.execute(
                {"global": "SELECT id FROM rooms WHERE ? IS NULL", "room": "SELECT id FROM rooms WHERE id=?", "agent": "SELECT room_id FROM agents WHERE id=?"}[r["scope"]],
                (r["scope_id"],))}
            for r in old:
                self.revoke_rule(r["id"])
            for room_id in sorted(told):
                self._system(room_id, 'The real programs are on. What you had allowed "every time" to simulated agents, or in an older version, is asked again.')

    def _keep_rule(self, rule_id):
        if self.live:
            with open(self.home / "live-rules", "a") as file:
                file.write(f"{rule_id}\n")

    def _kept(self, name, fits):
        """What is in one of the hub's files by the id of an agent or a room, less what is not well formed: that counts as if nothing had been chosen."""
        try:
            kept = json.loads((self.home / name).read_text())
            return {int(n): value for n, value in kept.items() if fits(value)}
        except (OSError, ValueError, AttributeError, RecursionError):
            return {}

    def _keep(self, name, kept, n, value):
        """What is kept from now on. Not in the database, as with `look`. Also when there is nothing to keep: a new database gives an id out again."""
        new = {**{k: v for k, v in kept.items() if k != n}, **({n: value} if value else {})}
        if new != kept:
            (self.home / f"{name}.new").write_text(json.dumps(new))
            os.replace(self.home / f"{name}.new", self.home / name)
        return new

    def connected(self):
        """What the app has last found (doctor.py): the programs that the human has signed in to, and whether with a "plan" or "paid". Only the page goes by it."""
        try:
            return {p: how for p, how in json.loads((self.home / "connected").read_text()).items() if how in ("plan", "paid")}
        except (OSError, ValueError, AttributeError, RecursionError):
            return {}

    def _keep_choice(self, agent_id, choice):
        self.choices = self._keep("choices", self.choices, agent_id, choice)

    def level(self, room_id):
        """How a room's agents work by ponytail's rules: one of its LEVELS."""
        return self.levels.get(room_id, ponytail.USUAL)

    def set_ponytail(self, room_id, level):
        """Human action. An agent at work hears of it with the next message that it gets (_pump)."""
        self._open()
        self._room(room_id)
        if level not in ponytail.LEVELS:
            raise HubError(f"ponytail's levels are {', '.join(ponytail.LEVELS)}")
        self.levels = self._keep("ponytail", self.levels, room_id, level if level != ponytail.USUAL else None)

    async def set_brain(self, agent_id, model=..., effort=...):
        """Human action: an agent's model and how hard it thinks, from its next step or turn on. None leaves it to the program, and what is
        not named stays. One at work goes on in the same conversation. If its program does not take it, nothing changes."""
        self._open()
        a = self.agent(agent_id)
        new = {k: v for k, v in (("model", model), ("effort", effort)) if v is not ...}
        if not _choice({k: v for k, v in new.items() if v is not None}):
            raise HubError(f"bad model {model!r} / thinking level {effort!r}")
        if a["kind"] != "spawned" or a["provider"] not in ("claude", "codex"):
            raise HubError("only Claude Code and Codex agents that Agent Room starts take a model or a thinking level")
        launch = self.launches.get(agent_id)
        async with launch.thinking if launch else nullcontext():
            choice = self.choices.get(agent_id, {}) | new  # read only now: another change may have been waited for
            if launch and not launch.halted:
                if not launch.verified:
                    raise HubError(f"{a['name']} is just starting. Try again in a moment")
                try:
                    why = await launch.adapter.think(choice.get("model"), choice.get("effort"))
                except Exception as e:
                    log.error("agent %s did not change its model: %s", a["name"], scrub(repr(e)))
                    why = f"its program did not answer ({type(e).__name__})"
                if why and not launch.halted:  # a program that has ended meanwhile knows nothing of it: its next start takes the new one
                    raise HubError(f"{a['name']} stays as it is: {why}")
            self._open()
            self._keep_choice(agent_id, {k: v for k, v in (self.choices.get(agent_id, {}) | new).items() if v is not None})

    def _count(self, agent_id, event):
        """Add up what an agent's turns took. Its program says what the whole conversation has cost by now, also when it goes on with one from before,
        so only what has come on top is new. An interrupted turn's share comes with the next one's, and what a killed program had not kept yet counts once."""
        spent = self.spent.setdefault(agent_id, {"turns": 0, "duration_ms": 0, "total_tokens": 0, "total_cost_usd": None, "so_far": {}})
        if event["type"] == "session":
            if spent.get("session") != event["session_id"]:
                spent |= {"session": event["session_id"], "so_far": {}}
            return
        for what, n in event["usage"].items():
            if what == "duration_ms":
                spent["turns"] += 1
                spent[what] += n
            elif what in ("total_tokens", "total_cost_usd"):
                before = spent["so_far"].get(what, 0)
                spent[what] = (spent[what] or 0) + max(n - before, 0)
                spent["so_far"][what] = n

    def create_agent(self, room_id, name, provider, profile_name, mode="strict", kind="spawned", model=None, effort=None, lead=False):
        """Bind an agent to the provider's locked profile, named explicitly. Returns (id, attach token or None).

        `model` and `effort`: None leaves it to the program, which then decides itself how hard to think. `lead`: it may add others.
        """
        self._open()
        if mode == TURBO:
            self._may_turbo(room_id, provider)
        elif kind == "spawned":
            self._may_leave_the_sandbox()
        choice = {k: v for k, v in (("model", model), ("effort", effort), ("lead", lead), (TURBO, mode == TURBO)) if v}
        choice |= {"box": ""} if mode == TURBO and self.live else {}
        mode = self._own(mode)
        if not _choice(choice):
            raise HubError(f"bad model {model!r} / thinking level {effort!r}")
        if choice and kind != "spawned" or choice.keys() - {TURBO, "box"} and provider not in ("claude", "codex"):
            raise HubError("only Claude Code and Codex agents that Agent Room starts take a model or a thinking level, or lead")
        if (not isinstance(name, str) or not NAME.fullmatch(name) or name in ("all", "human", "hub")
                or not _plain(name) or mode not in MODES or kind not in ("spawned", "attached")):
            raise HubError(f"bad agent {name!r} / mode {mode!r} / kind {kind!r}")
        prof = isinstance(provider, str) and isinstance(profile_name, str) and self.db.execute(
            "SELECT p.id FROM profiles p JOIN provider_locks l ON l.profile_id=p.id WHERE p.provider=? AND p.name=?",
            (provider, profile_name)).fetchone()
        if not prof:
            raise HubError(f"profile {provider}/{profile_name} is not the authorized account for {provider}")
        if kind == "attached" and provider != "codex":
            raise HubError("only Codex Desktop sessions can attach in V1")
        self._room(room_id)
        if self.db.execute("SELECT 1 FROM agents WHERE room_id=? AND name=?", (room_id, name)).fetchone():
            raise HubError(f"agent {name} already exists in that room")
        token = _new_token() if kind == "attached" else None  # in the agent's own row: they exist together or not at all
        with self._tx():  # so that an insert that fails half way leaves no agent
            agent_id = self._write(
                "INSERT INTO agents(room_id, profile_id, name, kind, permission_mode, state, attach_token_hash) "
                "VALUES (?,?,?,?,?,?,?)", (room_id, prof[0], name, kind, mode, "attached" if token else "stopped",
                                           token and _hash(token))).lastrowid
            self._keep_choice(agent_id, choice)
            self._keep_pull(agent_id)
        if token:
            self._attached[_hash(token)] = agent_id  # in force only once it is stored
        return agent_id, token

    def create_agents(self, room_id, name, provider, profile_name, mode="strict", count=1, model=None, effort=None, lead=False):
        """Human action: `count` agents that differ in nothing but the name: name-1, name-2 and so on, less what is taken. Returns their ids."""
        if type(count) is not int or not 1 <= count <= AT_ONCE:
            raise HubError(f"between 1 and {AT_ONCE} agents can be added at once")
        names = [name]
        if count > 1:
            taken = {n for n, in self.db.execute("SELECT name FROM agents WHERE room_id=?", (room_id,))} if _ref(room_id) else ()
            names = [n for i in range(1, len(taken) + count + 1) if (n := f"{name}-{i}") not in taken][:count]
            for one in names:  # the longest is the last: refused before the first is made
                if not NAME.fullmatch(one):
                    raise HubError(f"bad agent {one!r}")
        return [self.create_agent(room_id, one, provider, profile_name, mode, "spawned", model, effort, lead)[0] for one in names]

    def _mode_of(self, a):
        """An agent's mode as the human chose it: one of MODES, or TURBO."""
        return TURBO if self.choices.get(a["id"], {}).get(TURBO) else a["permission_mode"]

    def _own(self, mode):
        """What an agent's program is started with. It knows only MODES, and a real one with Turbo needs no rights: its work is done in the sandbox."""
        return mode if mode != TURBO else "read-only" if self.live else "workspace"

    def no_turbo(self, room_id):
        """Why no agent in this room can have Turbo now, or None. A simulated one can have it anywhere, a real one only in the sandbox, which has to
        hold (§10.4)."""
        if not self.live:
            return None
        if not fence.MAC:
            return "with the real AIs on, Turbo needs the sandbox, and that is a part of macOS"
        if not self.wall_tried:
            return "Agent Room is still trying out its sandbox. That takes a few seconds"
        why = "it could not be tried" if self._wall.cancelled() or self._wall.exception() else self._wall.result()
        if why:
            return f"the sandbox does not hold on this Mac: {why}"
        return None if self._project(room_id)[1] else ("with the real AIs on, Turbo needs a project with git: each agent works in a copy of its own and "
                                                       "hands over commits. Run git init in the project and commit, then make a new room for it, with another name")

    def _may_turbo(self, room_id, provider):
        self._room(room_id)
        why = self.no_turbo(room_id)
        if not why and self.live and provider not in ("claude", "codex"):
            why = "with the real AIs on, only Claude Code and Codex can have Turbo"
        if why:
            if self.live and fence.MAC:
                again = self.wall_tried and self._wall
                self.try_wall()  # the human wants it, and this Mac may only have been too busy
                why += ". It is being tried again: ask once more in a few seconds" if again and self._wall is not again else ""
            raise HubError(why)

    def _may_leave_the_sandbox(self):
        """The three other modes ask the human, but a yes given too fast, or a file that is read without asking, would be this whole Mac's."""
        if self.only_turbo:
            raise HubError("this Mac account is an administrator's: here a real AI works only with Turbo, in the sandbox. "
                           "Choose Turbo as its access level, or use a standard account")

    @property
    def wall_tried(self):
        """Whether it is known by now if the sandbox holds."""
        return self._wall is not None and self._wall.done()

    def _boxed(self, a):
        """Whether this agent works in the sandbox, in a copy of the project of its own (§10.4)."""
        return "box" in self.choices.get(a["id"], {})

    def set_mode(self, agent_id, mode):
        """Human action: what an agent can do on its own from now on. Its program knows only MODES, and those from its start on."""
        self._open()
        a = self.agent(agent_id)
        if mode not in (*MODES, TURBO) or a["kind"] != "spawned":
            raise HubError(f"bad mode {mode!r} for {a['name']}")
        if mode == self._mode_of(a):
            return
        if a["worktree_path"] and (self._boxed(a) or self.live and mode == TURBO):  # what an agent wrote in one is not safe in the other
            raise HubError(f"{a['name']} keeps the access that it has: with the real AIs on, one with Turbo works in a copy of its own and the others "
                           "do not. Add a new agent instead")
        if mode == TURBO:
            self._may_turbo(a["room_id"], a["provider"])
        else:
            self._may_leave_the_sandbox()
        own = self._own(mode)
        if (own != a["permission_mode"] or self.live and TURBO in (mode, self._mode_of(a))) and (agent_id in self.launches or not a["exit_confirmed"]):
            raise HubError(f"stop {a['name']} first: its program works with the access that it was started with")
        choice = {k: v for k, v in self.choices.get(agent_id, {}).items() if k not in (TURBO, "box")} | (
            {} if mode != TURBO else {TURBO: True, "box": ""} if self.live else {TURBO: True})
        with self._tx():
            self._write("UPDATE agents SET permission_mode=? WHERE id=?", (own, agent_id))
            self._keep_choice(agent_id, choice)

    def add_agents(self, agent_id, name, count=1):
        """A lead's own action: more agents like itself, but none that leads. They start by themselves. Returns their names."""
        self._open()
        a = self._permit(self.agent(agent_id), "add_agents", {"name": name, "count": count})
        choice = self.choices.get(agent_id, {})
        if not choice.get("lead"):
            raise HubError("only an agent that the human made a lead can add others")
        active = self.db.execute(f"SELECT COUNT(*) FROM agents WHERE room_id=? AND state IN {ACTIVE}", (a["room_id"],)).fetchone()[0]
        if type(count) is int and active + count > TEAM:
            raise HubError(f"{active} agents are running in this room, and a lead can bring it to {TEAM}")
        ids = self.create_agents(a["room_id"], name, a["provider"], a["profile_name"], self._mode_of(a), count,
                                 choice.get("model"), choice.get("effort"))
        names = [self.agent(new)["name"] for new in ids]
        self._system(a["room_id"], f"{a['name']} added {', '.join(names)}.")
        self.start_agents(ids)
        return names

    def start_agents(self, agent_ids):
        """Start these, and wait for none of them: each can take a minute, and a browser has only six connections for all that it asks."""
        self._open()
        for agent_id in [self.agent(agent_id)["id"] for agent_id in agent_ids]:
            self._background(self._start_added(agent_id))

    async def _start_added(self, agent_id):
        with suppress(HubError):  # why is in the agent's row, for the human, and its state is what the lead can read
            await self.start_agent(agent_id)

    def issue_attach_token(self, agent_id):
        """Human action: give an attached agent a new token. Any earlier one stops working. Shown once."""
        token = _new_token()
        self._unseat(agent_id, "UPDATE agents SET attach_token_hash=?, state='attached', state_reason=NULL WHERE id=?",
                     _hash(token))
        self._attached[_hash(token)] = agent_id  # in force only once it is stored
        return token

    def revoke_attach_token(self, agent_id):
        """Human action: cut an attached session off. If that cannot be stored it raises, the session stays
        cut off in this hub, and close() stores it or refuses to finish (§7)."""
        self._unseat(agent_id, "UPDATE agents SET attach_token_hash=NULL, state='stopped', "
                               "state_reason='attach token revoked by the human' WHERE id=?")

    def _unseat(self, agent_id, record, *values):
        """Take an attached agent's token out of force, then record that.

        In memory and before anything is read, so that neither a failed read nor a failed write can
        keep the token alive (§7). Nothing is kept about a revocation that could not be stored:
        close() brings the table in line with the tokens that are in force, whichever those are.
        """
        self._open()
        if not _ref(agent_id):
            raise HubError(f"no agent {agent_id!r}")
        for h in [h for h, held_by in self._attached.items() if held_by == agent_id]:
            del self._attached[h]
        if self.agent(agent_id)["kind"] != "attached":
            raise HubError("only attached agents have attach tokens")
        self._write(record, (*values, agent_id))
        if not self._holds("agents", agent_id, attach_token_hash=values[0] if values else None):
            raise sqlite3.IntegrityError("the attach token on record is not the one that was written")

    # ---- launches: start, verify, fence, stop (§9) -----------------------------------------

    async def start_agent(self, agent_id):
        """Human action. Runs the agent only if its CLI reports the expected permission settings."""
        self._open()
        a = self.agent(agent_id)
        unconfirmed = agent_id in self.launches or not a["exit_confirmed"]
        if a["kind"] != "spawned" or a["state"] in ACTIVE or unconfirmed:
            raise HubError(f"agent {a['name']} cannot be started from state {a['state']}"
                           + (" (its last stop is unconfirmed)" if unconfirmed else ""))
        token = _new_token()
        try:
            if a["profile_id"] != self._locked_profile_id(a["provider"]):
                raise HubError(f"agent {a['name']} is bound to {a['provider']}/{a['profile_name']}, "
                               "which is no longer the authorized account; create a new agent")
            if self._boxed(a):
                if not self.live:
                    raise HubError(f"{a['name']} works in the sandbox with a real AI: turn the real AIs on to start it")
                self._may_turbo(a["room_id"], a["provider"])
            else:
                self._may_leave_the_sandbox()
            try:
                launch = Launch(agent_id, self.adapter_factory(self, a), token)
            except Exception as e:  # nothing is registered yet
                log.error("agent %s has no adapter: %s", a["name"], scrub(repr(e)))
                off = type(e).__name__ == "LiveProvidersDisabled" and not self.live
                raise HubError("the real AIs are off: turn them on to start it" if off else f"agent {a['name']} failed to start ({type(e).__name__})") from None
        except HubError as e:  # nobody may be waiting for this answer, so its row says it too
            self._set_state(agent_id, a["state"], str(e))
            raise
        launch.ponytail = None if a["provider_session_id"] else self.level(a["room_id"])  # both programs go on with what a conversation began with
        self.launches[agent_id] = launch            # owned before the first await
        self.tokens[launch.token_hash] = agent_id   # CLIs connect to MCP while starting; tools need caller()
        halted = HubError(f"agent {a['name']} was halted while starting")
        try:  # one cleanup scope from registration on: whatever fails in it ends the launch through _end()
            self._set_state(agent_id, "starting", exit_confirmed=0)  # the account is reserved before a process exists
            launch.starter = asyncio.create_task(self._bring_up(launch, a,
                mode=a["permission_mode"], resume_id=a["provider_session_id"], token=token, base_url=self.base_url,
                emit=partial(self.emit, agent_id, launch=launch),
                ask=partial(self.request_permission, agent_id, asking=launch)))
            reported = await launch.starter
            if asyncio.current_task().cancelling():  # our caller was cancelled and the adapter swallowed it
                raise asyncio.CancelledError
            problem = _config_problem(launch.adapter.expected_config(a["permission_mode"]), reported)
            if launch.halted or self.launches.get(agent_id) is not launch:
                raise halted
            if not problem and a["profile_id"] != self._locked_profile_id(a["provider"]):
                problem = "the account lock changed during startup"
            if not problem:
                self._set_state(agent_id, "idle")  # recorded first: a launch is verified only once that is stored
                launch.verified = True
                self.adapters[agent_id] = launch.adapter
                await self._kick(agent_id)  # in the scope too: a start cancelled at its last await ends its launch
                if launch.halted:  # fenced during that await (its first turn failed, a violation, a stop)
                    raise halted
        except asyncio.CancelledError:
            if not launch.halted:  # else a stop, refusal or shutdown cancelled the start and confirms the exit
                await asyncio.shield(self._end(launch, "stopped", "start cancelled"))
            if asyncio.current_task().cancelling():
                raise              # our caller was cancelled: cleaned up first, now let it propagate
            raise halted from None
        except git.GitError as e:  # about its worktree, in words for the human
            if launch.halted:
                raise halted from None
            await asyncio.shield(self._end(launch, "stopped", f"start failed: {e}"))
            raise HubError(f"agent {a['name']} failed to start: {e}") from None
        except Exception as e:
            if launch.halted:
                raise halted from None
            log.error("agent %s failed to start: %s", a["name"], scrub(repr(e)))
            await asyncio.shield(self._end(launch, "stopped", f"start failed ({type(e).__name__})"))
            raise HubError(f"agent {a['name']} failed to start ({type(e).__name__})") from None
        if problem:
            reason = "native permission enforcement not verified: " + problem
            await asyncio.shield(self._end(launch, "refused", reason))
            raise HubError(reason)

    def _project(self, room_id):
        """A room's project folder, and whether its agents work in git worktrees."""
        path, repository = self.db.execute("SELECT project_path, repository FROM rooms WHERE id=?", (room_id,)).fetchone()
        return (os.path.abspath(os.path.expanduser(path)), True) if repository else (path, False)

    def _workdir(self, a):
        """The folder an agent's CLI works in: its own worktree, also before that has been made, or the shared project."""
        project, repository = self._project(a["room_id"])
        room = self.db.execute("SELECT name FROM rooms WHERE id=?", (a["room_id"],)).fetchone()[0]
        return a["worktree_path"] or (git.place(self.home, room, a["name"]) if repository else project)

    async def _bring_up(self, launch, a, **how):
        """A launch's start, in the one task that ending the launch cancels: first the agent's worktree, then its CLI."""
        project, repository = self._project(a["room_id"])
        path = self._workdir(a)
        if not repository:
            _one_project(project, git.GitError)
        if a["worktree_path"] and not (os.path.isdir(path) and os.path.realpath(path) == path):
            raise git.GitError(f"its worktree {path} is gone, or a link leads elsewhere from there" + (
                "; its commits are still on the branch " + a["branch"] if a["branch"] else ""))
        if a["worktree_path"] and not a["branch"] and not self._boxed(a):  # the file `choices` is lost: outside the sandbox git would do there what the agent wrote
            raise git.GitError("its folder is a copy for the sandbox, and Agent Room no longer knows what that was made from. Add a new agent")
        if self._boxed(a) and not a["worktree_path"]:
            def record(base):
                with self._tx():
                    self._write("UPDATE agents SET worktree_path=? WHERE id=?", (path, a["id"]))
                    self._keep_choice(a["id"], {**self.choices[a["id"]], "box": base})
            await git.make_copy(self.home, project, path, self.branch({**a, "worktree_path": path}), record)
        elif repository and not a["worktree_path"]:
            branch = "room/" + "/".join(Path(path).parts[-2:])
            await git.make_worktree(self.home, project, path, branch, record=lambda: self._write(
                "UPDATE agents SET worktree_path=?, branch=? WHERE id=?", (path, branch, a["id"])))
        return await launch.adapter.start(**how)

    def _boxes(self, room_id):
        """A room's agents that have a copy of their own."""
        return [a for n in self.choices if (a := self.db.execute("SELECT * FROM agents WHERE id=? AND room_id=? AND worktree_path IS NOT NULL",
                                                                 (n, room_id)).fetchone()) and self._boxed(a)]

    def branch(self, a):
        """The branch of an agent's work. That of one in the sandbox is not in the project until the human wants it there."""
        return a["branch"] or (f"room/{'/'.join(Path(a['worktree_path']).parts[-2:])}" if a["worktree_path"] else None)

    async def _head(self, a, name="HEAD"):
        """The commit that an agent's own folder is on. For one in the sandbox also any other that `name` is there."""
        project = self._project(a["room_id"])[0]
        if self._boxed(a):
            try:  # git does there what the agent wrote
                await self._walled()
            except fence.NoFence as e:
                raise git.GitError(str(e)) from None
            return await git.take(self.home, project, a["worktree_path"], name, self.choices[a["id"]]["box"])
        return await git.head(self.home, project, a["branch"])

    async def stop_agent(self, agent_id, reason="stopped by the human"):
        """Human action. Returns once the adapter has confirmed the stop; raises if it did not."""
        if type(agent_id) is not int:  # as in agent(): the text '1' is not the key of launch 1
            raise HubError(f"no agent {agent_id!r}")
        self._relaunch.discard(agent_id)  # also between an interrupted launch and the next one
        launch = self.launches.get(agent_id)
        if launch is None:  # nothing to stop; that is only fine for an agent that is known to be stopped
            a = self.agent(agent_id)
            if a["kind"] != "spawned":
                raise HubError(f"agent {a['name']} is an attached session; it is cut off by revoking its token")
            if not a["exit_confirmed"]:
                raise HubError(f"agent {a['name']} was left unconfirmed by an earlier hub, and this hub has no launch "
                               "of it to stop; confirm that it stopped once its process is gone")
        elif not await asyncio.shield(self._end(launch, "stopped", reason)):
            raise HubError(f"agent {self.agent(agent_id)['name']} did not confirm it stopped; "
                           "its account stays reserved. Stop it again to retry.")
        elif launch.left:
            raise HubError(launch.left)

    async def interrupt_agent(self, agent_id):
        """Human action: end the agent's running turn. What it asked for is withdrawn first, in memory (§7).

        Codex and Antigravity then go idle in the same process. Claude Code's interrupt is a SIGINT, which ends
        the process (§3.1), so it is started again and resumes its session: but only after that very exit, and
        not if the agent was stopped, refused or shut down meanwhile. Raises if the turn did not end; the agent
        then keeps running and can be stopped. Raises too, once it is over, if a command that the agent had started may
        still run.
        """
        if (launch := self.launches.get(agent_id)) and launch.child:
            await launch.child.last_look()  # before all else: the CLI may exit at it, and then nothing shows what it had started
        self._open()
        a = self.agent(agent_id)
        launch, exits = self.launches.get(agent_id), a["provider"] == "claude"
        if launch and launch.job and a["state"] == "idle":  # between two turns of its task, or while its work is tested: that ends, and there is no turn to end
            for run in self._runs.values():
                run.told = run.told and run.launch is not launch
            return self._withdraw(launch, INTERRUPTED)
        if a["state"] != "running" or launch is None or not launch.verified or launch.halted:
            raise HubError(f"agent {a['name']} has no turn to interrupt")
        if launch.interrupting or (exits and launch.offering):  # ended before it took the turn, it would be offered it again
            raise HubError(f"agent {a['name']} is " + ("being interrupted already" if launch.interrupting else
                                                       "only being handed its turn; try again in a moment"))
        launch.interrupting, problem, child = True, None, launch.child
        launch.interrupts += 1
        self._withdraw(launch, INTERRUPTED)
        try:
            for rid in list(launch.requests):
                self._deny(rid, INTERRUPTED, "expired")
            async with asyncio.timeout(INTERRUPT_TIMEOUT):
                await launch.adapter.interrupt()
                while not (launch.halted or (not exits and self.agent(agent_id)["state"] == "idle")):
                    await asyncio.sleep(0.05)
        except TimeoutError:
            problem = f"did not end its turn within {INTERRUPT_TIMEOUT} seconds"
        except Exception as e:
            log.error("agent %s was not interrupted: %s", a["name"], scrub(repr(e)))
            problem = f"did not take the interrupt ({type(e).__name__})"
        finally:
            try:  # `timeout`, for one, takes a command out of the reach of a CLI that goes on
                left = await child.end_commands() if child and not launch.halted else ""
            finally:
                launch.interrupting = False
        if launch.halted:
            if exits and agent_id in self._relaunch and launch.ending and await asyncio.shield(launch.ending) \
                    and agent_id in self._relaunch:  # asked again: a stop that came meanwhile is the human's last word
                self._relaunch.discard(agent_id)
                await self.start_agent(agent_id)
            if not (launch.ending and await asyncio.shield(launch.ending)):
                raise HubError(f"agent {a['name']} did not confirm it stopped; its account stays reserved. Stop it to retry.")
            if launch.left:
                raise HubError(launch.left)
            return
        running = self.agent(agent_id)["state"] == "running"  # looked at first: what waited may start a turn of its own
        if left or problem and not running:
            left = self._warn(launch, left or f"its end was not confirmed. Stop {a['name']} to end it")
        await self._kick(agent_id)  # what was held back meanwhile
        if problem and running:
            raise HubError(f"agent {a['name']} {problem}; it keeps running. Try again, or stop it.")
        if left:
            raise HubError(left)

    def _warn(self, launch, left):
        """What this launch had started may still run: say so in the room, where it stays. Returns the words for whoever pressed the button."""
        a = self.agent(launch.agent_id)
        text = f"A command that {a['name']} started may still be running on this computer: {left}."
        log.error("%s", text)
        self._best_effort("that a command may still be running", self._system, a["room_id"], text)
        return text

    def _end(self, launch, final, reason):
        """Fence a launch at once and return the one task that confirms its exit.

        Fencing happens in memory and cannot fail: when this returns the launch has no token, is
        delivered nothing, has no pending approvals, and its events are ignored. Recording that
        comes after and is best effort. Only the cleanup is deferred: its tasks and its process.
        """
        self._relaunch.discard(launch.agent_id)  # whatever ends a launch means it to stay ended (see emit for the one exception)
        fenced_here = not launch.halted
        if fenced_here:
            launch.halted, launch.final, launch.reason = True, final, reason
            self.tokens.pop(launch.token_hash, None)
            if self.adapters.get(launch.agent_id) is launch.adapter:
                del self.adapters[launch.agent_id]
        if launch.ending is None or launch.ending.cancelled():
            launch.ending = self._background(self._confirm_exit(launch))
        if fenced_here:
            self._withdraw(launch, f"agent {final}")
            for rid in list(launch.requests):
                self._deny(rid, f"agent {final}")
            self._best_effort("that a launch ended", self._record_end, launch)
        return launch.ending

    def _record_end(self, launch):
        self._set_state(launch.agent_id, "refused" if launch.final == "refused" else "stopping", launch.reason)
        if launch.final == "refused":
            a = self.agent(launch.agent_id)
            self._system(a["room_id"], f"{a['name']} refused: {launch.reason}")

    async def _confirm_exit(self, launch):
        """Stop a fenced launch's adapter. Only a stop that is confirmed and recorded releases its account."""
        owned = [t for t in (launch.starter, launch.delivery, *launch.commands) if t]  # a start that failed early has no starter
        for task in owned:
            task.cancel()
        if owned:  # bounded: an adapter that ignores the cancellation is stopped all the same
            await asyncio.wait(owned, timeout=STOP_TIMEOUT)
        try:
            await launch.adapter.stop()
            self._set_state(launch.agent_id, launch.final, launch.reason, exit_confirmed=1)
        except BaseException as e:
            launch.ending = None  # the handle is kept so the stop can be retried
            if not _failed(e):
                raise
            log.error("agent %s was not confirmed stopped (%s); its account stays reserved",
                      launch.agent_id, scrub(repr(e)))
            self._best_effort("a failed stop", self._set_state, launch.agent_id,
                              "refused" if launch.final == "refused" else "stopping",
                              f"stop failed ({type(e).__name__}), the process may still be running; {launch.reason}")
            return False
        if self.launches.get(launch.agent_id) is launch:
            del self.launches[launch.agent_id]
        if launch.child and launch.child.left:
            launch.left = self._warn(launch, launch.child.left)
        return True

    def _set_state(self, agent_id, state, reason=None, exit_confirmed=None):
        """The one place an agent's state is written. The reason is scrubbed here, whoever supplied it."""
        self._write("UPDATE agents SET state=?, state_reason=?, exit_confirmed=COALESCE(?, exit_confirmed) "
                    "WHERE id=?", (state, _reason(reason), exit_confirmed, agent_id))
        if not self._holds("agents", agent_id, state=state, **({} if exit_confirmed is None else {"exit_confirmed": exit_confirmed})):
            raise sqlite3.IntegrityError("an agent's state is not on record as it was written")
        if state == "running":
            self._began.setdefault(agent_id, time.monotonic())
        elif (began := self._began.pop(agent_id, None)) is not None:  # a turn is over
            took = {"type": "usage", "usage": {"duration_ms": round((time.monotonic() - began) * 1000)}}
            try:
                self.db.execute("INSERT INTO events(agent_id, type, payload_json) VALUES (?,'usage',?)", (agent_id, json.dumps(took)))
                self._count(agent_id, took)
            except sqlite3.Error as e:  # a time that is missing in a sum: no reason to end an agent
                log.error("storage: could not record how long a turn of agent %s took (%s)", agent_id, type(e).__name__)

    # ---- adapter events --------------------------------------------------------------------

    async def emit(self, agent_id, event, launch=None):
        """Called by adapters, which pass the launch they belong to.

        An event is acted on only for the agent's current, unfenced launch, so a launch that outlives
        its stop cannot touch the next one. Only the allowlisted part of an event is stored (§7).
        A violation or an exit fences the launch before anything is stored. A storage failure is
        never raised into the adapter: the hub ends a launch it cannot keep a record of.
        An event that carries a `ref` (§9) is a replay if the agent already has a record of its type with
        that ref, from this launch or an earlier one: nothing is stored or acted on. So each record of an
        item is made once, and one that was never made (a violation after its tool record) is made now.
        """
        current = self.launches.get(agent_id)
        if self.closing or current is None or current.halted or launch not in (None, current):
            return
        clean = persistable(event)
        if clean is None:
            return
        kind, news = clean["type"], False
        if "ref" in clean and self._reported(agent_id, kind, clean["ref"]):
            return
        if kind == "violation":
            self._end(current, "refused", ("unsupervised action: " + clean["detail"]).rstrip(": "))
        elif kind == "exit":
            interrupted = current.interrupting
            self._end(current, "stopped", ("CLI exited: " + clean["detail"]).rstrip(": "))
            if interrupted:
                self._relaunch.add(agent_id)
        try:
            with self._tx():  # the event and what it changes in the room are stored together
                self._write("INSERT INTO events(agent_id, type, payload_json) VALUES (?,?,?)",
                            (agent_id, kind, json.dumps(clean)))
                if kind == "session":
                    self.db.execute("UPDATE agents SET provider_session_id=? WHERE id=?", (clean["session_id"], agent_id))
                elif kind == "exit" and current.verified and not interrupted:
                    a = self.agent(agent_id)
                    self._system(a["room_id"], f"{a['name']} stopped by itself ({clean['detail']}). Start it again, then tell it to go on.")
                elif kind in ("violation", "exit"):
                    pass  # acted on above
                elif not current.verified:
                    return  # an unverified launch has no effect on the room
                elif kind == "state":
                    news = self.agent(agent_id)["state"] != clean["state"]
                    self._set_state(agent_id, clean["state"])
                elif kind == "text":
                    self._insert_message(self.agent(agent_id)["room_id"], agent_id, "agent", "chat", None, clean["text"])
                elif kind == "reasoning":
                    self._insert_message(self.agent(agent_id)["room_id"], agent_id, "agent", "reasoning", "provider",
                                         json.dumps({"summary": clean["text"]}))
        except Exception as e:
            log.error("storage: could not record a %s event of agent %s (%s)", kind, agent_id, type(e).__name__)
            self._end(current, "stopped", f"storage failure ({type(e).__name__})")
            return
        if kind in ("session", "usage"):
            self._count(agent_id, clean)
        # Going idle offers the inbox again, if that is news: not while a turn is being offered, and not when the
        # hub itself put the agent back to idle after a refused turn. Else refusing would be a loop without a human.
        if kind == "state" and clean["state"] == "idle" and news and not current.offering:
            await self._kick(agent_id)
            if current.job:
                current.job["news"].set()

    def _reported(self, agent_id, kind, ref):
        """Whether the agent's events hold a record of this type with this ref. A read that fails is a no: report
        it again.
        shortcut: scans the agent's events for each identified record; index it if event volume makes that slow."""
        try:
            return self.db.execute("SELECT 1 FROM events WHERE agent_id=? AND type=? AND json_extract(payload_json, "
                                   "'$.ref')=? LIMIT 1", (agent_id, kind, ref)).fetchone() is not None
        except Exception as e:
            log.error("storage: could not read the %s records of agent %s (%s)", kind, agent_id, type(e).__name__)
            return False

    # ---- messages and routing (§4) -----------------------------------------------------------

    def _insert_message(self, room_id, sender_id, sender_kind, kind, source, body):
        row = (room_id, sender_id, sender_kind, kind, source, scrub(body))
        if kind == "reasoning":  # JSON whose values were sanitized one by one: as text, a pattern could cut across its fields
            row = (*row[:5], body)
        return self._write(
            "INSERT INTO messages(room_id, sender_agent_id, sender_kind, kind, source, body) VALUES (?,?,?,?,?,?)",
            row).lastrowid

    def _system(self, room_id, text):
        return self._insert_message(room_id, None, "hub", "system", None, text)

    def _members(self, room_id):
        return [r[0] for r in self.db.execute("SELECT id FROM agents WHERE room_id=? ORDER BY id", (room_id,))]

    async def post(self, room_id, sender_id, to, text, later=False):
        """Send a chat message and return its id once it is stored.

        sender_id None means the human, whose message joins a running turn unless it is for `later`: then it waits for the end of
        that turn. `to`: agent names, "all", "human". Delivery runs in its own
        task per recipient, so a slow or failing recipient never holds the sender up (§4).
        """
        self._open()
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            raise HubError(f"message text must be 1..{MAX_TEXT} characters")
        to = [to] if isinstance(to, str) else to
        if not isinstance(to, (list, tuple)) or not to or not all(isinstance(n, str) for n in to):
            raise HubError("recipients must be agent names, \"all\" or \"human\"")
        self._room(room_id)
        if sender_id is not None and self.agent(sender_id)["room_id"] != room_id:
            raise HubError("the sender is not a member of that room")
        if sender_id is not None:  # an agent's message is a room tool call, and is judged as one
            self._permit(self.agent(sender_id), "send_message", {"to": list(to), "text": text})
        peers = {r["name"]: r["id"] for r in self.db.execute(
            "SELECT id, name FROM agents WHERE room_id=? AND id IS NOT ?", (room_id, sender_id))}
        unknown = set(to) - set(peers) - {"all", "human"}
        if unknown:
            raise HubError(f"unknown recipient(s): {sorted(unknown)}; members: {sorted(peers)}")
        targets = list(peers.values()) if "all" in to else list(dict.fromkeys(peers[n] for n in to if n in peers))
        mid, targets = self._store(room_id, sender_id, targets, text, later)
        await self._kick(*targets)
        return mid

    def _store(self, room_id, sender_id, targets, text, later=False):
        """A chat message with its deliveries. Returns its id, and whose inboxes are to be looked at now."""
        with self._tx():  # the message, every delivery and the budget reset land together or not at all
            mid = self._insert_message(room_id, sender_id, "agent" if sender_id else "human", "chat", None, text)
            if later is True:  # kept in memory only: after a restart no turn is running
                self._later.add(mid)
            self._write("INSERT INTO deliveries(message_id, agent_id) VALUES (?,?)", [(mid, t) for t in targets], len(targets))
            if sender_id is None:  # a human message resets the loop guard
                self._write("UPDATE rooms SET auto_turns_left=auto_turn_budget, paused=0 WHERE id=?", (room_id,))
        if sender_id is None:
            self._reset(room_id)
            targets = self._members(room_id)  # the reset also releases what the pause was holding
        return mid, targets

    def _queued(self, agent_id):
        coming = launch.coming if (launch := self.launches.get(agent_id)) else ()  # those it would otherwise read twice
        return [r for r in self.db.execute(
            "SELECT m.*, s.name AS sender_name FROM deliveries d JOIN messages m ON m.id=d.message_id "
            "LEFT JOIN agents s ON s.id=m.sender_agent_id WHERE d.agent_id=? AND d.state='queued' ORDER BY m.id",
            (agent_id,)) if r["id"] not in coming]

    def _mark_delivered(self, agent_id, rows):
        self._write(
            "UPDATE deliveries SET state='delivered', delivered_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
            "WHERE message_id=? AND agent_id=?", [(r["id"], agent_id) for r in rows], len(rows))

    async def resume_room(self, room_id):
        """Human action: continue a room the loop guard paused."""
        self._open()
        self._room(room_id)
        self._write("UPDATE rooms SET auto_turns_left=auto_turn_budget, paused=0 WHERE id=?", (room_id,))
        self._reset(room_id)
        await self._kick(*self._members(room_id))

    def _reset(self, room_id):
        """A human reset the budget (already stored): credits reserved before it are not returned into it."""
        self._resets[room_id] += 1
        self._held.pop(room_id, None)

    def _release(self, agent_id, room_id, rows):
        """The one pause policy, for push and pull alike (§4): which queued rows may be handed over now.

        Handing an agent messages written by other agents costs one turn credit, and so does what the hub tells it, such as
        the result of a verification: an agent that asks for the next one each time would never stop. Only while it is on a
        task that the human keeps it going on are the hub's own free: that task has its own limit, the clock. Without a credit
        the room pauses and those messages stay queued. Returns (rows, reservation to refund).
        Callers run it in the transaction that records the hand-over.
        """
        launch = self.launches.get(agent_id)

        def costs(r):
            return r["sender_kind"] == "agent" or r["sender_kind"] == "hub" and not (launch and launch.job)
        if not any(map(costs, rows)):
            return rows, None
        credit, paused = self.db.execute("SELECT auto_turns_left, paused FROM rooms WHERE id=?", (room_id,)).fetchone()
        if credit > 0 and not paused:  # read first: a debit that stored nothing is a failed write, not an empty budget
            self._write("UPDATE rooms SET auto_turns_left=auto_turns_left-1 WHERE id=?", (room_id,))
            if not self._holds("rooms", room_id, auto_turns_left=credit - 1):
                raise sqlite3.IntegrityError("a turn credit is not on record as spent")
            return rows, self._resets[room_id]
        if not paused:
            self._write("UPDATE rooms SET paused=1 WHERE id=?", (room_id,))
            self._system(room_id, "Paused: agents used the turn budget without a human message. "
                                  "Send a message or resume the room to continue.")
        return [r for r in rows if not costs(r)], None

    def _refund(self, room_id):
        """Return a credit that was reserved for a turn nobody received.

        A room that paused for want of that credit continues, and the inboxes the pause turned away
        are offered it once. A recipient that keeps failing is therefore not retried in a loop: it
        is offered its messages again at the next message, a resume, or when it next goes idle (§4).
        """
        with self._tx():
            paused = self.db.execute("SELECT paused FROM rooms WHERE id=?", (room_id,)).fetchone()
            self._write("UPDATE rooms SET auto_turns_left=MIN(auto_turns_left+1, auto_turn_budget), paused=0 "
                        "WHERE id=?", (room_id,))
            if paused and paused[0]:
                self._system(room_id, "Continuing: a turn that was not delivered returned its credit.")
        for agent_id in sorted(self._held.pop(room_id, ())):
            self._deliver_soon(agent_id)

    async def _kick(self, *agent_ids):
        """Start each inbox's delivery task, then yield once.

        A fast adapter has accepted by the time the caller continues; a slow one is never waited for.
        """
        if any([self._deliver_soon(agent_id) for agent_id in agent_ids]):
            await asyncio.sleep(0)

    def _deliver_soon(self, agent_id):
        if agent_id not in self.adapters:
            return False  # attached, stopped, starting and fenced agents are never pushed to
        launch = self.launches[agent_id]
        if launch in self._delivering:
            self._delivering[launch] = True  # its one delivery task will look again
        else:
            self._delivering[launch] = False
            launch.delivery = self._background(self._deliver(launch))
            # A task cancelled before it ever ran reaches no `finally`: its slot is freed here instead.
            launch.delivery.add_done_callback(
                lambda task: launch.delivery is task and self._delivering.pop(launch, None))
        return True

    async def _deliver(self, launch):
        """The one delivery task of a launch. It owns acknowledgement, failure and cancellation.

        It belongs to the launch, not to the agent: fencing cancels it, and the next launch of the
        same agent starts its own, whatever the old one is still waiting for. If what became of a
        delivery cannot be recorded, the launch is ended: the next start is offered the messages again.
        """
        try:
            again = True
            while again:
                self._delivering[launch] = False
                await self._pump(launch)
                again = self._delivering[launch]
        except Exception as e:
            log.error("storage: could not record a delivery to agent %s (%s)", launch.agent_id, scrub(repr(e)))
            self._end(launch, "stopped", f"storage failure ({type(e).__name__})")
        finally:
            del self._delivering[launch]  # at once, so the next message starts a new task instead of flagging this one

    async def _pump(self, launch):
        """Hand an agent its inbox: a new turn when idle; only human messages join a running turn.

        A credit is spent only by a turn that is recorded as delivered: a send that fails, or that
        is cut short because the launch was fenced, returns it.
        """
        if not launch.verified or launch.halted or launch.interrupting:
            return
        agent_id = launch.agent_id
        a = self.agent(agent_id)
        if a["state"] not in ("idle", "running"):
            return
        steer = a["state"] == "running"
        rows, reservation = self._queued(agent_id), None
        with self._tx():  # the credit and the turn it pays for are recorded together
            if steer:
                rows = [r for r in rows if r["sender_kind"] == "human" and r["id"] not in self._later]
            else:
                offered = len(rows)
                rows, reservation = self._release(agent_id, a["room_id"], rows)
                if len(rows) < offered:
                    self._held[a["room_id"]].add(agent_id)  # turned away by the pause: first in line for a refund
            if rows and not steer:
                self._set_state(agent_id, "running")
        if not rows:
            return
        accepted, level = False, self.level(a["room_id"])
        launch.offering, launch.coming = not steer, {r["id"] for r in rows if steer}
        try:
            news = [ponytail.rules(level, "CHANGED")] if level != launch.ponytail else []
            await launch.adapter.send("\n\n".join([*news, *(envelope(r) for r in rows)]), steer=steer)
            if not launch.halted:  # a launch fenced mid-send may never run the turn: redeliver on the next start
                accepted, launch.ponytail = True, level
        except BaseException as e:  # by contract send() raises only when the CLI did not accept the turn
            if not _failed(e):
                raise
            log.error("agent %s did not accept a delivery (%s); its messages stay queued", a["name"], scrub(repr(e)))
        finally:  # also when fencing cancelled this task in the middle of the send
            launch.offering, launch.coming = False, set()
            recorded = False
            try:
                if accepted:
                    with self._tx():  # the whole turn or none of it: a turn half on record would never be offered again
                        self._mark_delivered(agent_id, rows)
                    recorded = True
            finally:  # a turn that is not on record as delivered returns its credit, whyever it is not
                if not recorded:
                    if reservation == self._resets[a["room_id"]]:  # unless a human reset the budget meanwhile
                        self._refund(a["room_id"])
                    if not steer and not launch.halted:
                        self._began.pop(agent_id, None)  # it was none
                        self._set_state(agent_id, "idle")

    # ---- room tools (called by the MCP server for an authorized caller) -----------------------

    def _permit(self, a, name, args):
        """Judge a room tool call itself by the broker's policy, so the two cannot disagree (§9).

        A room tool is allowed by default, but the hard denies and every remembered deny bind the
        call exactly as they bind a permission request for it. A refusal is recorded like any other
        denied request. This never waits for the human: no room tool blocks.
        """
        tool = "mcp__room__" + name
        action, subject, clean, problem, args = _identify(tool, args)
        ruled = (False, problem, "builtin") if problem else self._decide_by_rule(a, action, tool, subject, args)
        if ruled and ruled[0] is True:
            return a
        _, reason, by = ruled or (False, "not a room tool", "builtin")
        self._write(
            "INSERT INTO permission_requests(agent_id, tool, subject, input_json, status, decided_by, reason, "
            "decided_at) VALUES (?,?,?,?,'denied',?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
            (a["id"], scrub(tool)[:128], subject, json.dumps(clean), by, _reason(reason)))
        raise HubError(f"denied: {reason}")

    def read_messages(self, agent_id, include_reasoning=False):
        self._open()
        a = self._permit(self.agent(agent_id), "read_messages", {"include_reasoning": include_reasoning})
        with self._tx():  # what is handed over, what it costs and that it was handed over: together or not at all
            reasoning = {}
            for peer in self.db.execute("SELECT id, name FROM agents WHERE room_id=? AND id!=?",
                                        (a["room_id"], agent_id)).fetchall() if include_reasoning else ():
                recent = self.db.execute(
                    "SELECT source, body, created_at FROM messages WHERE sender_agent_id=? AND kind='reasoning' "
                    "ORDER BY id DESC LIMIT ?", (peer["id"], PEER_REASONING)).fetchall()
                reasoning[peer["name"]] = [
                    {"source": r["source"], "at": r["created_at"],
                     **(_bounded(json.loads(r["body"])) if r["source"] == "self" else json.loads(r["body"]))}
                    for r in reversed(recent)]
            # Peers' reasoning is written by other agents too: it is handed over under the same policy as their messages.
            wanted = self._queued(agent_id) + ([REASONING] if any(reasoning.values()) else [])
            rows, _ = self._release(agent_id, a["room_id"], wanted)
            shown, rows = any(r is REASONING for r in rows), [r for r in rows if r is not REASONING]
            self._mark_delivered(agent_id, rows)
            out = {
                "members": [dict(r) for r in self.db.execute(
                    "SELECT a.name, p.provider, a.kind, a.state FROM agents a JOIN profiles p ON p.id=a.profile_id "
                    "WHERE a.room_id=? ORDER BY a.id", (a["room_id"],))],
                "messages": [{"id": r["id"], "from": r["sender_name"] or r["sender_kind"], "role": r["sender_kind"],
                              "text": _body(r), "at": r["created_at"]} for r in rows],
            }
            if include_reasoning:
                out["reasoning"] = reasoning if shown or not any(reasoning.values()) else {}
        return out

    def share_reasoning(self, agent_id, claim, why, evidence=None, assumptions=None, ask=None):
        """Store one structured reasoning record (§5)."""
        self._open()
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
        a = self._permit(self.agent(agent_id), "share_reasoning", {  # as it was sent, not as it was completed
            "claim": claim, "why": why, "evidence": evidence, "assumptions": assumptions, "ask": ask})
        return self._insert_message(a["room_id"], agent_id, "agent", "reasoning", "self", json.dumps(sanitize(record)))

    # ---- the verifier (§10.1) ---------------------------------------------------------------

    def _asker(self, agent_id, room_id, ref):
        """The launch of an agent that may ask for a verification right now. Its call is judged like any room tool's (§9)."""
        a, launch = self._permit(self.agent(agent_id), "request_verification", {"ref": ref}), self.launches.get(agent_id)
        if a["kind"] != "spawned" or a["room_id"] != room_id:
            raise HubError("only an agent that Agent Room started can ask for a verification, and only in its own room")
        if launch is None or not launch.verified or launch.halted or launch.interrupting:
            raise HubError("the agent has been stopped or interrupted")
        return a, launch

    def try_wall(self):
        """Attack the wall (§10.3) in a task of its own. Until it has held once while this hub runs, each time that somebody needs it: a busy Mac may
        only have been too slow."""
        self._open()
        if self._wall is None or self._wall.done() and (self._wall.cancelled() or self._wall.exception() or self._wall.result()):
            self._wall = self._background(fence.holds(self.home))

    async def _walled(self):
        """The hub's own port, for what runs behind the wall, which has to hold first."""
        self.try_wall()
        if why := await asyncio.shield(self._wall):
            raise fence.NoFence(f"the sandbox does not hold: {why}")
        return self.base_url.rpartition(":")[2]

    async def run_command(self, agent_id, command, packages=False):
        """A Turbo agent's own action: a command in its copy of the project, behind the wall (§10.4). Returns the end of what it printed, and how it ended."""
        self._open()
        a, launch = self.agent(agent_id), self.launches.get(agent_id)
        if not self._boxed(a):
            raise HubError("only an agent with Turbo has this, and only with the real AIs on")
        if not isinstance(command, str) or not command.strip() or "\0" in command or type(packages) is not bool:
            raise HubError("say which command to run")
        allowed, reason = await self.request_permission(agent_id, "mcp__room__run", {"command": command, "packages": packages}, own=True)
        if not allowed or launch.halted or launch.interrupting:
            raise HubError(f"denied: {reason}" if not allowed else "the agent has been stopped or interrupted")
        task = self._background(self._in_box(a, launch, command, packages))
        launch.commands.add(task)
        task.add_done_callback(launch.commands.discard)
        try:
            return await task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():  # nobody waits for the answer any more
                raise
            raise HubError("the command was ended, because the agent was stopped or interrupted") from None
        except fence.NoFence as e:
            raise HubError(e) from None
        except OSError as e:
            raise HubError(f"the command could not be started: {e}") from None

    async def _in_box(self, a, launch, command, packages):
        """One command at a time: what one of them leaves running ends with it."""
        async with launch.turn:
            box, port = Path(os.path.realpath(self.home)) / "boxes" / str(a["id"]), await self._walled()
            own = box / "home", box / "tmp"
            git.own_folders(*own)
            env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8", "HOME": str(own[0]), "TMPDIR": str(own[1])}
            code, tail = await git.walled(command, env, a["worktree_path"], RUN_TIMEOUT, None if packages else await fence.listening(port),
                                          (a["worktree_path"], *own), box / "rules", self.home, [Path(a["worktree_path"]).parent])
        said = tail.kept.decode(errors="replace")
        cut = tail.cut or len(said) > RUN_OUTPUT
        return ("(The beginning is left out.)\n" if cut else "") + said[-RUN_OUTPUT:] + (
            f"\n(Ended after {RUN_TIMEOUT // 60} minutes.)" if code is None else f"\n(Exit status {code}.)" if code else "" if said else "(It printed nothing.)")

    async def bring_back(self, agent_id):
        """Human action: give the project what an agent in the sandbox has committed, on a branch of that agent's. The human's files stay as they are."""
        self._open()
        a = self.agent(agent_id)
        if not self._boxed(a) or not a["worktree_path"]:
            raise HubError(f"{a['name']} has no copy of its own")
        branch = self.branch(a)
        try:
            sha = await self._head(a)
            if sha in (None, self.choices[agent_id]["box"]):
                raise HubError(f"{a['name']} has not committed anything yet")
            await git.set_branch(self.home, self._project(a["room_id"])[0], branch, sha)
        except (git.GitError, OSError) as e:
            raise HubError(str(e) if isinstance(e, git.GitError) else f"git could not read this room's project ({type(e).__name__})") from None
        self._open()
        self._system(a["room_id"], f"The work of {a['name']} up to commit {sha[:12]} is in your project now, on the branch {branch}. Your own files are "
                                   "as they were until you merge that branch.")
        return {"branch": branch, "commit": sha}

    # ---- an agent's work on GitHub (§10.5) -------------------------------------------------

    async def _outgoing(self, agent_id):
        """An agent with a folder of its own, its project, and the commit that its work is counted from."""
        self._open()
        a = self.agent(agent_id)
        if not a["worktree_path"]:
            raise HubError(f"{a['name']} has no folder of its own yet" if self._project(a["room_id"])[1] else "this project has no git, so nothing in it can go to GitHub")
        try:
            await self._walled()
            project = self._project(a["room_id"])[0]
            return a, project, self.choices[agent_id]["box"] if self._boxed(a) else await git.base(self.home, project, a["branch"])
        except (git.GitError, fence.NoFence, OSError) as e:
            raise HubError(_why(e)) from None

    def _keep_pull(self, agent_id, pull=None, tree=""):
        self._sent = self._keep("pulls", self._sent, agent_id, pull and {"pull": pull, "tree": tree})

    async def changes(self, agent_id):
        """Human action: what an agent has changed by now, committed or not, and the pull request that already has all of it. Without the sandbox nothing counts:
        the page says so where the human chooses it, and need not for each agent."""
        try:
            await self._walled()
        except fence.NoFence:
            return {"count": 0}
        a, project, base = await self._outgoing(agent_id)
        try:
            found = await github.changes(self.home, a["worktree_path"], base, None if self._boxed(a) else project)
        except (git.GitError, OSError) as e:
            raise HubError(_why(e)) from None
        sent = self._sent.get(agent_id, {})
        return {**found, "pull": sent.get("pull"), "new": found["tree"] != sent.get("tree")}

    async def prepare_pull(self, agent_id):
        """Human action: commit what an agent in the sandbox has not, and say what a pull request of its work would hold. Nothing goes out. Without "repo" in the answer,
        the human has to connect GitHub first, or with another account: then "why" says so. "open": there is more that an agent outside the sandbox has not committed."""
        async with self._outward[agent_id]:
            a, project, base = await self._outgoing(agent_id)
            try:
                place, me = await github.place(self.home, project), await github.who(self.home)
                if not me:
                    return {}
                if self.agent(agent_id)["state"] == "running":
                    raise HubError(f"{a['name']} is still at work. Wait until it is done, or interrupt it")
                if self._boxed(a):
                    await github.commit_all(self.home, a["worktree_path"], a["name"])
                sha = await self._head(a)
                if sha in (None, base):
                    raise HubError(f"{a['name']} has not changed anything yet" if self._boxed(a) else f"{a['name']} has committed nothing that your project has not. Ask it to commit its work")
                offer = self._offers[agent_id] = await github.look(self.home, me, project, place, self.branch(a), base, sha)
                self._keep_pull(agent_id, offer["pull"], offer["tree"] if offer["pull"] and offer["pull"]["commit"] == sha else "")
                return {**offer, "open": not self._boxed(a) and (await github.changes(self.home, a["worktree_path"], base, project))["tree"] != offer["tree"]}
            except github.NotSignedIn as e:
                return {"why": str(e)}
            except (git.GitError, OSError) as e:
                raise HubError(_why(e)) from None

    async def open_pull(self, agent_id, repo, base, commit, title, text=""):
        """Human action: push the commit that they have just been shown to where they have been shown, and open its pull request."""
        async with self._outward[agent_id]:
            self._open()
            a = self.agent(agent_id)
            offer = self._offers.get(agent_id, {})
            if not commit or (repo, base, commit) != tuple(offer.get(k) for k in ("repo", "base", "commit")):
                raise HubError("this is not what you were shown last. Look at it again first")
            if not isinstance(title, str) or not title.strip() or len(title) > 250 or not isinstance(text, str) or len(text) > 60_000:
                raise HubError("a pull request needs a title of 250 characters at most")
            try:
                pull = await github.send(self.home, self._project(a["room_id"])[0], offer, title.strip(), text)
            except (git.GitError, OSError) as e:
                self._system(a["room_id"], f"The work of {a['name']} did not get into a pull request: {_why(e)}")  # the human may have closed the dialog
                raise HubError(_why(e)) from None
            self._offers.pop(agent_id, None)
            self._keep_pull(agent_id, pull, offer["tree"])
            self._open()
            self._system(a["room_id"], f"The work of {a['name']} up to commit {commit[:12]} is on GitHub, in pull request #{pull['number']} of {repo}: {pull['url']}")
            return pull

    async def connect_github(self):
        """Human action: GitHub's own program signs them in, in their browser. Returns the code that they enter there; github_login() waits until they have."""
        self._open()
        if self._signing:
            self._signing.cancel()
        told = asyncio.get_running_loop().create_future()
        self._signing = signing = self._background(github.sign_in(self.home, told))
        await asyncio.wait([told, signing], return_when=asyncio.FIRST_COMPLETED)
        if not told.done():
            await self.github_login()
        return {"code": told.result() if told.done() else None, "address": github.DEVICE}

    async def github_login(self, wait=True):
        """Human action: their name on GitHub, or None. `wait`: until they have entered the code that they got last."""
        self._open()
        try:
            if wait and self._signing:
                await asyncio.shield(self._signing)
            return await github.who(self.home)
        except (git.GitError, OSError) as e:
            raise HubError(_why(e)) from None
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():  # nobody waits for the answer any more
                raise
            raise HubError("another code was asked for meanwhile") from None

    async def verify(self, room_id, ref=None, agent_id=None, shown=None, outside=False):
        """Have the hub run the room's commands on a commit. Returns {"run", "commit"} once that is on record.

        agent_id None means the human, whose call is its own approval: of the commands that were `shown`, and if the
        room has others by now, nothing runs. An agent's run waits for an approval. Either way the result comes
        later, as a `test` message. On a Mac the run is behind the wall (§10.3), unless the human wants it `outside`.
        """
        self._open()
        self._room(room_id)
        a, launch = (None, None) if agent_id is None else self._asker(agent_id, room_id, ref)
        turn = launch and launch.interrupts
        project, repository = self._project(room_id)
        if not repository:
            raise HubError("nothing can be verified here: the project was not a git repository when the room was made")
        if not (ref is None and a) and not (isinstance(ref, str) and 0 < len(ref) <= 200):
            raise HubError("name a branch or a commit")
        if ref and ref.startswith("-"):  # it reads like an option, whatever somebody has called a branch
            raise HubError("a ref that starts with - is refused; write the branch in full (refs/heads/...), or a full SHA")
        own = a and ref in (None, "HEAD")
        if a and not own and ref.startswith(("HEAD", "@")):  # the project would read it as its own checkout
            raise HubError("of the refs that begin with HEAD or @, only HEAD itself can be used; name a branch or a commit")
        box = a if a and self._boxed(a) else next((o for o in self._boxes(room_id) if ref in (b := self.branch(o), f"refs/heads/{b}")), None) if not a else None
        try:  # in the project's repository, never in the agent's worktree
            sha = await (self._head(box, ref if a and not own else "HEAD") if box else self._head(a) if own else git.commit(self.home, project, ref))
            if box and not a and sha and (there := await git.commit(self.home, project, ref)) and not await git.follows(self.home, project, there, sha):
                raise git.GitError(f"{ref} names two commits: {there} in your project, and {sha} in the agent's copy. Enter the one that you mean")
        except (git.GitError, OSError) as e:
            raise HubError(str(e) if isinstance(e, git.GitError) else f"git could not read this room's project ({type(e).__name__})") from None
        self._open()
        if a and (self._asker(agent_id, room_id, ref)[1] is not launch or launch.interrupts != turn):  # git took its time
            raise HubError("the agent has been stopped or interrupted")
        if sha is None:
            raise HubError("that is no commit of this project")
        self._settle_runs()
        setup, tests = self.db.execute("SELECT setup_command, test_command FROM rooms WHERE id=?", (room_id,)).fetchone()
        if shown is not None and shown != {"setup_command": setup, "test_command": tests}:
            raise HubError("the commands have changed since they were shown to you, so nothing was run: look at the new ones, and ask again")
        if not tests.strip():
            raise HubError("the human has not set a test command for this room")
        if a and self.db.execute(f"SELECT 1 FROM test_runs WHERE requested_by_agent_id=? AND state IN {UNFINISHED}",
                                 (agent_id,)).fetchone():
            raise HubError("the agent's last verification has not ended yet")
        run_id = self._write(
            "INSERT INTO test_runs(room_id, requested_by_agent_id, commit_sha, setup_command, command, state) "
            "VALUES (?,?,?,?,?,?)", (room_id, agent_id, sha, setup, tests, "waiting" if a else "queued")).lastrowid
        run = self._runs[run_id] = Run(launch, bool(outside and not a))
        run.task = self._background(self._carry_out(run_id, run, a, project, {
            "commit": sha, "setup_command": setup, "test_command": tests}))
        run.task.add_done_callback(lambda task: self._ended(run_id, run, task))
        return {"run": run_id, "commit": sha}

    async def _carry_out(self, run_id, run, a, project, call):
        """A run from its approval to the end of its commands. Returns (state, reason) or a git.Ended."""
        if a:
            action, subject, _, _, judged = _identify("verify", call)
            judged = a, action, "verify", subject, judged
            ruled = self._decide_by_rule(*judged)  # as request_permission() is about to find it
            allowed, reason = await self.request_permission(a["id"], "verify", call, asking=run.launch, own=True)
            if not allowed:
                return "denied", reason
            self._write("UPDATE test_runs SET state='queued' WHERE id=?", (run_id,))
        async with self._turn:
            if a:  # it may have waited long, so the allow is judged as of now
                stale = self._stale(run.launch, judged)
                if not stale and ruled and not self._decide_by_rule(*judged):
                    stale = "the rule that allowed it was revoked"
                if stale:
                    return "denied", stale
            run.begun = True
            self._write("UPDATE test_runs SET state='running', started_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?", (run_id,))
            port = await self._walled() if fence.MAC and not run.outside else None
            alone = bool(a) and self._boxed(a)  # nobody has looked at its tests, and its other commands reach none of the human's servers either
            return await git.run(self.home, project, call["commit"], call["setup_command"], call["test_command"], VERIFY_TIMEOUT, port, alone)

    def _withdraw(self, launch, why):
        """What a launch waits for ends with it, or with its interrupt: also a run that has not begun.
        Its agent is not told, because the message would start the very turn that was just ended."""
        for run in self._runs.values():
            if run.launch is launch and not run.begun and run.stopped is None:
                run.stopped, run.told = ("denied", why), False
                run.task.cancel()
        for task in launch.commands:
            task.cancel()
        self._job_over(launch, why)

    def _ended(self, run_id, run, task):
        """The task of a run is over, whatever ended it. This is the one place where that is given its name."""
        self._runs.pop(run_id, None)
        failure = None if task.cancelled() else task.exception()
        result = None if task.cancelled() or failure else task.result()
        if isinstance(result, git.Ended):
            ending = result.state, ", ".join(filter(None, (result.step if result.state != "passed" else "", "outside the sandbox" if run.outside else ""))) or None
        elif run.stopped and (run.stopped == CANCELLED or not self.closing):
            result, ending = None, run.stopped
        elif self.closing or task.cancelled():
            result, ending, run.told = None, ("interrupted", "the hub was shut down"), False
        elif failure:
            log.error("verification %s could not be run: %s", run_id, scrub(repr(failure)))
            ending = "error", str(failure) if isinstance(failure, fence.NoFence) else type(failure).__name__
        else:
            result, ending = None, result
        self._best_effort(f"the end of verification {run_id}", self._finish, run_id, *ending, result, run.told)

    def _finish(self, run_id, state, reason, result=None, told=False):
        """Record how a run ended, once, together with the message that says so."""
        reason, output = _reason(reason), result.output if result else ""
        code = result and result.exit_code
        with self._tx():
            row = self.db.execute("SELECT * FROM test_runs WHERE id=?", (run_id,)).fetchone()
            verdict = f"Verification {run_id} of commit {row['commit_sha'][:12]}: {state}" + (
                f" ({' '.join(reason.split())})" if reason else "") + (f", exit status {code}" if code is not None else "")
            body = verdict
            if output.strip():  # the verdict once more at the end, and a mark on each line that the hub did not write
                body = "\n".join([verdict, "The tested code printed:", *("| " + line for line in output.splitlines()),
                                  "End of what it printed.", verdict])  # that line keeps scrub() from joining the output and the verdict
            message_id = self._insert_message(row["room_id"], None, "hub", "test", None, body)
            self._write(f"UPDATE test_runs SET state=?, reason=?, exit_code=?, duration_ms=?, output_tail=?, message_id=? "
                        f"WHERE id=? AND state IN {UNFINISHED}",
                        (state, reason, code, result and int(result.seconds * 1000), result and output, message_id, run_id))
            told = told and row["requested_by_agent_id"]
            if told:
                self._write("INSERT INTO deliveries(message_id, agent_id) VALUES (?,?)", (message_id, told))
        launch = self.launches.get(row["requested_by_agent_id"])
        if launch and state not in ("passed", "failed", "timed out"):  # nothing was tested, and the next try would end the same way
            self._job_over(launch, f"verification {run_id}: {state}")
        if told:
            self._deliver_soon(told)

    def _settle_runs(self):
        """A run that is on record as unfinished, and that this hub is not running, has ended without a result (§7)."""
        for (run_id,) in self.db.execute(f"SELECT id FROM test_runs WHERE state IN {UNFINISHED} ORDER BY id").fetchall():
            if run_id not in self._runs:
                self._finish(run_id, "interrupted", "the hub ended before it did, or could not store its result")

    def cancel_run(self, run_id):
        """Human action: end a verification that has not ended, whether it waits, is queued or is running."""
        self._open()
        self._settle_runs()
        run = self._runs.get(run_id) if type(run_id) is int else None
        if run is None:
            raise HubError(f"no verification {run_id!r} that has not ended")
        if run.stopped is None:
            run.stopped = CANCELLED
            run.task.cancel()

    # ---- a task that an agent is kept going on (§10.1) ---------------------------------------

    async def persist(self, agent_id, text, minutes=120):
        """Human action: give an agent a task, and after each of its turns test what is new and tell it, until it is done or the time is up."""
        self._open()
        a, launch = self.agent(agent_id), self.launches.get(agent_id)
        project, repository = self._project(a["room_id"])
        if type(minutes) is not int or not 1 <= minutes <= LONGEST:
            raise HubError(f"the time limit must be 1 to {LONGEST} minutes")
        if not isinstance(text, str) or not text.strip():
            raise HubError("say what the agent is to do")
        if not repository:
            raise HubError("this needs a git project: the agent's commits show how far it is")
        if self._mode_of(a) == "read-only":
            raise HubError(f"{a['name']} can only read, so it can never commit anything; give it another access first")
        if launch is None or not launch.verified or launch.halted:
            raise HubError(f"{a['name']} is not running; start it first")
        if launch.job or a["state"] != "idle":
            raise HubError(f"{a['name']} is still at work; wait until it is done, or interrupt it")
        launch.job = job = {"tries": 0, "failed": 0, "until": time.time() + minutes * 60, "news": asyncio.Event(),  # before git is asked: a second press finds it
                            "after": self.db.execute("SELECT coalesce(max(id), 0) FROM messages").fetchone()[0]}
        try:
            job["start"] = job["last"] = await self._head(a)
            if launch.job is not job or launch.halted:
                raise HubError("the agent has been stopped or interrupted")
            job["clock"] = self._background(self._keep_on(launch, job))
            tested = ": Agent Room then tests that commit and tells you the result" if self._tests(a["room_id"]) else ""
            return await self.post(a["room_id"], None, [a["name"]], text + PERSISTENT.format(tested))
        except BaseException as e:
            self._job_over(launch)
            if isinstance(e, (git.GitError, OSError)):
                raise HubError(str(e) if isinstance(e, git.GitError) else f"git could not read this room's project ({type(e).__name__})") from None
            raise

    def _tests(self, room_id):
        return self.db.execute("SELECT trim(test_command) FROM rooms WHERE id=?", (room_id,)).fetchone()[0]

    async def _keep_on(self, launch, job):
        """What drives a task: after each turn it sees to what comes next, until the task is over or the time is up.

        It also looks unasked: a program can refuse a turn, git or the disk can fail for a moment, and a timer of asyncio's stands
        still while a Mac sleeps, so the time is that of the clock on the wall."""
        while (left := job["until"] - time.time()) > 0:
            with suppress(TimeoutError):
                await asyncio.wait_for(job["news"].wait(), min(left, ROUND))
            job["news"].clear()
            try:
                await self._go_on(launch, job)
                job["failed"] = 0
            except Exception as e:
                log.error("the task of agent %s: %s", launch.agent_id, scrub(repr(e)))
                job["failed"] += 1
                if job["failed"] == 3:
                    self._job_over(launch, str(e) if isinstance(e, (HubError, git.GitError)) else f"Agent Room could not go on ({type(e).__name__})")
            if launch.job is not job:
                return
        self._job_over(launch, "the time is up")
        with suppress(HubError):  # the page shows an agent that did not stop
            await self.stop_agent(launch.agent_id, "the time for its task was up")

    def _job_over(self, launch, why=None):
        """In memory first, because an end may not depend on the database."""
        job, launch.job = launch.job, None
        if job and (clock := job.get("clock")) and clock is not asyncio.current_task():
            clock.cancel()
        if job and why:
            self._best_effort("the end of a task", lambda: self._system(
                (a := self.agent(launch.agent_id))["room_id"], f"{a['name']} no longer goes on by itself: {why}."))

    async def _go_on(self, launch, job):
        """Test what is new, ask once more for what is left, or end the task."""
        a = self.agent(launch.agent_id)

        def later():  # it has its next turn already, or gets one with the result that is still to come
            return (launch.job is not job or launch.halted or self.agent(a["id"])["state"] != "idle" or launch.delivery and not launch.delivery.done()
                    or self._tested(a["id"]))
        self._settle_runs()
        if later():
            return
        head = await self._head(a)
        if later():
            return
        if head != job["last"]:
            job["last"], job["tries"] = head, 0
        tests, new = self._tests(a["room_id"]), head != job["start"]
        row = new and self.db.execute(
            "SELECT t.state FROM test_runs t JOIN rooms r ON r.id=t.room_id WHERE t.requested_by_agent_id=? AND t.commit_sha=? "
            "AND t.command=r.test_command AND t.setup_command=r.setup_command ORDER BY t.id DESC", (a["id"], head)).fetchone()
        if tests and new and not row:
            await self.verify(a["room_id"], "HEAD", a["id"])
        elif self._awaits(a, job["after"]):
            pass
        elif row and row[0] == "passed":
            self._job_over(launch, f"FINISHED, the tests pass on its commit {head[:12]}. What it has not committed was not tested")
        elif job["tries"]:
            self._job_over(launch, "it did not take what it was told" if any(r["sender_kind"] != "agent" for r in self._queued(a["id"]))
                           else "it has nothing more to commit, and " + (
                "the tests do not pass" if row else "it committed nothing at all" if not new else "nothing was tested, because the room has no test command")
                + ". Read its last message")
        else:  # it may only have stopped early
            with self._tx():
                mid = self._system(a["room_id"], f"To {a['name']}: if anything is left to do, go on and commit it. If nothing is, if you need "
                                                 "the human, or if it cannot be done, say so and end your turn without a new commit.")
                self._write("INSERT INTO deliveries(message_id, agent_id) VALUES (?,?)", (mid, a["id"]))
            job["tries"] = 1
            self._deliver_soon(a["id"])

    def _tested(self, agent_id):
        """Whether a verification that this agent asked for has not ended yet, also one from before it was started again."""
        return any(run.launch and run.launch.agent_id == agent_id for run in self._runs.values())

    def _awaits(self, a, after):
        """Whether another agent has got a message of this one's since the task began, and is at work: what it finds comes as its next turn.

        An answer like "on it" does not count as the end of that. One that cannot take a turn, as in a paused room, holds nothing up."""
        others = self.db.execute("SELECT id, state FROM agents o WHERE id<>? AND EXISTS (SELECT 1 FROM deliveries d JOIN messages m ON m.id=d.message_id "
                                 "WHERE d.agent_id=o.id AND m.sender_agent_id=? AND m.id>?)", (a["id"], a["id"], after)).fetchall()
        return any(state in ("starting", "running") or self._tested(o)
                   or (launch := self.launches.get(o)) and launch.delivery and not launch.delivery.done() for o, state in others)

    # ---- the human's own files and terminals (§9) ------------------------------------------

    async def _file(self, do, room_id, agent_id, path, *more):
        """One look at, or change of, a file of the room's project, or of an agent's own worktree. It is the human's, so no rule is asked.
        Only the folders that no agent may name are closed here too: the page is not to become a way to a credential."""
        self._open()
        self._room(room_id)
        root = (self._project(room_id)[0],)
        if agent_id is not None:
            a = self.agent(agent_id)
            if a["room_id"] != room_id or not a["worktree_path"]:
                raise HubError(f"agent {a['name']} has no folder of its own in this room yet")
            root = str(Path(a["worktree_path"]).parents[2]), *Path(a["worktree_path"]).parts[-3:]  # so that no link leads there
        away = partial(asyncio.get_running_loop().run_in_executor, self._disk)
        if self._touches_protected([f"{await away(os.path.realpath, os.path.join(*root))}/{path}"]):
            raise HubError("this is Agent Room's own folder, or one where a provider keeps its login: it is not opened here")
        try:
            return await away(do, root, path, *more)
        except git.GitError as e:
            raise HubError(e) from None
        except OSError as e:
            raise HubError(f"{path or root[-1]}: {e.strerror}") from None

    async def list_folder(self, room_id, path="", agent_id=None):
        """Human action: what is in a folder of the project."""
        return await self._file(files.look, room_id, agent_id, path)

    async def read_file(self, room_id, path, agent_id=None):
        """Human action: a text file, and its version."""
        return await self._file(files.read, room_id, agent_id, path)

    async def save_file(self, room_id, path, text, version=None, agent_id=None):
        """Human action: replace a file that is still the version that was read, or make a new one (no version)."""
        return await self._file(files.save, room_id, agent_id, path, text, version)

    def open_terminal(self, room_id, rows, cols):
        """Human action: start their own shell in the project's folder. Returns its number.

        Not in an agent's worktree: a shell whose prompt asks git would run there what the agent has put into its `.git`."""
        self._open()
        self._room(room_id)
        self._size(rows, cols)
        if len(self.terminals) >= TERMINALS:
            raise HubError(f"{TERMINALS} terminals are open: close one first")
        terminal = Terminal(rows, cols, self._ring)
        number = next(self._numbers)
        self.terminals[number] = terminal
        terminal.room_id = room_id
        terminal.task = self._background(terminal.run(self._project(room_id)[0]))  # so that close() ends it, and waits for that
        return number

    def _size(self, *size):
        if any(type(n) is not int or not 0 < n <= 1000 for n in size):
            raise HubError("a terminal has 1 to 1000 rows and columns")

    def _terminal(self, terminal_id, ended=False):
        terminal = self.terminals.get(terminal_id) if type(terminal_id) is int else None
        if terminal is None or (terminal.master is None and not ended):
            raise HubError("that terminal has ended")
        return terminal

    def _ring(self):
        bell, self.bell = self.bell, asyncio.Event()
        bell.set()

    def type_terminal(self, terminal_id, text):
        """Human action: what they typed or pasted."""
        if not isinstance(text, str):
            raise HubError("only text can be typed")
        try:
            self._terminal(terminal_id).type(text)
        except git.GitError as e:
            raise HubError(e) from None

    def resize_terminal(self, terminal_id, rows, cols):
        """Human action: the pane has another size."""
        self._size(rows, cols)
        self._terminal(terminal_id).resize(rows, cols)

    async def close_terminal(self, terminal_id):
        """Human action: end a terminal's shell and all that it has started, or take away one that has ended."""
        terminal = self._terminal(terminal_id, ended=True)
        terminal.task.cancel()
        await asyncio.wait([terminal.task])
        self.terminals.pop(terminal_id, None)
        self._ring()

    # ---- permission broker (§9) -----------------------------------------------------------

    def _touches_protected(self, tool_input):
        """True if any string in a request names Agent Room's or a provider's credential storage.

        shortcut: literal text only, compared without regard to case, Unicode composition, repeated
        slashes or how the home directory is written (`~`, `~user`, `$HOME`, either side of a
        symlink); a path assembled at run time (`..`, a variable, quoting) is the provider
        sandbox's job. A name that merely begins like a protected one (`~/.codex-notes`) is not it.
        """
        dirs = [str(self.home), "~/.agent-room", "~/.config/gh", *[d for ds in DEFAULT_DIRS.values() for d in ds],
                *[r[0] for r in self.db.execute("SELECT config_dir FROM profiles WHERE config_dir != ''")]]
        home = os.path.expanduser("~")
        homes = {home, os.path.realpath(home)}
        spellings = ["~", "$HOME", "${HOME}", *homes]
        try:
            spellings.append("~" + pwd.getpwuid(os.getuid()).pw_name)
        except KeyError:
            pass  # a user without a passwd entry has no `~name`
        forms = set()
        for d in dirs:
            for full in {os.path.expanduser(d), os.path.realpath(os.path.expanduser(d))}:
                forms.add(full)
                forms.update(s + full[len(h):] for h in homes if full.startswith(h + os.sep) for s in spellings)
        needles = {_SLASHES.sub("/", _norm(f)) for f in forms}
        named = re.compile("(?:" + "|".join(map(re.escape, needles)) + r")(?![\w-])")  # not a longer name
        return any(named.search(_SLASHES.sub("/", _norm(text))) for text in _strings(tool_input))

    def _leads(self, a, tool, tool_input):
        """Where the path a file tool is given leads from the agent's folder: with `..` shortened in the text, and as the file
        system resolves it, through symbolic links. Both, because tools differ. Nothing if it is given no path."""
        here, path = self._workdir(a), tool_input.get(ACTIONS[tool][1] or "path")
        if not isinstance(path, str):
            return []
        path = os.path.join(here, os.path.expanduser(path))
        places = [os.path.normpath(path), os.path.realpath(path)]
        if Path(places[0]).is_relative_to(here):  # the room itself may be on a link: that takes no file out of its folder
            places[0] = str(Path(os.path.realpath(here), Path(places[0]).relative_to(here)))
        return places

    def _sees(self, a, action, tool, subject, tool_input):
        """What a yes to a file rests on beside the request's text: where its path leads, and for a change whether a file is there."""
        places = self._leads(a, tool, tool_input) if action in ("file_change", "file_read") else []
        return [*places, *map(os.path.lexists, places)] if action == "file_change" else places  # at both: programs differ in which they take

    def _leads_to_protected(self, a, tool, tool_input):
        """Whether the path a file tool is given leads there from the agent's folder, through `..` or a symbolic link.

        In a room on such a folder itself every path would, so there the human decides.
        shortcut: a path only. A search pattern, and a search of a folder above, still reach the human.
        """
        return not self._touches_protected([self._workdir(a)]) and self._touches_protected(self._leads(a, tool, tool_input))

    def _decide_by_rule(self, a, action, tool, subject, tool_input):
        """(allowed, reason, decided_by) without the human, or None when only the human can decide.

        Order: hard denies, remembered denies, built-in allows, remembered allows. This is the one
        policy: permission requests and room tool calls are both judged here.
        """
        walled = tool == "mcp__room__run"
        if walled and not self._boxed(a):
            return False, "only an agent with Turbo has this", "builtin"
        if self._boxed(a) and tool not in ROOM and action != "verify":  # its program has no tools of its own, and gets none
            return False, "an agent with Turbo does everything with the tool run of the room", "builtin"
        if action == "file_change" and a["permission_mode"] == "read-only":
            return False, "read-only agents cannot change files", "builtin"
        if not walled and self._touches_protected(tool_input):  # the wall holds, whatever a command's words are. Its own folders have such names
            return False, "touches Agent Room or provider credential storage", "builtin"
        if action in ("file_change", "file_read") and self._leads_to_protected(a, tool, tool_input):
            return False, "touches Agent Room or provider credential storage", "builtin"
        rule = self.db.execute(
            "SELECT id, decision FROM permission_rules WHERE tool=? AND subject=? AND (scope='global' "
            "OR (scope='room' AND scope_id=?) OR (scope='agent' AND scope_id=?)) "
            "ORDER BY decision='deny' DESC LIMIT 1", (tool, subject, a["room_id"], a["id"])).fetchone()
        allowed = bool(rule) and rule["decision"] == "allow"
        if rule and not allowed:
            return False, "remembered rule", f"rule:{rule['id']}"
        if walled:
            return True, "Turbo", TURBO
        if tool in ROOM:
            return True, "room tool", "builtin"
        if allowed and REDACTED not in subject:  # a redacted subject no longer identifies one action
            return True, "remembered rule", f"rule:{rule['id']}"
        if self._mode_of(a) == TURBO and not self._reserved(a, action, tool, subject, tool_input):
            return True, "Turbo", TURBO
        return None

    def _reserved(self, a, action, tool, subject, tool_input):
        """Whether also a Turbo agent asks the human for this (§9)."""
        if action == "mcp_tool" or REDACTED in subject:  # someone else's service, with the human's account there; a credential
            return True
        if action == "command":
            text = re.sub(r"[\\'\"]", "", tool_input[ACTIONS[tool][1]])
            return bool(RESERVED.search(text) or PRIVATE.search(text))
        return (action in ("file_change", "file_read") and any(map(PRIVATE.search, self._leads(a, tool, tool_input)))
                or action == "file_change" and any(map(SYSTEM.match, self._leads(a, tool, tool_input))))

    async def request_permission(self, agent_id, tool, tool_input, asking=None, own=False, held=None) -> tuple[bool, str]:
        """Block until the request is decided. Whatever cannot be classified, stored or decided is denied.

        An adapter that asks on its CLI's behalf uses the `ask` it was given at start, which is
        bound to its launch as `emit` is: a launch that has been replaced is not answered for its
        successor. The gate needs no such binding, because a fenced launch has no token.
        `own` is the hub asking for a verification. Nobody else may ask for one: the human would be shown a
        request that names a run which does not exist.
        `held` is a list for an adapter that needs several yeses for one answer, as for an edit of several files. Each
        yes adds a check that says why it does not hold any more, or None: the adapter asks them all just before it answers.
        """
        rid = launch = fut = None
        granted = False
        unfinished = "the decision could not be stored"  # why its row would still be pending at the end
        try:
            await self._follow(agent_id, tool, tool_input)
            self._open()
            self._settle()
            a = self.agent(agent_id)
            launch = self.launches.get(agent_id)
            if asking not in (None, launch):
                launch = None
            action, subject, clean, problem, tool_input = _identify(tool, tool_input)
            if tool == "verify" and not own:
                problem = "the request could not be classified"
            if not (launch and launch.verified and not launch.halted):
                problem = "the agent has no verified launch"
            elif launch.interrupting:
                problem = INTERRUPTED
            rid = self._write(
                "INSERT INTO permission_requests(agent_id, tool, subject, input_json) VALUES (?,?,?,?)",
                (agent_id, scrub(str(tool))[:128], "" if problem else subject, json.dumps(clean))).lastrowid
            call = (a, action, tool, subject, tool_input)
            saw = [] if problem else self._sees(*call)
            if len(set(saw[:2])) > 1:  # a link may take an edit out of the project: the human sees where
                self._write("UPDATE permission_requests SET input_json=? WHERE id=?",
                            (json.dumps({**clean, "leads to": scrub(saw[1])}), rid))
            ruled = (False, problem, "builtin") if problem else self._decide_by_rule(*call)
            outdated = partial(self._outdated, launch, call, saw, bool(ruled))
            if ruled:
                allowed, reason, by = ruled
                with self._tx():  # so that a record that fails half way is not left standing as an allow
                    recorded = self._record(rid, allowed, reason, by)
                if not recorded and allowed:
                    return False, "denied: " + unfinished  # no grant without its record
                if allowed and held is not None:
                    held.append(outdated)
                return allowed, reason
            fut = asyncio.get_running_loop().create_future()
            self.pending[rid], self._asked[rid] = fut, call
            launch.requests.add(rid)
            allowed, reason = await fut
            if allowed:  # decided, but not yet handed over: that is the grant, so it is judged as of now
                await self._follow(agent_id, tool, tool_input, allowed)
                stale = outdated()
                if stale:
                    return False, stale
                if held is not None:
                    held.append(outdated)
            granted = allowed
            return allowed, reason
        except Exception as e:
            log.error("permission broker error, denying: %s", scrub(repr(e)))
            unfinished = "broker error"
            return False, "denied: broker error"
        finally:
            if rid is not None:
                launch and launch.requests.discard(rid)
                self._asked.pop(rid, None)
                if self.pending.pop(rid, None) is not None:  # cancelled while waiting: nobody got an answer
                    self._best_effort(f"request {rid}", self._record, rid, False, "request abandoned", "builtin", "expired")
                elif not self.closing:  # no row may stay pending; a no-op when it was decided and stored
                    self._best_effort(f"request {rid}", self._record, rid, False, unfinished, "builtin")
                if fut and fut.done() and not fut.cancelled() and fut.result()[0] and not granted:
                    self._withheld.add(rid)  # the human allowed it, but the answer was never handed over
                    self._best_effort(f"request {rid}", self._settle)  # on record as not given; else at the next request

    async def _follow(self, agent_id, tool, tool_input, allowed=False):
        """Before a command may start: whoever is to end it has to see it come (§3). If nobody has allowed it yet, only a rule may."""
        launch = self.launches.get(agent_id)
        if launch and launch.child and tool != "mcp__room__run" and (_action(tool) or [""])[0] == "command" and (allowed or self._ruled_in(agent_id, tool, tool_input)):
            await launch.child.follow()

    def _ruled_in(self, agent_id, tool, tool_input):
        """Whether a rule allows this at once."""
        action, subject, _, problem, tool_input = _identify(tool, tool_input)
        return not problem and (self._decide_by_rule(self.agent(agent_id), action, tool, subject, tool_input) or [False])[0]

    def _stale(self, launch, call):
        """Why an allow the human gave must not take effect any more, or None.

        A request waits for the human, and the answer waits for its waiter to run. Whatever became
        true in between binds it: the launch was fenced, the hub began to close, or the policy now
        denies the call (a protected location or a deny rule was added after it was asked).
        """
        if launch.halted:
            return f"agent {launch.final}"
        if launch.interrupting:
            return INTERRUPTED
        if self.closing:
            return "the hub is shutting down"
        ruled = self._decide_by_rule(*call)
        return ruled[1] if ruled and not ruled[0] else None

    def _outdated(self, launch, call, saw, by_rule):
        """Why a yes that has been given does not hold any more, or None: _stale() says so, the rule that gave it was revoked,
        or the file is not as the human saw it."""
        if stale := self._stale(launch, call):
            return stale
        if by_rule and not self._decide_by_rule(*call):
            return "the rule that allowed it was revoked"
        return "what is at that path has changed since it was asked" if saw != self._sees(*call) else None

    def _record(self, rid, allowed, reason, by, status=None):
        """Move a request out of `pending`. True only if this call changed exactly that row, and the row shows it."""
        status = status or ("allowed" if allowed else "denied")
        return self.db.execute(
            "UPDATE permission_requests SET status=?, decided_by=?, reason=?, "
            "decided_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=? AND status='pending'",
            (status, by, _reason(reason), rid)).rowcount == 1 and self._holds("permission_requests", rid, status=status)

    def _deny(self, rid, reason, status=None):
        """Finish a request without the human: its waiter is answered first, the record comes second."""
        reason = _reason(reason)
        fut = self.pending.pop(rid, None)
        if fut and not fut.done():
            fut.set_result((False, reason))
        self._best_effort(f"request {rid}", self._record, rid, False, reason, "builtin", status)

    def deny_pending(self, reason):
        """Answer every waiting request with a deny, so nothing blocks on a human who is not coming."""
        for rid in list(self.pending):
            self._deny(rid, reason)

    def decide(self, rid, allow, remember=None, note=""):
        """Human action. `allow` must be True or False. `remember`: None, "agent", "room" or "global".

        Returns the id of the remembered rule, or None. An allow is judged by the policy as it is
        now, not as it was when the request was made: if that denies the call, the request is
        denied, nothing is remembered and this raises. An allow is not remembered either when the
        request's subject was redacted: it would then cover every action that redacts to the same text.
        """
        self._open()
        if not isinstance(allow, bool) or remember not in (None, *SCOPES) or not isinstance(note, str):
            raise HubError("a decision is True or False, with an optional scope to remember and a text note")
        fut = self.pending.get(rid) if type(rid) is int else None
        if fut is None:
            raise HubError(f"no pending request {rid!r}")
        if fut.done():  # its waiter was cancelled and has not cleaned up yet: nobody would receive the answer
            self._deny(rid, "request abandoned", "expired")
            raise HubError(f"request {rid} was abandoned before it was decided")
        call = a, _, tool, subject, _ = self._asked[rid]  # as it was judged: nothing of it is read back from storage
        if allow and remember == "global":
            self._not_everywhere(tool)  # nothing has been decided: the request goes on waiting
        note = scrub(note)[:NOTE_LIMIT]
        reason, by = note or ("allowed by the human" if allow else "denied by the human"), "human"
        rule_id = stale = None
        try:  # everything that can fail is in here, so a failure always answers the waiter with a deny
            with self._tx():  # the decision and its rule are stored together or not at all
                ruled = self._decide_by_rule(*call) if allow else None
                if ruled and not ruled[0]:
                    allow, remember, (_, reason, by) = False, None, ruled
                    stale = reason
                if not self._record(rid, allow, reason, by):
                    raise HubError(f"request {rid} is no longer pending")
                if remember and not (allow and REDACTED in subject):
                    scope_id = {"agent": a["id"], "room": a["room_id"], "global": None}[remember]
                    rule_id = self._write(
                        "INSERT INTO permission_rules(scope, scope_id, tool, subject, decision) VALUES (?,?,?,?,?)",
                        (remember, scope_id, tool, subject, "allow" if allow else "deny")).lastrowid
        except Exception:
            self._deny(rid, "denied: the decision could not be stored")
            raise
        del self.pending[rid]
        fut.set_result((allow, reason))  # only after the commit
        if rule_id and allow:
            self._best_effort(f"that rule {rule_id} is for the real programs", self._keep_rule, rule_id)  # if not, it is asked again after the next start
        problem = f"request {rid} can no longer be allowed and was denied: {stale}" if stale else None
        if note.strip() and (allow or stale or tool != "verify" and a["provider"] != "claude"):  # only the no to Claude Code, or to a test run, has a place for it
            stored = self._best_effort(f"the note with request {rid}", self._store, a["room_id"], None, [a["id"]], note)
            for agent_id in stored[1] if stored else ():
                self._deliver_soon(agent_id)
            if not stored:
                problem = f"{problem or 'this is decided'}. But {a['name']} did not get your note: send it as a message"
        if problem:
            raise HubError(problem)
        return rule_id

    def _not_everywhere(self, tool):
        """An allow keeps the words. The code behind them, such as that of `npm test`, is another in every project."""
        if tool == "verify" or self.live and (_action(tool) or [""])[0] == "command":
            raise HubError(f"a {'verification' if tool == 'verify' else 'command'} can be allowed for an agent or a room, not everywhere")

    def add_rule(self, scope, scope_id, tool, subject, decision):
        """Human action: an exact-match rule (§9), stored in the form requests are compared in.

        `subject` names the action as a request does: the command line, path, URL or query as text,
        or the tool's whole input as a mapping. An allow must name one action exactly, so it is
        refused if redaction would change it. A deny for a tool the broker cannot classify is kept,
        scrubbed, though it can match nothing.
        """
        self._open()
        if (scope not in SCOPES or decision not in ("allow", "deny") or (scope == "global") != (scope_id is None)
                or not isinstance(tool, str) or not isinstance(subject, (str, dict))):
            raise HubError("bad rule")
        if decision == "allow" and scope == "global":
            self._not_everywhere(tool)
        if scope != "global" and (not _ref(scope_id) or not self.db.execute(
                f"SELECT 1 FROM {scope}s WHERE id=?", (scope_id,)).fetchone()):
            raise HubError(f"no {scope} {scope_id}: a rule must be scoped to one that exists")
        if _action(tool) is None and decision == "deny" and isinstance(subject, str):
            safe_tool, safe_subject = scrub(tool)[:128], scrub(subject)
        else:
            safe_tool, safe_subject = tool, _rule_subject(tool, subject)
            if decision == "allow" and REDACTED in safe_subject:
                raise HubError("an allow rule must name one exact action; this one contains a credential or a redaction")
        rule_id = self._write("INSERT INTO permission_rules(scope, scope_id, tool, subject, decision) VALUES (?,?,?,?,?)",
                              (scope, scope_id, safe_tool, safe_subject, decision)).lastrowid
        if decision == "allow":
            self._best_effort(f"that rule {rule_id} is for the real programs", self._keep_rule, rule_id)
        return rule_id

    def revoke_rule(self, rule_id):
        """Human action: put a remembered rule out of force. It is rescoped to an agent that cannot exist, so it
        matches nothing and add_rule() cannot write one like it; its row stays, because decisions name it."""
        self._open()
        if not _ref(rule_id) or not self.db.execute("SELECT 1 FROM permission_rules WHERE id=? AND NOT "
                                                    "(scope='agent' AND scope_id IS NULL)", (rule_id,)).fetchone():
            raise HubError(f"no rule {rule_id!r}")
        self._write("UPDATE permission_rules SET scope='agent', scope_id=NULL WHERE id=?", (rule_id,))
        if not self._holds("permission_rules", rule_id, scope="agent", scope_id=None):
            raise sqlite3.IntegrityError("the rule is still in force on record")

    def set_look(self, name):
        """Human action: how the page looks, in every tab and from now on."""
        self._open()
        if name not in LOOKS:
            raise HubError("no such look")
        (self.home / "look").write_text(name)
        self.look = name

    # ---- shutdown (§7) -----------------------------------------------------------------------

    async def close(self):
        """Stop accepting work, deny what is waiting, stop every agent, then close the database.

        Concurrent calls are one close. It raises, and the hub stays as it is for another close(),
        while any agent has not confirmed that it stopped: its account stays reserved, by the home
        lock as long as this process lives and in the database after that (§6).
        """
        if self._closed is None or (self._closed.done() and self._db is not None):
            self._closed = asyncio.ensure_future(self._close())
        await asyncio.shield(self._closed)

    async def _close(self):
        self.closing = True
        self.deny_pending("hub shutting down")
        await asyncio.sleep(0)  # let the released waiters finish while the database is still open
        exits = [self._end(launch, "stopped", "Agent Room was closed") for launch in list(self.launches.values())]
        for task in self._bg - set(exits):  # deliveries whose launch has already gone
            task.cancel()
        if self._bg:  # one bounded wait for all the hub owns: an exit may first wait as long for its launch's own tasks
            await asyncio.wait(set(self._bg), timeout=2 * STOP_TIMEOUT)
        # What could not be stored when it happened is stored now, or the hub does not finish closing: an allow that
        # was not handed over, and every attach token the table still holds that is no longer in force. By the token,
        # not by the agent: a replacement that was not stored leaves the agent's old token there. Before the
        # launches are looked at, so that an unconfirmed stop does not keep a revocation from being stored.
        in_force = ",".join(f"'{h}'" for h in sorted(self._attached))  # hex digests the hub computed itself
        unstored = f"{IN_FORCE} AND attach_token_hash NOT IN ({in_force})"
        try:
            if self._withheld or self.db.execute(f"SELECT 1 FROM agents WHERE {unstored}").fetchone():
                if self.db.in_transaction:  # left open by a quarantine: nothing written inside it would be kept
                    self.db.execute("ROLLBACK")
                    if self.db.in_transaction:  # a rollback that ended nothing: what follows would not be stored
                        raise sqlite3.OperationalError("the rollback did not end its transaction")
                self._settle()
                self.db.execute("UPDATE agents SET attach_token_hash=NULL, state='stopped', "
                                f"state_reason='attach token revoked by the human' WHERE {unstored}")
                if self._withheld or self.db.execute(f"SELECT 1 FROM agents WHERE {unstored}").fetchone():
                    raise sqlite3.IntegrityError("a write changed nothing")
        except Exception as e:
            log.error("storage: could not record a revocation or an allow that was not handed over (%s)", type(e).__name__)
            raise HubError("a revoked attach token or an allow that was not handed over could not be stored: the token "
                           "would work again after a restart. The hub stays open; close it again to retry.") from None
        if self.launches:  # a stop failed or is still running: nothing is released, and close() can be called again
            try:
                names = ", ".join(sorted(self.agent(agent_id)["name"] for agent_id in self.launches))
            except sqlite3.Error:  # storage cannot say what they are called: by number
                names = ", ".join(map(str, sorted(self.launches)))
            log.error("agent(s) %s did not confirm they stopped within %ss", names, STOP_TIMEOUT)
            raise HubError(f"agent(s) {names} did not confirm they stopped; their accounts stay reserved "
                           "and the hub stays open. Close it again to retry.")
        if any(not task.done() for task in self._bg):  # its agent is confirmed gone; only the adapter's call is stuck
            log.error("a delivery to a stopped agent ignored its cancellation and was abandoned")
        db, self._db = self._db, None
        db.close()
        os.close(self._lock)
