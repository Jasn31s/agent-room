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
    ]),
    re.S,
)
# Whole events that carry raw reasoning text rather than a summary.
# Tuples, not sets: a malformed payload may put an unhashable value where a name belongs.
_RAW_REASONING_METHODS = ("item/reasoning/textDelta",)
_RAW_REASONING_UPDATES = ("agent_thought_chunk",)  # unverified as summaries until live tests (§3.3)
_THOUGHT_BLOCKS = ("thinking", "thinking_delta", "signature_delta")
_USAGE_KEYS = ("usage", "token_usage")
_PLAIN_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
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
    except _RawReasoning:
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


def _numbers(o):
    """Numeric leaves under plain keys: all that is kept of a usage report."""
    if isinstance(o, dict):
        kept = {k: _numbers(v) for k, v in o.items() if isinstance(k, str) and _PLAIN_KEY.fullmatch(k)}
        return {k: v for k, v in kept.items() if v not in (None, {})}
    if type(o) is int or (type(o) is float and math.isfinite(o)):
        return o
    return None


def _harvest(o, summaries, usage):
    """Collect what an unclassified provider payload may leave behind: explicit summaries and usage."""
    if isinstance(o, dict):
        if o.get("type") == "reasoning":
            summary = (sanitize(o) or {}).get("summary")
            for part in summary if isinstance(summary, list) else [summary]:
                if isinstance(part, str) and part and part != REDACTED:
                    summaries.append(part[:SUMMARY_LIMIT])
        for k, v in o.items():
            if isinstance(k, str) and _snake(k) in _USAGE_KEYS:
                usage.update(_numbers(v) or {})
            else:
                _harvest(v, summaries, usage)
    elif isinstance(o, list):
        for v in o:
            _harvest(v, summaries, usage)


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
