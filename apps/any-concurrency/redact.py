"""redact.py — what «כל מקביל» never keeps of a request it shows: the value of a query key that is a credential.

The edge's access log holds the whole request URI, and on 2026-11-28 Exampleu's «כל מקביל» held Meet's room JWTs
(`/xmpp-websocket?room=…&token=eyJ…`) in its spans' labels — every reader of that view saw a token it could join with.
The key stays, so the row still says what the request was; the value becomes «…». Standard library only.
"""
import re

_SECRET_QUERY_RE = re.compile(
    r"([?&](?:token|access_token|id_token|refresh_token|jwt|code|key|api_key|apikey|sig|signature|password|pass|secret|"
    r"auth|session|st|otp)=)[^&#\s]*", re.I)


def redact_query(path: str) -> str:
    """`/x?room=a&token=eyJ…` → `/x?room=a&token=…`; a path with no query is returned as it is."""
    return _SECRET_QUERY_RE.sub(r"\1…", path) if path and "?" in path else path


def redact_query_string(query: str) -> str:
    """The same for a query string given apart from its path (`room=a&token=…`)."""
    return redact_query("?" + query)[1:] if query else query
