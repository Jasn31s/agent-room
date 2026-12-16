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

# Key names (normalized to snake_case) whose values are secrets. Numbers under them are kept,
# so usage counts such as input_tokens survive.
_SECRET_KEY = re.compile(
    r"(?:^|_)(?:tokens?|secrets?|password|passwd|api_?key|authorization|auth|cookies?"
    r"|credentials?|private_key|session_key|access_key)(?:_|$)"
)
# shortcut: known secret shapes only; an unknown format in free text is not caught. Add patterns found in live fixtures.
_SECRET_SHAPE = re.compile(
    "|".join([
        TOKEN_PREFIX + r"[A-Za-z0-9_-]{43}",
        r"(?i:\bBearer)\s+[A-Za-z0-9._~+/=-]{8,}",
        r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}",
        r"\bgh[pousr]_[A-Za-z0-9]{20,}",
        r"\bgithub_pat_[A-Za-z0-9_]{20,}",
        r"\bAKIA[0-9A-Z]{16}\b",
        r"\bAIza[0-9A-Za-z_-]{35}",
        r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
        r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
        "[\ud800-\udfff]+",  # half a character: not a secret, but SQLite cannot store it, so it must not stay
    ]),
    re.S,
)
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


class _RawReasoning(Exception):
    pass


def scrub(text: str) -> str:
    """Redact credential-shaped substrings, including this hub's own tokens."""
    return _SECRET_SHAPE.sub(REDACTED, text)


def sanitize(obj):
    """A copy of a JSON-like value that is safe to store or show, or None if it is raw reasoning.

    Every change it makes leaves the REDACTED marker in place of what was removed, so a caller can
    tell that the value no longer identifies exactly what was sent.
    """
    try:
        return _clean(obj, False)
    except (_RawReasoning, RecursionError):  # nested too deeply to judge: not kept either
        return None


def _snake(key: str) -> str:
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", key).lower().replace("-", "_")


def _clean(o, under_secret_key):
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
            safe_key = key if scrub(key) == key else REDACTED  # a secret used as a mapping key
            out[safe_key] = REDACTED if name in drop else _clean(v, under_secret_key or bool(_SECRET_KEY.search(name)))
        return out
    if isinstance(o, list):
        return [_clean(v, under_secret_key) for v in o]
    if isinstance(o, str):
        return REDACTED if under_secret_key else scrub(o)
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
    if type(o) is int or (type(o) is float and math.isfinite(o)):
        return o
    return None


def _harvest(o, summaries, usage, depth=0):
    """Collect what an unclassified provider payload may leave behind: explicit summaries and usage.

    Only from recognized places: a reasoning item's own `summary`, a usage mapping, and whatever a
    known envelope key holds. An event that is raw reasoning is not searched at all.
    """
    if isinstance(o, list):
        for part in o:
            _harvest(part, summaries, usage, depth)
        return
    if not isinstance(o, dict) or depth >= MAX_DEPTH:
        return
    if o.get("method") in _RAW_REASONING_METHODS or o.get("sessionUpdate") in _RAW_REASONING_UPDATES:
        return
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
        session_id = event.get("session_id")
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
    if kind in ("violation", "exit"):
        return {"type": kind, "detail": _text(event.get("detail"), DETAIL_LIMIT) or ""}
    if kind in ("usage", "raw"):
        summaries, usage = [], {}
        _harvest(event if kind == "raw" else {"usage": event}, summaries, usage)
        kept = {"type": kind, **({"summaries": summaries} if summaries else {}), **({"usage": usage} if usage else {})}
        return kept if len(kept) > 1 else None
    return None
