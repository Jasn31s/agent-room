"""Make data safe to persist or show: no credentials, no raw private reasoning (ARCHITECTURE §7).

Two tools with different defaults:
- `sanitize()` keeps a JSON-like value and redacts what it recognizes. It is for data the human must
  still be able to read, such as a permission request's input.
- `persistable()` keeps only known fields of known adapter event types and discards the rest. It is
  for provider events, whose shape the hub does not control.
"""
import math
import re

REDACTED = "[REDACTED]"
# Every credential this hub issues starts with this prefix, so any copy of one can be recognized by
# shape, on any output path, without the hub keeping the plaintext.
TOKEN_PREFIX = "aroom_"

# Key names whose values are secrets, in any spelling: a key is cut into words (at separators, at camelCase
# and acronym borders, at digits) and judged by its words and by the words run together, so that `apiKeys`,
# `DBPassword`, `ACCESSTOKEN`, `auth.token` and `authorizationheader` are all caught. The vocabulary is closed
# and stated here in full. Anywhere in the words run together: _SECRET_IN_KEY. As a word of its own, because it
# is also part of ordinary words (`pass` in `bypass`, `pw` in `pwd`): _SECRET_WORDS; and `auth`, alone or at
# the end of a word (`basicauth`, not `author`). The short forms are ambiguous and are read as a secret on
# purpose. Deliberately not on the list, because they are ordinary names far more often: `pin`, `key`,
# `signature`, `dsn`; a value under one of those is judged by its shape only.
_KEY_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")
_SECRET_IN_KEY = re.compile(r"token|secret|password|passwd|passphrase|passcode|credential|creds|cookie|authori[sz]ation"
                            r"|authentication|bearer|jwt"
                            r"|(?:api|private|priv|session|access|signing|ssh|encryption|master|client)keys?")
_SECRET_WORDS = frozenset(("pwd", "pass", "pw", "psk", "otp", "cred"))
# Where an `sk-` key may begin: after anything but a letter or a digit (`_` too: `mcp__srv__sk-...`), or
# right after an escape. In the repr() of a text and in JSON, a newline before a key is written `\n`, and its
# `n` would otherwise hide the beginning; in a URL a space is written `%20`. Only that one prefix needs a
# boundary (and `xapp-`, for `sandboxapp-...`), to stay out of `task-ant-...` and `risk-...`; every other prefix is distinctive and is taken
# wherever it stands, also right after a letter (`-p<key>`, a colour code that ends in `m`).
# shortcut: an `sk-` or `xapp-` key written directly after a letter or a digit is not recognized. Upgrade by matching
# such a key on its length and alphabet once live fixtures show what a key never looks like.
_B = (r"(?:(?<![A-Za-z0-9])|(?<=\\[abfnrtv])|(?<=\\x[0-9a-fA-F]{2})|(?<=\\u[0-9a-fA-F]{4})|(?<=\\U[0-9a-fA-F]{8})"
      r"|(?<=%[0-9a-fA-F]{2}))")
_B64 = "[A-Za-z0-9_-]"
# shortcut: known secret shapes only; an unknown format in free text is not caught. Add patterns found in live fixtures.
# One pass per kind of shape, in this order, each over what the passes before it left. A pattern therefore
# never has to begin inside text that another one consumed, and none can leave half of another's secret:
# - what a pass removes ends in `]`, so what stood right behind it begins at a boundary for the passes after it;
# - what is written together with a secret is redacted with it, as far as letters and digits go on with only
#   the punctuation a key or token can have inside it (_REST: `_`, `-`, `.`, `~`), so a second secret joined to
#   the first (`<key>_<jwt>`, `<key><key>`) goes with it instead of losing only its beginning. A `/`, a `=` or a
#   space ends it: the rest of a path, a URL or a command stays readable to whoever has to approve it;
# - the two shapes with a space in them come first, before any pass could take their first word and leave the
#   rest. For the same reason a value that itself ends in `Bearer` is followed by one more value.
# Every pass costs time in proportion to the text: a failed attempt either reads a bounded number of characters
# or can begin only once in each run of characters it reads (tests time them all).
_REST = r"(?:[_.~-]*[A-Za-z0-9]+)*+"
_SHAPES = [re.compile(pattern, re.S) for pattern in (
    # A private key, up to its END line, else up to the next key or the end of the text. Written so that
    # many BEGIN lines without an END cost time in proportion to the text, not to its square.
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----(?:(?!-----(?:BEGIN|END) ).)*"
    r"(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----)?",
    # `Bearer <value>` in any letter case, wherever it stands, the space written as one, as `+` or as a URL escape.
    # shortcut: `+` and `%XX` are separator and value both, so `q=bearer+token+expired` goes up to the next `&`:
    # too much is hidden, never too little. Upgrade with a value class per separator if approvals suffer.
    r"(?i:Bearer)(?:\s|\+|%[0-9A-Fa-f]{2})+[A-Za-z0-9_.~+/=%-]{8,}+"
    r"(?:(?<=(?i:Bearer))(?:\s|\+|%[0-9A-Fa-f]{2})+[A-Za-z0-9_.~+/=%-]{8,}+)*+",
    # This hub's own tokens, wherever they stand: no boundary is asked for. The whole run of token characters
    # goes, not just 43 of them: `aroom_` and a few characters in front of a token would otherwise use the
    # match up and leave the token's own characters behind. And a token whose last characters one of the two
    # passes above took for its own beginning (a token that ends in `-`, then `----BEGIN ...`) goes too.
    TOKEN_PREFIX + r"(?:[A-Za-z0-9_-]{43,}+" + _REST + r"|[A-Za-z0-9_-]{37,42}(?=\[REDACTED\]))",
    # A JWT or JWE (_REST also takes the disclosures an SD-JWT carries behind it, `~...~...`). In a run like
    # `eyJeyJeyJ...` every `eyJ` could be a start, and each would read the rest of the run. An attempt therefore
    # begins only where such a run begins, takes the run's first `eyJ` for good, and keeps what stood before it,
    # which the next pass reads like any other text.
    rf"(?<!{_B64})(?>(?P<kept>{_B64}*?)eyJ){_B64}{{8,}}+\.{_B64}*+\.{_B64}{{8,}}+" + _REST,
    # The shapes that are one word: one test of the first letter for all of them.
    r"(?=[sgAx])(?:" + "|".join([
        rf"{_B}sk-[A-Za-z0-9_-]{{16,}}+",
        r"gh[pousr]_[A-Za-z0-9]{20,}+",
        r"github_pat_[A-Za-z0-9_]{20,}+",
        r"A[KS]IA[0-9A-Z]{16}",
        r"AIza[0-9A-Za-z_-]{35}",
        r"xox[abeprs]-[A-Za-z0-9-]{10,}+",
        rf"{_B}xapp-[A-Za-z0-9-]{{10,}}+",  # bounded like `sk-`: `sandboxapp-production` is a name
    ]) + ")" + _REST,
    "[\ud800-\udfff]+",  # half a character: not a secret, but SQLite cannot store it, so it must not stay
)]
# Whole events that carry raw reasoning text rather than a summary.
# Tuples, not sets: a malformed payload may put an unhashable value where a name belongs.
_RAW_REASONING_METHODS = ("item/reasoning/textDelta",)
_RAW_REASONING_UPDATES = ("agent_thought_chunk",)  # unverified as summaries until live tests (§3.3)
_THOUGHT_BLOCKS = ("thinking", "thinking_delta", "signature_delta")
_USAGE_KEYS = ("usage", "token_usage")
# A usage label is text the provider chose, so it is not judged by secret shapes: it is kept only if it is
# built from these words, in snake_case or camelCase. Adding a word needs a fixture test (§7).
_COUNTER_WORDS = frozenset(
    "input output total tokens token count counts usage cache cached creation read write reasoning thoughts "
    "prompt completion candidates last model context window max requests web search fetch server tool use "
    "ephemeral 5m 1h duration ms api cost usd num turns".split())
# Where an unclassified provider event nests the part that matters. Nothing else in it is searched,
# so a branch that is raw, secret or private is never read for a summary or a count.
_ENVELOPES = ("event", "payload", "params", "message", "item")
MAX_DEPTH = 8  # how far such nesting is followed; a real event is two or three levels deep
SUMMARY_LIMIT, DETAIL_LIMIT, SESSION_ID_LIMIT = 2000, 500, 200
# A tool run an adapter classified (§3, §9): its action type from this list, and the tool's name if it is an identifier.
_TOOL_ACTIONS = ("command", "file_change", "file_read", "network", "mcp_tool", "other")
_TOOL_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,127}")
_DIGEST = re.compile(r"[0-9a-f]{64}")  # a record's `ref`: a SHA-256 naming the item it reports, never its ids


class _RawReasoning(Exception):
    pass


def scrub(text: str) -> str:
    """Redact credential-shaped substrings, including this hub's own tokens."""
    for shape in _SHAPES:
        text = shape.sub(lambda m: (m.groupdict().get("kept") or "") + REDACTED, text)
    return text


def sanitize(obj):
    """A copy of a JSON-like value that is safe to store or show, or None if it is raw reasoning.

    Every change it makes leaves the REDACTED marker in place of what was removed, so a caller can
    tell that the value no longer identifies exactly what was sent.
    """
    try:
        return _clean(obj, False, True)
    except (_RawReasoning, RecursionError):  # nested too deeply to judge: not kept either
        return None


def _snake(key: str) -> str:
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", key).lower().replace("-", "_")


def _names_secret(key: str) -> bool:
    words = [w.lower() for w in _KEY_WORDS.findall(key)]
    return bool(_SECRET_IN_KEY.search("".join(words)) or any(w in _SECRET_WORDS or w.endswith("auth") for w in words))


def _usage(key: str) -> bool:
    """A key that names a secret and is a usage label all the same: two or more counter words that end in what
    is counted. `input_tokens`, `token_count` and `token_usage` are; `token`, `tokens`, `pin_token` and `api_token` are not."""
    words = _snake(key).split("_")
    return len(words) > 1 and _counter(key) and words[-1] in ("tokens", "count", "counts", "usage")


def _clean(o, under_secret_key, counts):
    """`counts`: a number here may stay. Under a key that names a secret only a usage count may: a number
    under `password`, `pin_token` or `api_token` is as secret as text would be, one under `input_tokens` is a count."""
    if isinstance(o, dict):
        if o.get("method") in _RAW_REASONING_METHODS or o.get("sessionUpdate") in _RAW_REASONING_UPDATES:
            raise _RawReasoning
        drop = {"encrypted_content"}
        kind = o.get("type")
        if kind in _THOUGHT_BLOCKS:  # thought text is kept only where an adapter labels it a summary
            drop.update(("signature", "thinking"))
        elif kind == "redacted_thinking":
            drop.add("data")
        elif kind == "reasoning":  # Codex: keep `summary`, drop raw `content`
            drop.add("content")
        out = {}
        for k, v in o.items():
            key = str(k)
            name = _snake(key)  # aliases such as encryptedContent are judged by one spelling
            # A secret used as a mapping key: one that has a known shape, and under a secret-named key
            # (`tokens: {<token>: ...}`) every key that is not itself a usage label.
            safe_key = key if scrub(key) == key and (not under_secret_key or _counter(key)) else REDACTED
            secret = _names_secret(key)
            out[safe_key] = REDACTED if name in drop else _clean(
                v, under_secret_key or secret, counts and (not secret or _usage(key)))
        return out
    if isinstance(o, (list, tuple)):  # a tuple reaches here from Python callers and is stored as a list
        return [_clean(v, under_secret_key, counts) for v in o]
    if isinstance(o, str):
        return REDACTED if under_secret_key else scrub(o)
    if type(o) in (int, float) and not counts:
        return REDACTED
    return o


def _text(value, limit):
    return scrub(value)[:limit] if isinstance(value, str) and value else None


def _counter(key) -> bool:
    return isinstance(key, str) and len(key) <= 64 and all(w in _COUNTER_WORDS for w in _snake(key).split("_"))


def _numbers(o, depth=0):
    """Numeric leaves under known counter names: all that is kept of a usage report."""
    if isinstance(o, dict):
        if depth >= MAX_DEPTH:
            return None
        kept = {k: _numbers(v, depth + 1) for k, v in o.items() if _counter(k)}
        return {k: v for k, v in kept.items() if v not in (None, {})}
    if (type(o) is int and abs(o) < 2 ** 63) or (type(o) is float and math.isfinite(o)):  # a count SQLite and JSON can hold
        return o
    return None


def _harvest(o, summaries, usage, depth=0):
    """Collect what an unclassified provider payload may leave behind: explicit summaries and usage.

    Only from recognized places: a reasoning item's own `summary`, a usage mapping, and whatever a
    known envelope key holds. An event that is raw reasoning is not searched at all.
    """
    if depth >= MAX_DEPTH:
        return
    if isinstance(o, list):
        for part in o:
            _harvest(part, summaries, usage, depth + 1)
        return
    if not isinstance(o, dict):
        return
    if o.get("method") in _RAW_REASONING_METHODS or o.get("sessionUpdate") in _RAW_REASONING_UPDATES:
        return
    if o.get("type") in (*_THOUGHT_BLOCKS, "redacted_thinking"):
        return  # a thought block is private whatever it wraps
    if o.get("type") == "reasoning":  # Codex: `summary` is the provider's summary, `content` the raw text
        summary = o.get("summary")
        for part in summary if isinstance(summary, list) else [summary]:
            if isinstance(part, str) and part:
                summaries.append(scrub(part)[:SUMMARY_LIMIT])
    for k, v in o.items():
        label = _snake(k) if isinstance(k, str) else None
        if label in _USAGE_KEYS:
            counts = _numbers(v)
            if isinstance(counts, dict):  # a scalar or a list where the mapping belongs is ignored
                usage.update(counts)
        elif label in _ENVELOPES:
            _harvest(v, summaries, usage, depth + 1)


def persistable(event):
    """The part of an adapter event that may be stored, or None when nothing may be (§7).

    Known fields of known event types only. An unfamiliar type, an unfamiliar field, thought text
    that is not labelled a summary: all discarded. Accepting a new field needs a fixture test first.
    """
    if not isinstance(event, dict):
        return None
    kind = event.get("type")
    if kind == "session":
        session_id = event.get("session_id", "")
        if session_id is None:  # the CLI has no such conversation any more
            return {"type": kind, "session_id": None}
        ok = isinstance(session_id, str) and 0 < len(session_id) <= SESSION_ID_LIMIT and scrub(session_id) == session_id
        return {"type": kind, "session_id": session_id} if ok else None
    if kind == "state":
        return {"type": kind, "state": event["state"]} if event.get("state") in ("idle", "running") else None
    if kind == "text":
        text = _text(event.get("text"), 20_000)
        return {"type": kind, "text": text} if text else None
    if kind == "reasoning":  # an adapter's explicit statement that this text is a provider summary
        text = _text(event.get("text"), SUMMARY_LIMIT)
        return {"type": kind, "text": text} if text else None
    ref = event.get("ref")
    ref = {"ref": ref} if kind in ("tool", "violation") and isinstance(ref, str) and _DIGEST.fullmatch(ref) else {}
    if kind in ("violation", "exit"):
        return {"type": kind, "detail": _text(event.get("detail"), DETAIL_LIMIT) or "", **ref}
    if kind == "tool":  # a classified tool run: what ran, never its input or output; unclassified, nothing
        action, name = event.get("action"), event.get("tool")
        named = isinstance(name, str) and _TOOL_NAME.fullmatch(name) and scrub(name) == name
        return {"type": kind, "action": action, **ref,
                **({"tool": name} if named else {})} if action in _TOOL_ACTIONS else None
    if kind in ("usage", "raw"):
        summaries, usage = [], {}
        _harvest(event if kind == "raw" else {"usage": event}, summaries, usage)
        kept = {"type": kind, **({"summaries": summaries} if summaries else {}), **({"usage": usage} if usage else {})}
        return kept if len(kept) > 1 else None
    return None
