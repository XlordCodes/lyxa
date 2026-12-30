# app/services/captcha.py
"""
The challenge a person answers before a workspace is created.

Signup is the one route that makes a new workspace from nothing and needs no
session to reach it, so it is the one route a script can call a thousand times an
hour. There was nothing in front of it at all. This is the something: the server
issues a small sum, keeps the answer for five minutes, and a signup that does not
carry that answer is refused before a single row is written.

Three deliberate choices:

- **The answer is never in the token.** The challenge is an id the server looks
  up, not a signed blob that carries its own answer, so a caller cannot decode
  anything. The id is unguessable and single-use.
- **Single use, even when wrong.** The stored answer is taken out of the store
  before it is compared, so a wrong guess burns the challenge. A challenge that
  survives a wrong answer is a free retry for whoever is guessing.
- **Unavailable means refused, not allowed.** If the store cannot be reached the
  route answers 503 rather than letting signups through unverified. The AI quota
  limiter chooses the other way because a cache blip should not take the
  assistant offline; signup is the opposite case - the thing being protected is
  the whole point of the route, and there is no account yet to inconvenience.
"""

import hmac
import logging
import secrets
from dataclasses import dataclass
from typing import Optional

from app.core.cache import redis_kwargs

logger = logging.getLogger(__name__)

#: How long a challenge stays answerable. Long enough to type a password, short
#: enough that a harvested challenge is not worth anything later.
CHALLENGE_TTL_SECONDS = 300

KEY_PREFIX = "signup:captcha"

_sync_client = None


class CaptchaUnavailable(Exception):
    """The challenge store could not be reached, so nothing can be verified."""


@dataclass(frozen=True)
class Challenge:
    id: str
    question: str
    expires_in: int


def _client():
    """The sync Redis client, made on first use the way the counters make theirs."""
    global _sync_client
    if _sync_client is None:
        import redis as sync_redis

        _sync_client = sync_redis.Redis(**redis_kwargs(), decode_responses=True)
    return _sync_client


def _key(challenge_id: str) -> str:
    return f"{KEY_PREFIX}:{challenge_id}"


def issue() -> Challenge:
    """A new challenge, stored with its answer."""
    left = secrets.randbelow(8) + 2
    right = secrets.randbelow(8) + 2
    challenge_id = secrets.token_urlsafe(18)
    try:
        _client().set(_key(challenge_id), str(left + right), ex=CHALLENGE_TTL_SECONDS)
    except Exception as exc:  # a store that cannot be reached cannot verify
        logger.error(f"Captcha store unavailable: {exc}")
        raise CaptchaUnavailable("the challenge store could not be reached") from exc
    return Challenge(
        id=challenge_id,
        question=f"What is {left} + {right}?",
        expires_in=CHALLENGE_TTL_SECONDS,
    )


def verify(challenge_id: Optional[str], answer: Optional[str]) -> bool:
    """
    Whether this answer is the one the server issued, taking the challenge with it.

    Every path that gets here removes the key, so one challenge is one attempt
    whether the answer was right, wrong, or empty.
    """
    if not challenge_id or not answer:
        return False
    try:
        client = _client()
        stored = client.get(_key(challenge_id))
        client.delete(_key(challenge_id))
    except Exception as exc:
        logger.error(f"Captcha store unavailable: {exc}")
        raise CaptchaUnavailable("the challenge store could not be reached") from exc
    if stored is None:
        return False
    return hmac.compare_digest(str(stored).strip(), str(answer).strip())
