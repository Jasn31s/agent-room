"""The human's page and the API behind it (ARCHITECTURE §9, M3_PLAN.md).

Everything under /ui/<random>/ is answered here, and nothing else is. This file decides who may ask, not what
is allowed: an action is one Hub method, and what the hub refuses reaches the page in the hub's own words.
"""
import asyncio
import inspect
import json
import logging
import secrets
from collections import defaultdict
from contextlib import suppress
from pathlib import Path

from starlette.requests import Request
from starlette.responses import Response, StreamingResponse

from . import fence
from .hub import LOOKS, REDACTED, TURBO, UNFINISHED, Hub, HubError, _action, _hash, _new_token
from .sanitize import scrub

log = logging.getLogger("agent_room")

COOKIE, SECRET = "agent_room_ui", "X-Agent-Room-Secret"
STATIC = Path(__file__).parent / "static"
FILES = {"": ("index.html", "text/html"), "app.js": ("app.js", "text/javascript"), "app.css": ("app.css", "text/css"),
         # the Developer look's editor and terminal, which the page loads for that look, or when such a terminal prints. The last two are not ours: see design/
         "developer.js": ("developer.js", "text/javascript"), "editor.js": ("editor.js", "text/javascript"),
         "vendor/codemirror.js": ("vendor/codemirror.js", "text/javascript"),
         "vendor/xterm.mjs": ("vendor/xterm.mjs", "text/javascript"), "vendor/xterm.css": ("vendor/xterm.css", "text/css"),
         # the looks: their colors, shapes and backgrounds, and the pictures that these name
         **{f"looks/{name}": (f"looks/{name}", kind) for name, kind in (
             *((f"{look}.css", "text/css") for look in LOOKS), ("default.svg", "image/svg+xml"), ("default-soft.webp", "image/webp"),
             ("default.webp", "image/webp"), ("vibe.webp", "image/webp"), ("vibe-crew.webp", "image/webp"))}}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
                               "require-trusted-types-for 'script'; trusted-types 'none'",
    "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}
# The human's actions: a Hub method, and the arguments the page may give it.
ACTIONS = {
    "add_profile": {"provider", "name", "config_dir", "binary_path"},
    "lock_provider": {"provider", "profile_name"},
    "get_project": {"address"},
    "create_room": {"name", "project_path", "auto_turn_budget"},
    "create_agent": {"room_id", "name", "provider", "profile_name", "mode", "kind"},
    "create_agents": {"room_id", "name", "provider", "profile_name", "mode", "count", "model", "effort", "lead"},
    "set_mode": {"agent_id", "mode"},
    "set_brain": {"agent_id", "model", "effort"},
    "set_ponytail": {"room_id", "level"},
    "start_agent": {"agent_id"},
    "start_agents": {"agent_ids"},
    "interrupt_agent": {"agent_id"},
    "stop_agent": {"agent_id"},
    "confirm_stopped": {"agent_id"},
    "bring_back": {"agent_id"},
    "changes": {"agent_id"},
    "prepare_pull": {"agent_id"},
    "open_pull": {"agent_id", "repo", "base", "commit", "title", "text"},
    "connect_github": set(),
    "github_login": {"wait"},
    "issue_attach_token": {"agent_id"},
    "revoke_attach_token": {"agent_id"},
    "post": {"room_id", "to", "text", "later"},
    "persist": {"agent_id", "text", "minutes"},
    "resume_room": {"room_id"},
    "decide": {"rid", "allow", "remember", "note"},
    "revoke_rule": {"rule_id"},
    "set_commands": {"room_id", "test_command", "setup_command"},
    "verify": {"room_id", "ref", "shown", "outside"},  # and no agent_id: here it is always the human who asks, and approves what the page showed
    "cancel_run": {"run_id"},
    "set_look": {"name"},
    "list_folder": {"room_id", "path", "agent_id"},  # the human's own files and terminals: nothing of them is stored
    "read_file": {"room_id", "path", "agent_id"},
    "save_file": {"room_id", "path", "text", "version", "agent_id"},
    "open_terminal": {"room_id", "rows", "cols"},
    "type_terminal": {"terminal_id", "text"},
    "resize_terminal": {"terminal_id", "rows", "cols"},
    "close_terminal": {"terminal_id"},
}
POLL = 0.2  # seconds between two looks at whether anything changed
DECISIONS = 50
RUNS = 20  # the last ones in a room
LINE = ("id", "agent", "seat", "tool", "status", "decided_by", "reason", "decided_at", "before")  # what a decision's line in the conversation needs
QUESTION = {"serverName", "mode", "message", "requestedSchema", "url", "elicitationId", "_meta"}  # an MCP server's question to the human, as Codex passes it on
QUESTIONS = {"question", "header", "options", "multiSelect"}  # each of an agent's own, as Claude Code asks them with its tool for that
SEAT = "(SELECT COUNT(*) FROM agents b WHERE b.room_id=a.room_id AND b.id<a.id) AS seat"  # its place in the room, for its color
REQUESTS = ("SELECT r.id, r.tool, r.subject, r.input_json, r.status, r.decided_by, r.reason, r.created_at, r.decided_at, "
            f"a.name AS agent, a.permission_mode AS mode, {SEAT}, p.provider, o.name AS room FROM permission_requests r "
            "JOIN agents a ON a.id=r.agent_id JOIN profiles p ON p.id=a.profile_id JOIN rooms o ON o.id=a.room_id ")


def _json(value, status=200):
    return Response(json.dumps(value), status, media_type="application/json")


def _refuse(status, why):
    return _json({"error": why}, status)


class Ui:
    """The ASGI app under `path`. Its path, its one-time token and its sessions live in memory and end with the hub.

    The path is random and the cookie is limited to it, because a browser sends a cookie to every port of a
    host: without that, an agent's dev server on 127.0.0.1 would be sent the cookie. A server that learnt the path
    still is, so the cookie is not enough: signing in also gives the tab a secret, which its script sends as a
    header with every request and the browser never sends by itself. Only the one-time token leads to a secret.
    """

    def __init__(self, hub: Hub):
        self.hub = hub
        self.path = f"/ui/{secrets.token_urlsafe(16)}/"
        self.login = None      # hash of the one-time token that has been printed and not used
        self.sessions = {}     # hash of a cookie given out -> hashes of the secrets of the tabs that signed in with it
        self.ending = False    # the server is exiting: an open stream would keep it from doing so

    def invite(self):
        """A URL that signs one tab in, once. It replaces an earlier one that was not used."""
        token = _new_token()
        self.login = _hash(token)
        return f"{self.hub.base_url}{self.path}?token={token}"

    async def __call__(self, scope, receive, send):
        request = Request(scope, receive)
        try:
            response = await self._answer(request, scope["path"][len(self.path):])
        except HubError as e:  # already scrubbed
            response = _refuse(409, str(e))
        except Exception as e:
            log.error("UI request failed: %s", scrub(repr(e)))
            response = _refuse(500, "internal error")
        response.headers.update(HEADERS)
        response.headers["Content-Security-Policy"] += f"; img-src {self.hub.base_url}{self.path}looks/"  # a look's own pictures, and nothing else
        await response(scope, receive, send)

    async def _answer(self, request, name):
        if request.headers.getlist("host") != [self.hub.base_url.removeprefix("http://")]:
            return _refuse(403, "wrong Host")
        if request.method == "GET" and name in FILES:  # the page itself holds nothing: only the API does
            if "token" in request.query_params:
                return self._sign_in(request)
            file, kind = FILES[name]
            return Response((STATIC / file).read_bytes() if name else self._page(), media_type=kind)
        if not self._signed_in(request):
            return _refuse(401, "not signed in")
        if request.method == "GET" and name == "api/state":
            return _json(self._state(request.query_params))
        if request.method == "GET" and name == "api/changes":
            return StreamingResponse(self._changes(), media_type="text/event-stream")
        if request.method == "POST" and name.removeprefix("api/") in ACTIONS and name.startswith("api/"):
            if request.headers.getlist("origin") != [self.hub.base_url]:  # another port is the same site to SameSite
                return _refuse(403, "wrong Origin")
            return await self._act(name.removeprefix("api/"), await request.body())
        return _refuse(404, "nothing here")

    def _sign_in(self, request):
        if self.login is None or _hash(request.query_params["token"]) != self.login:
            return Response("This address has been used or replaced. Press Enter in Agent Room's terminal for a new one.\n",
                            401, media_type="text/plain")
        self.login = None  # used up before the cookie exists
        # A browser that is signed in keeps its cookie: another one would shut out the tabs it has open.
        cookie = next((c for c in self._cookies(request) if _hash(c) in self.sessions), None) or _new_token()
        secret = _new_token()
        self.sessions.setdefault(_hash(cookie), set()).add(_hash(secret))
        response = Response(self._page(secret), media_type="text/html")
        response.set_cookie(COOKIE, cookie, path=self.path, httponly=True, samesite="strict")
        return response

    def _page(self, secret=""):
        return (STATIC / "index.html").read_text().replace('name="secret" content=""', f'name="secret" content="{secret}"').replace(
            "looks/default.css", f"looks/{self.hub.look}.css")

    def _cookies(self, request):
        # Every cookie of that name is looked at: another local server can set one too, and must not lock the human out.
        sent = [part.strip().partition("=") for line in request.headers.getlist("cookie") for part in line.split(";")]
        return [value for name, _, value in sent if name == COOKIE]

    def _signed_in(self, request):
        secret = _hash(request.headers.get(SECRET, ""))
        return any(secret in self.sessions.get(_hash(cookie), ()) for cookie in self._cookies(request))

    async def _act(self, action, body):
        try:
            args = json.loads(body)
        except (ValueError, RecursionError):
            args = None
        if not isinstance(args, dict):
            return _refuse(400, "the arguments must be a JSON object")
        if args.keys() - ACTIONS[action]:
            return _refuse(400, f"{action} does not take every argument it was given")
        if action == "post":
            args["sender_id"] = None  # the human
        if action == "verify" and not args.get("shown"):
            return _refuse(400, "verify needs the commands that the page showed")
        method = getattr(self.hub, action)
        try:
            inspect.signature(method).bind(**args)
        except TypeError as e:
            return _refuse(400, f"{action}: {scrub(str(e))}")
        result = method(**args)
        return _json({"result": await result if inspect.isawaitable(result) else result})

    # ---- what the page shows ---------------------------------------------------------------

    async def _changes(self):
        """One event each time there may be something new to read. It carries nothing itself.
        Another one, `terminal`, carries what a terminal printed and where that begins: first all that is kept, then what is new.
        A tab that takes it slower than it comes skips what is not kept any more.
        shortcut: polls; add notifications if more than a few tabs are ever open."""
        seen, shown = None, {}
        while not (self.ending or self.hub.closing):
            bell, terminals = self.hub.bell, self.hub.terminals
            now = self.hub.db.total_changes, self.hub.connected(), self.hub.look, self.hub.choices, self.hub.levels, self.hub._wall, self.hub.wall_tried, *self.hub.pending, *((n, t.code) for n, t in terminals.items())
            if now != seen:
                seen = now
                yield "data: changed\n\n"
            for number, terminal in list(terminals.items()):
                at, text = terminal.since(shown.get(number, 0))
                if text:
                    shown[number] = at + len(text)
                    yield f"event: terminal\ndata: {json.dumps({'id': number, 'at': at, 'text': text})}\n\n"
            with suppress(TimeoutError):
                await asyncio.wait_for(bell.wait(), POLL)

    def _state(self, query):
        """Everything the page shows. No token, token hash, session id or event payload is ever part of it.

        `room` is the room shown, `limit` how many lines of its conversation, and `cards` the requests that are on
        screen, so that one that has been decided can show its outcome where it stands.
        """
        def rows(sql, *args):
            return [dict(r) for r in self.hub.db.execute(sql, args)]

        def number(name, default):
            value = query.get(name, "")
            return int(value) if value.isascii() and value.isdigit() and len(value) < 19 else default

        rooms = rows("SELECT o.id, o.name, o.project_path, o.repository, o.setup_command, o.test_command, "
                     "o.auto_turn_budget, o.auto_turns_left, o.paused, "
                     "(SELECT COUNT(*) FROM agents WHERE room_id=o.id) AS members, "
                     "EXISTS(SELECT 1 FROM agents WHERE room_id=o.id AND state='running') AS working, "
                     "substr(m.body, 1, 200) AS last, COALESCE(a.name, m.sender_kind) AS last_from, "
                     "t.state AS last_run, t.reason AS last_reason FROM rooms o "
                     "LEFT JOIN messages m ON m.id=(SELECT id FROM messages WHERE room_id=o.id AND kind!='reasoning' ORDER BY id DESC LIMIT 1) "
                     "LEFT JOIN agents a ON a.id=m.sender_agent_id LEFT JOIN test_runs t ON t.message_id=m.id ORDER BY o.id")
        members = defaultdict(list)
        for agent_id, room_id in self.hub.db.execute("SELECT id, room_id FROM agents"):
            members[room_id].append(agent_id)
        tasks = {launch.agent_id: launch.job for launch in self.hub.launches.values() if launch.job and "clock" in launch.job}  # those that have begun
        for r in rooms:  # a cost of none: no agent there has a program that says it
            r["ponytail"] = self.hub.level(r["id"])
            r["working"] = r["working"] or any(n in tasks for n in members[r["id"]])  # also between two turns of a task
            r["spent"] = {what: sum(known) if (known := [s[what] for n in members[r["id"]] if (s := self.hub.spent.get(n, {})).get(what) is not None]) or what != "total_cost_usd" else None
                          for what in ("turns", "duration_ms", "total_tokens", "total_cost_usd")}
        room = number("room", 0)
        if room not in [r["id"] for r in rooms]:
            room = rooms[0]["id"] if rooms else None
        limit = number("limit", 200)
        messages = rows("SELECT m.id, m.sender_kind, a.name AS sender, m.kind, m.source, m.body, m.created_at FROM messages m "
                        "LEFT JOIN agents a ON a.id=m.sender_agent_id WHERE m.room_id=? ORDER BY m.id DESC LIMIT ?",
                        room, limit + 1)[::-1]
        # One line each in the conversation. What the hub allows by itself, its own room tools, is not one: the message is.
        answers = rows(f"{REQUESTS} WHERE a.room_id=? AND r.status!='pending' AND NOT (r.status='allowed' AND "
                       "r.decided_by='builtin') ORDER BY r.decided_at DESC, r.id DESC LIMIT ?", room, limit + 1)[::-1]
        lines = []  # both, in order: a decision goes before the first message that is not earlier
        for message in messages:
            while answers and answers[0]["decided_at"] <= message["created_at"]:
                lines.append({**answers.pop(0), "before": message["id"]})
            lines.append(message)
        lines += [{**answer, "before": None} for answer in answers]
        newest = lines[max(len(lines) - limit, 0):]
        shown, answers = [n for n in newest if "body" in n], [n for n in newest if "before" in n]
        deliveries = shown and rows("SELECT d.message_id, a.name, d.state FROM deliveries d JOIN agents a ON a.id=d.agent_id "
                                    "WHERE a.room_id=? AND d.message_id>=? ORDER BY a.id", room, shown[0]["id"])
        for message in shown:
            message["to"] = [(d["name"], d["state"]) for d in deliveries if d["message_id"] == message["id"]]
        folders = {row["id"]: row["worktree_path"] for row in rows("SELECT id, worktree_path FROM agents WHERE room_id=?", room)}
        cards = {int(c) for c in query.get("cards", "").split(",") if c.isascii() and c.isdigit() and len(c) < 19}
        ids = ",".join(map(str, sorted(cards | self.hub.pending.keys())))  # whole numbers, checked above
        return {
            "live": self.hub.live, "connected": self.hub.connected(), "sandbox": fence.MAC, "only_turbo": self.hub.only_turbo, "needs_git": self.hub.needs_git, "no_turbo": room and self.hub.no_turbo(room), "look": self.hub.look, "rooms": rooms, "room": room,
            "tasks": sorted(tasks),  # of every room
            "terminals": [{"id": n, "room": t.room_id, "code": t.code} for n, t in self.hub.terminals.items()],  # code: null while it runs
            "profiles": rows("SELECT p.id, p.provider, p.name, p.config_dir, p.binary_path, l.provider IS NOT NULL AS locked "
                             "FROM profiles p LEFT JOIN provider_locks l ON l.profile_id=p.id ORDER BY p.provider, p.id"),
            "agents": [{**a, "branch": self.hub.branch({**a, "worktree_path": folders[a["id"]]}), "launched": a["id"] in self.hub.launches, "uses": getattr(getattr(self.hub.launches.get(a["id"]), "adapter", None), "model", None), **self.hub.choices.get(a["id"], {}), **({"mode": TURBO} if self.hub.choices.get(a["id"], {}).get(TURBO) else {}),
                        **({"until": tasks[a["id"]]["until"]} if a["id"] in tasks else {})} for a in rows(
                "SELECT a.id, a.name, a.kind, a.permission_mode AS mode, a.state, a.state_reason AS reason, a.exit_confirmed, "
                f"a.attach_token_hash IS NOT NULL AS has_token, a.branch, {SEAT}, p.provider, p.name AS profile FROM agents a "
                "JOIN profiles p ON p.id=a.profile_id WHERE a.room_id=? ORDER BY a.id", room)],
            "messages": shown, "older": len(lines) > limit,
            # The newest first: the last ones, whatever has not ended, and the one behind each message that is shown.
            "runs": rows(
                "SELECT t.id, a.name AS agent, t.commit_sha, t.setup_command, t.command AS test_command, t.state, t.reason, "
                "t.exit_code, t.duration_ms, t.output_tail, t.message_id, t.created_at FROM test_runs t "
                "LEFT JOIN agents a ON a.id=t.requested_by_agent_id WHERE t.room_id=? AND (t.id IN "
                f"(SELECT id FROM test_runs WHERE room_id=? ORDER BY id DESC LIMIT ?) OR t.state IN {UNFINISHED} OR t.message_id>=?) "
                "ORDER BY t.id DESC", room, room, RUNS, shown[0]["id"] if shown else None),
            "answers": [{k: r[k] for k in LINE} | self._asked(r["tool"], r["input_json"]) for r in answers],
            "requests": [self._request(r) for r in rows(f"{REQUESTS} WHERE r.id IN ({ids}) ORDER BY r.id")],
            "decisions": [self._asked(r["tool"], r["input_json"]) | self._request(r) for r in rows(
                f"{REQUESTS} WHERE a.room_id=? AND r.status!='pending' ORDER BY r.decided_at DESC, r.id DESC LIMIT ?",
                room, DECISIONS)],
            "rules": [{**r, **self._rule_input(r)} for r in rows(
                "SELECT r.id, r.scope, r.tool, r.subject, r.decision, COALESCE(a.name, o.name) AS name, "
                "h.name AS home FROM permission_rules r "
                "LEFT JOIN rooms o ON r.scope='room' AND o.id=r.scope_id "
                "LEFT JOIN agents a ON r.scope='agent' AND a.id=r.scope_id LEFT JOIN rooms h ON h.id=a.room_id "
                "WHERE NOT (r.scope='agent' AND r.scope_id IS NULL) ORDER BY r.id")],
        }

    def _request(self, row):
        """One permission request. Each field of its input is given as text, exactly: a browser would round a long number."""
        stored, subject = row.pop("input_json"), row.pop("subject")
        kind, main = _action(row["tool"]) or (None, None)  # what sort of action it is, and the field that says which one
        try:
            fields = self._fields(json.loads(stored), row["tool"])
        except RecursionError:  # nested too deep to lay out: as it is stored
            fields = [("input", stored)]
        return {**row, "waiting": row["id"] in self.hub.pending, "redacted": REDACTED in subject, "kind": kind, "main": main, "input": fields}

    def _fields(self, fields, tool):
        if not isinstance(fields, dict):
            return []
        if tool == "commandExecution":  # what Codex itself says once more of the command. It stays on record, and in the rules
            fields = {k: v for k, v in fields.items() if k != "commandActions" and (k, v) not in (("kind", "command"), ("environmentId", "local"))}
        return [(k, v if isinstance(v, str) else json.dumps(v, indent=2, ensure_ascii=False)) for k, v in fields.items()]

    def _rule_input(self, rule):
        """What a rule matches, as a request shows it. A command's subject is JSON, and so are a verification's commands; a path, URL or query is that text."""
        kind, main = _action(rule["tool"]) or (None, None)
        try:
            fields = json.loads(rule["subject"]) if kind in ("command", "mcp_tool", "verify") else None
            fields = self._fields(fields, rule["tool"]) if isinstance(fields, dict) else None
        except (ValueError, RecursionError):
            fields = None
        if fields is None:
            main, fields = "subject", [("subject", rule["subject"])]
        return {"kind": kind, "main": main, "input": fields}

    def _asked(self, tool, stored):
        """What a decided request asked for, for one line: the start of it. `told` says that this is the field its kind is about,
        or the question. Otherwise it is all of the fields, and only the tool's name says what they are for."""
        kind, main = _action(tool) or (None, None)
        try:
            fields = json.loads(stored)
            fields = fields if isinstance(fields, dict) else {}
            what = str(fields.get("commit"))[:12] if kind == "verify" else fields.get(main)  # as beside its result
            if tool.endswith("__elicitation") and fields.keys() <= QUESTION and isinstance(fields.get("message"), str):
                kind, what = "question", " ".join(v for v in (fields["message"], fields.get("url")) if isinstance(v, str))
            own = fields.get("questions") if tool == "AskUserQuestion" and len(fields) == 1 else None
            if isinstance(own, list) and all(isinstance(q, dict) and q.keys() <= QUESTIONS and isinstance(q.get("question"), str) for q in own):
                kind, what = "question", " ".join(q["question"] for q in own)
            told = isinstance(what, str) and bool(what.strip())
            if not told:
                what = ", ".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fields.items())
        except RecursionError:
            told, what = False, stored
        what = what[:200] + "\u2026" * (len(what) > 200)
        return {"kind": kind, "told": told, "what": what.replace("\n", " \u23ce ")}
