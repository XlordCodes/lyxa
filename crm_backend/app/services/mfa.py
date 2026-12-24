# app/services/mfa.py
"""
A second factor: TOTP, and the recovery codes for when the phone is gone.

The TOTP here is implemented against the standard rather than pulled in: it is
thirty lines of HMAC, the RFC is unambiguous, and a dependency that computes the
same numbers would add a supply chain for no arithmetic this code does not do.
It is checked against the RFC's own published test vectors in the unit tests.

Rules this holds to:

- The secret is encrypted at rest with the same Fernet key as the other secrets
  in this product. A dump of the users table must not be every account's second
  factor.
- A code is accepted once. The step it belonged to is recorded, so the same code
  presented twice inside its thirty seconds is refused the second time.
- Recovery codes are stored as hashes, one row each, and marked used rather than
  deleted, so the list can say a code was spent.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.security import decrypt_value, encrypt_value

#: RFC 6238 defaults, which is what every authenticator app assumes.
DIGITS = 6
PERIOD = 30
#: One step either side: a phone whose clock is half a minute out still works.
WINDOW = 1
ALGORITHM = "sha1"

#: How many wrong codes an account may try, and for how long it is refused
#: after that.
#:
#: A six-digit code is a million possibilities, which sounds like enough until
#: the red team sent 120 wrong ones and got 120 ordinary refusals with the right
#: code still waiting to be tried. Nothing bounded the guessing, so the number
#: of digits was the only thing between an attacker with the password and the
#: account. Five in fifteen minutes is a bounded, and useless, rate.
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 15 * 60
#: Counters live in process memory, so they are bounded: an attacker cannot grow
#: the map by presenting challenges for accounts that do not exist.
MAX_TRACKED_ACCOUNTS = 10_000

_mfa_failures: "OrderedDict[int, list[float]]" = OrderedDict()


def _recent_failures(user_id: int, now: Optional[float] = None) -> list[float]:
    moment = now if now is not None else time.time()
    stamps = [ts for ts in _mfa_failures.get(user_id, ()) if moment - ts < FAILURE_WINDOW_SECONDS]
    if stamps:
        _mfa_failures[user_id] = stamps
        _mfa_failures.move_to_end(user_id)
    else:
        _mfa_failures.pop(user_id, None)
    return stamps


def record_failure(user_id: int, now: Optional[float] = None) -> None:
    """One wrong code for this account."""
    moment = now if now is not None else time.time()
    _recent_failures(user_id, moment)
    _mfa_failures.setdefault(user_id, []).append(moment)
    _mfa_failures.move_to_end(user_id)
    while len(_mfa_failures) > MAX_TRACKED_ACCOUNTS:
        _mfa_failures.popitem(last=False)


def clear_failures(user_id: int) -> None:
    """A right code, or a spent recovery code, answers the question."""
    _mfa_failures.pop(user_id, None)


def locked_for(user_id: int, now: Optional[float] = None) -> int:
    """
    Seconds this account is refused for, or 0 when it may try.

    Refused means the code is not checked at all: an attempt that is still
    compared with the real code is still a guess, and a lockout that keeps
    guessing is a lockout in name.
    """
    moment = now if now is not None else time.time()
    stamps = _recent_failures(user_id, moment)
    if len(stamps) < MAX_FAILURES:
        return 0
    oldest = stamps[-MAX_FAILURES]
    return max(1, int(FAILURE_WINDOW_SECONDS - (moment - oldest)) + 1)


#: How many recovery codes a person gets, and how long each one is.
RECOVERY_COUNT = 10
RECOVERY_GROUPS = 2
RECOVERY_GROUP_LEN = 5


def generate_secret() -> str:
    """A base32 secret, the shape authenticator apps expect."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _normalise_secret(secret: str) -> bytes:
    padded = secret.strip().upper()
    padded += "=" * (-len(padded) % 8)
    return base64.b32decode(padded)


def code_at(secret: str, counter: int) -> str:
    """The six digits for one counter value."""
    digest = hmac.new(_normalise_secret(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    truncated = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(truncated % (10 ** DIGITS)).zfill(DIGITS)


def current_counter(moment: Optional[datetime] = None) -> int:
    """The time step a code is checked against now: the clock divided by the period."""
    moment = moment or datetime.now(timezone.utc)
    return int(moment.timestamp()) // PERIOD


def matching_step(secret: str, code: str, moment: Optional[datetime] = None) -> Optional[int]:
    """
    The counter step this code belongs to, or None.

    Compared with hmac.compare_digest so the comparison does not leak how much
    of the code was right through timing.
    """
    candidate = (code or "").strip().replace(" ", "")
    if not candidate.isdigit() or len(candidate) != DIGITS:
        return None
    centre = current_counter(moment)
    for offset in range(-WINDOW, WINDOW + 1):
        step = centre + offset
        if hmac.compare_digest(code_at(secret, step), candidate):
            return step
    return None


def provisioning_uri(secret: str, email: str, issuer: str = "Lyxa CRM") -> str:
    """What the QR code encodes. Every authenticator app reads this shape."""
    from urllib.parse import quote

    label = quote(f"{issuer}:{email}", safe="")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer, safe='')}"
        f"&algorithm=SHA1&digits={DIGITS}&period={PERIOD}"
    )


# ---------------------------------------------------------------------------
# Storing the secret and the codes
# ---------------------------------------------------------------------------


def store_secret(user, secret: str) -> None:
    """Encrypt before it touches the row."""
    user.mfa_secret_encrypted = encrypt_value(secret)


def secret_for(user) -> Optional[str]:
    """The user's TOTP secret in the clear, or None before they have set one up."""
    if not user.mfa_secret_encrypted:
        return None
    return decrypt_value(user.mfa_secret_encrypted)


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().lower().encode("utf-8")).hexdigest()


def _format_code(raw: str) -> str:
    groups = [raw[i : i + RECOVERY_GROUP_LEN] for i in range(0, len(raw), RECOVERY_GROUP_LEN)]
    return "-".join(groups)


def issue_recovery_codes(db: Session, user) -> List[str]:
    """
    Replace this account's codes with a fresh set, and return them once.

    Returned in clear exactly here, because this is the only moment they exist
    in clear: what is stored is the hash.
    """
    from app.models.mfa import MfaRecoveryCode

    db.query(MfaRecoveryCode).filter(
        MfaRecoveryCode.tenant_id == user.tenant_id, MfaRecoveryCode.user_id == user.id
    ).delete(synchronize_session=False)

    codes: List[str] = []
    for _ in range(RECOVERY_COUNT):
        raw = secrets.token_hex(RECOVERY_GROUPS * RECOVERY_GROUP_LEN // 2)[: RECOVERY_GROUPS * RECOVERY_GROUP_LEN]
        code = _format_code(raw)
        codes.append(code)
        db.add(
            MfaRecoveryCode(
                tenant_id=user.tenant_id,
                user_id=user.id,
                code_hash=_hash_code(code),
            )
        )
    db.commit()
    return codes


def use_recovery_code(db: Session, user, code: str) -> bool:
    """
    Spend one recovery code. A code that was already spent is not spent again.
    """
    from app.models.mfa import MfaRecoveryCode

    digest = _hash_code(code)
    row = (
        db.query(MfaRecoveryCode)
        .filter(
            MfaRecoveryCode.tenant_id == user.tenant_id,
            MfaRecoveryCode.user_id == user.id,
            MfaRecoveryCode.code_hash == digest,
            MfaRecoveryCode.used_at.is_(None),
        )
        .first()
    )
    if row is None:
        return False
    row.used_at = datetime.now(timezone.utc)
    db.commit()
    return True


def unused_recovery_code_count(db: Session, user) -> int:
    """How many recovery codes this user has left; used ones are kept as a record."""
    from app.models.mfa import MfaRecoveryCode

    return (
        db.query(MfaRecoveryCode)
        .filter(
            MfaRecoveryCode.tenant_id == user.tenant_id,
            MfaRecoveryCode.user_id == user.id,
            MfaRecoveryCode.used_at.is_(None),
        )
        .count()
    )


def enabled(user) -> bool:
    """Whether this user has finished setting MFA up, which takes both the date and the secret."""
    return bool(user.mfa_enabled_at and user.mfa_secret_encrypted)


def verify_code(user, code: str) -> Tuple[bool, Optional[int]]:
    """
    (accepted, step). The step is what the caller records to refuse a replay.
    """
    secret = secret_for(user)
    if secret is None:
        return False, None
    step = matching_step(secret, code)
    return step is not None, step
