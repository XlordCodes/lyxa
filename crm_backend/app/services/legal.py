# app/services/legal.py
"""
Which documents this deployment publishes, and what a person accepted.

The text of the terms and the privacy notice is not in this repository: it is
the operator's legal pack, dropped into the frontend and given a version. This
module owns the two things that must not be guessed - the current version
identifiers and the record of who accepted what.
"""

import logging
from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.legal import LegalAcceptance

logger = logging.getLogger(__name__)

#: The documents a signup has to accept. Two, and both are required.
DOCUMENTS = ("terms", "privacy")


def current_versions() -> Dict[str, str]:
    """The version this deployment publishes for each document."""
    return {
        "terms": settings.LEGAL_TERMS_VERSION,
        "privacy": settings.LEGAL_PRIVACY_VERSION,
    }


def is_published() -> bool:
    """
    Whether real documents have been dropped in.

    The default version string is 'unpublished', which is what a fresh
    deployment has. It is reported rather than hidden: a signup that records
    'unpublished' is telling the truth about a deployment that has not published
    its terms yet, and the page says so.
    """
    return all(version != "unpublished" for version in current_versions().values())


def required_documents() -> List[str]:
    """
    The documents a signup has to accept right now.

    A deployment that has not published a document cannot ask anyone to accept
    it: there is no text behind the tick. The requirement switches itself on
    when the operator sets a real version, which is the launch step, and off
    again if a version is withdrawn.
    """
    current = current_versions()
    return [document for document in DOCUMENTS if current[document] != "unpublished"]


def describe() -> List[dict]:
    """What the signup screen needs: each document, its version, whether it is real."""
    published = is_published()
    return [
        {"document": document, "version": current_versions()[document], "published": published}
        for document in DOCUMENTS
    ]


class AcceptanceRefused(Exception):
    """The versions offered are not the versions this deployment publishes."""


def check_versions(accepted: Dict[str, str]) -> None:
    """
    Refuse unless both documents are accepted at the version this deployment
    publishes. Separated from record() so the caller can refuse before it
    creates an account.
    """
    current = current_versions()
    required = required_documents()
    missing = [document for document in required if not (accepted.get(document) or "").strip()]
    if missing:
        raise AcceptanceRefused(
            "These documents have to be accepted: " + ", ".join(missing)
        )
    wrong = [document for document in required if accepted[document] != current[document]]
    if wrong:
        raise AcceptanceRefused(
            "The accepted version is not the version this deployment publishes: "
            + ", ".join(wrong)
        )


def record(
    db: Session,
    *,
    tenant_id: int,
    user_id: int,
    accepted: Dict[str, str],
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> List[LegalAcceptance]:
    """
    Write one row per document that was accepted. Refuses a version this
    deployment does not publish.

    Accepting an older version is not consent to the current one, so a mismatch
    is a refusal rather than a warning: the person is shown the current text and
    accepts it, or they do not sign up. A document this deployment has not
    published is not required, and a tick against it is still recorded: a later
    audit can then say what state the terms were in on the day, which is the
    question a receipt exists to answer.
    """
    current = current_versions()
    required = required_documents()
    missing = [document for document in required if not (accepted.get(document) or "").strip()]
    if missing:
        raise AcceptanceRefused(
            "These documents have to be accepted: " + ", ".join(missing)
        )
    wrong = [
        document
        for document in required
        if accepted[document] != current[document]
    ]
    if wrong:
        raise AcceptanceRefused(
            "The accepted version is not the version this deployment publishes: "
            + ", ".join(wrong)
        )

    published = is_published()
    rows = [
        LegalAcceptance(
            tenant_id=tenant_id,
            user_id=user_id,
            document=document,
            version=current[document],
            published=published,
            ip_address=ip_address,
            user_agent=(user_agent or "")[:255] or None,
        )
        for document in DOCUMENTS
        if (accepted.get(document) or "").strip()
    ]
    for row in rows:
        db.add(row)
    db.flush()
    return rows


def for_user(db: Session, *, tenant_id: int, user_id: int) -> List[LegalAcceptance]:
    """What this person has accepted, newest first."""
    return (
        db.query(LegalAcceptance)
        .filter(LegalAcceptance.tenant_id == tenant_id, LegalAcceptance.user_id == user_id)
        .order_by(LegalAcceptance.accepted_at.desc(), LegalAcceptance.id.desc())
        .all()
    )
