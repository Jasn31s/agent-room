"""Make data safe to persist: no credentials, no raw private reasoning (ARCHITECTURE §7)."""
import re

REDACTED = "[REDACTED]"

# Key names (normalized to snake_case) whose values are secrets. Numbers under them are kept,
# so usage counts such as input_tokens survive.
_SECRET_KEY = re.compile(
    r"(?:^|_)(?:tokens?|secrets?|password|passwd|api_?key|authorization|auth|cookies?"
    r"|credentials?|private_key|session_key|access_key)(?:_|$)"
)
# shortcut: known secret shapes only; an unknown format in free text is not caught. Add patterns found in live fixtures.
_SECRET_SHAPE = re.compile(
    "|".join([
        r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}",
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
_RAW_REASONING_METHODS = {"item/reasoning/textDelta"}
_RAW_REASONING_UPDATES = {"agent_thought_chunk"}  # unverified as summaries until live tests (§3.3)


class _RawReasoning(Exception):
    pass


def scrub(text: str, secrets=()) -> str:
    """Redact credential-shaped substrings and the exact values in `secrets`."""
    for s in secrets:
        text = text.replace(s, REDACTED)
    return _SECRET_SHAPE.sub(REDACTED, text)


def sanitize(obj, secrets=()):
    """Return a copy of a JSON-like value that is safe to store, or None if it is raw reasoning."""
    try:
        return _clean(obj, tuple(secrets), False)
    except _RawReasoning:
        return None


def _is_secret_key(key: str) -> bool:
    snake = re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", key).lower().replace("-", "_")
    return bool(_SECRET_KEY.search(snake))


def _clean(o, secrets, under_secret_key):
    if isinstance(o, dict):
        if o.get("method") in _RAW_REASONING_METHODS or o.get("sessionUpdate") in _RAW_REASONING_UPDATES:
            raise _RawReasoning
        drop = {"encrypted_content"}
        kind = o.get("type")
        if kind == "thinking":
            drop.add("signature")
        elif kind == "redacted_thinking":
            drop.add("data")
        elif kind == "reasoning":  # Codex: keep `summary`, drop raw `content`
            drop.add("content")
        return {
            k: _clean(v, secrets, under_secret_key or _is_secret_key(str(k)))
            for k, v in o.items()
            if k not in drop
        }
    if isinstance(o, list):
        return [_clean(v, secrets, under_secret_key) for v in o]
    if isinstance(o, str):
        return REDACTED if under_secret_key else scrub(o, secrets)
    return o
