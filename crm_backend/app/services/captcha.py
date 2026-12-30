# app/services/captcha.py
"""
The question a person answers before a workspace is created.

Signup is the only route that makes a workspace from nothing and needs no session
to reach it, so it is the one route a script can call without limit. There was
nothing in front of it at all. This is the something: the server issues a small
sum, keeps the answer for five minutes, and a signup that does not carry that
answer is refused before a single row is written.

Three deliberate choices:

- **The answer is never in the token.** The challenge is a row the server looks
  up, not a signed blob carrying its own answer, so a caller cannot decode
  anything. The id is random, and only a hash of the answer is stored.
- **Single use, even when wrong.** The row is marked used by the same UPDATE that
  reads the answer back, so a wrong guess burns the challenge and two requests
  carrying one challenge cannot both find it unused.
- **The database, not the cache.** Signup has to work whenever the database does.
  A cache-backed challenge answered 503 wherever the cache was missing - the
  hosted harness is one such place - which is a worse failure than the abuse it
  guards against. (The AI quota limiter chooses the other way for the same
  reason: a cache blip should not take the assistant offline.)
"""

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models.auth import SignupChallenge

logger = logging.getLogger(__name__)

#: How long a challenge stays answerable. Long enough to type a password, short
#: enough that a harvested challenge is worth nothing later.
CHALLENGE_TTL_SECONDS = 300


@dataclass(frozen=True)
class Challenge:
    id: str
    question: str
    expires_in: int


def _digest(challenge_id: str, answer: str) -> str:
    """The answer as stored: a hash of the id and the answer, so the row gives nothing away."""
    return hashlib.sha256(f"{challenge_id}:{str(answer).strip()}".encode()).hexdigest()


def issue(db: Session) -> Challenge:
    """A new challenge, stored with the hash of its answer."""
    left = secrets.randbelow(8) + 2
    right = secrets.randbelow(8) + 2
    challenge_id = secrets.token_urlsafe(18)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=CHALLENGE_TTL_SECONDS)

    db.add(
        SignupChallenge(
            id=challenge_id,
            answer_hash=_digest(challenge_id, str(left + right)),
            expires_at=expires_at,
        )
    )
    db.commit()

    return Challenge(
        id=challenge_id,
        question=f"What is {left} + {right}?",
        expires_in=CHALLENGE_TTL_SECONDS,
    )


def verify(db: Session, challenge_id: Optional[str], answer: Optional[str]) -> bool:
    """
    Whether this answer is the one the server issued, taking the challenge with it.

    One UPDATE does both jobs: it marks the row used and hands back the stored
    hash, but only for a row that is unused and still in date. A wrong answer, an
    expired one and a second try with the same id all leave the row spent.
    """
    if not challenge_id or not answer:
        return False

    now = datetime.now(timezone.utc)
    claimed = db.execute(
        update(SignupChallenge)
        .where(
            SignupChallenge.id == challenge_id,
            SignupChallenge.used_at.is_(None),
            SignupChallenge.expires_at > now,
        )
        .values(used_at=now)
        .returning(SignupChallenge.answer_hash)
    ).first()
    db.commit()

    if claimed is None:
        return False
    return hmac.compare_digest(claimed[0], _digest(challenge_id, answer))
