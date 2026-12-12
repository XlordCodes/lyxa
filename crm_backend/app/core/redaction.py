# app/core/redaction.py
"""
Take credentials out of a string before it is logged or stored.

The failure this exists for: a database driver's error message can quote the
connection string it was given, and a connection string carries the password.
That message then travels - into a log line, into an error table, into a
monitoring tool - and a credential has left the process inside something that
looks like a harmless stack trace.

The rule is deliberately narrow: redact the shapes a credential actually takes
in a URL or a key=value pair, and leave everything else alone. Over-redacting a
message makes a real failure unreadable, which is its own kind of damage.
"""

import re
from typing import Optional

# scheme://user:password@host - the password half of the userinfo.
_URL_CREDENTIAL = re.compile(
    r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.\-]*://)(?P<user>[^:/@\s]*):(?P<password>[^@/\s]+)@"
)

# password=..., passwd=..., api_key=..., apikey=..., token=..., secret=...
# Quoted or bare, one value.
_KEY_VALUE_CREDENTIAL = re.compile(
    r"(?P<key>\b(?:password|passwd|pwd|api[_-]?key|secret|token|access[_-]?token|authorization)\b[\"']?\s*[=:]\s*)"
    r"(?P<quote>['\"]?)(?P<value>[^'\"\s,;&]+)(?P=quote)",
    re.IGNORECASE,
)

# An Authorization header value, however it is written.
_BEARER = re.compile(r"(?P<prefix>\bBearer\s+)(?P<token>[A-Za-z0-9\-._~+/]+=*)", re.IGNORECASE)

REDACTED = "***"


def redact_secrets(text: Optional[str], limit: Optional[int] = None) -> str:
    """
    The same text with credentials replaced by ***.

    ``limit`` truncates first, so a long driver message does not push the rest
    of a log line out of the way; truncation happens before redaction so a
    password cannot survive by being cut in half.
    """
    if not text:
        return ""
    out = str(text)
    if limit is not None and len(out) > limit:
        out = out[:limit]
    out = _URL_CREDENTIAL.sub(lambda m: f"{m.group('scheme')}{m.group('user')}:{REDACTED}@", out)
    # Before the key/value rule, because "Authorization: Bearer x" would
    # otherwise match on the word Bearer and leave the token behind it.
    out = _BEARER.sub(lambda m: f"{m.group('prefix')}{REDACTED}", out)
    out = _KEY_VALUE_CREDENTIAL.sub(lambda m: f"{m.group('key')}{m.group('quote')}{REDACTED}{m.group('quote')}", out)
    return out
