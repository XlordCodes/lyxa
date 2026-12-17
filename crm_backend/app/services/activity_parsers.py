# app/services/activity_parsers.py
"""
Module: Activity Parsers
Context: Pod C - AI Access.

Turns something a person can paste into the fields an activity row needs. No
network, no credentials, no mailbox connection: the CRM is self-hosted, so the
first ingest path is a paste box, and this is what makes it useful for a
forwarded email or a calendar export rather than only for a typed note.

Two parsers, both deliberately forgiving. A pasted email that is missing a
Date header gets the time it was pasted, because a row with a slightly wrong
date is more useful than a rejected paste. A malformed ICS line is skipped
rather than failing the whole export.
"""

from app.core.errors import Refusal
import hashlib
import re
from datetime import datetime, timezone
from email import message_from_string
from email.utils import parseaddr, parsedate_to_datetime
from typing import Dict, List, Optional

# Calendar exports wrap long lines; unfold them before parsing.
_UNFOLD = re.compile(r"\r?\n[ \t]")


def _clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _bare_address(value: Optional[str]) -> Optional[str]:
    """``Ravi Kumar <ravi@acme.example>`` and ``mailto:ravi@acme.example`` both
    reduce to the address itself, which is what a contact row stores."""
    if not value:
        return None
    cleaned = value.strip()
    if cleaned.lower().startswith("mailto:"):
        cleaned = cleaned[7:]
    name, address = parseaddr(cleaned)
    address = (address or "").strip()
    if address:
        return address.lower()
    return cleaned.lower() or None


def _when(value: Optional[str], fallback: datetime, tzid: Optional[str] = None) -> datetime:
    if not value:
        return fallback
    raw = value.strip()
    # ICS basic format: 20261211T093000Z
    for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%dT%H%M%S", "%Y%m%d"):
        try:
            parsed = datetime.strptime(raw, fmt)
            if raw.endswith("Z"):
                return parsed.replace(tzinfo=timezone.utc)
            # A local time in an export is in the event's own zone, when the
            # export says which one. Dropping the zone would move the event.
            if tzid:
                try:
                    from zoneinfo import ZoneInfo

                    return parsed.replace(tzinfo=ZoneInfo(tzid))
                except Exception:
                    pass
            return parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        parsed = parsedate_to_datetime(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except (TypeError, ValueError):
        return fallback


def parse_email(raw: str, now: Optional[datetime] = None) -> Dict:
    """A pasted RFC 822 message into capture fields."""
    now = now or datetime.now(timezone.utc)
    if not raw or not raw.strip():
        raise Refusal("Nothing to read.")
    message = message_from_string(raw)
    subject = _clean(message.get("Subject"))
    sender = _clean(message.get("From"))
    to = _clean(message.get("To"))
    cc = _clean(message.get("Cc"))
    message_id = _clean(message.get("Message-ID"))
    occurred = _when(message.get("Date"), now)

    # The body: prefer text/plain, fall back to whatever the paste carries.
    body = ""
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True) or b""
                body = payload.decode(part.get_content_charset() or "utf-8", "replace")
                break
        if not body:
            for part in message.walk():
                if part.get_content_type() == "text/html":
                    payload = part.get_payload(decode=True) or b""
                    body = payload.decode(part.get_content_charset() or "utf-8", "replace")
                    break
    else:
        payload = message.get_payload(decode=True)
        body = (payload or b"").decode(message.get_content_charset() or "utf-8", "replace") if payload else message.get_payload()

    body = (body or "").strip()
    if not body:
        # A forwarded mail with only headers still says something: the subject.
        body = subject or "(no body)"

    participants: List[Dict[str, str]] = []
    sender_address = _bare_address(sender)
    if sender_address:
        participants.append({"address": sender_address, "role": "from"})
    for field, role in ((to, "to"), (cc, "cc")):
        if not field:
            continue
        for address in re.split(r"[;,]", field):
            bare = _bare_address(address)
            if bare:
                participants.append({"address": bare, "role": role})

    return {
        "channel": "email",
        "direction": "inbound",
        "occurred_at": occurred,
        "subject": subject,
        "body": body,
        "participants": participants or None,
        "thread_key": subject if not message_id else message_id,
        "external_id": message_id,
    }


def _ics_field(block: str, name: str) -> Optional[str]:
    """The value of one ICS field, with any parameters stripped."""
    return _ics_parts(block, name)[0]


def _ics_parts(block: str, name: str) -> tuple:
    """(value, params) for one ICS field. ``DTSTART;TZID=X:20260101T090000``
    carries the zone in the parameter, and dropping it would move the event."""
    match = re.search(rf"^{name}((?:;[^:\n]*)?):(.*)$", block, re.MULTILINE)
    if not match:
        return None, {}
    params = {}
    for chunk in (match.group(1) or "").split(";"):
        if "=" in chunk:
            key, _, value = chunk.partition("=")
            params[key.strip().upper()] = value.strip()
    return match.group(2).strip(), params


def parse_ics(raw: str, now: Optional[datetime] = None) -> List[Dict]:
    """A pasted calendar export into one capture per event."""
    now = now or datetime.now(timezone.utc)
    if not raw or "BEGIN:VCALENDAR" not in raw.upper() and "BEGIN:VEVENT" not in raw.upper():
        raise Refusal("That does not look like a calendar export.")
    text = _UNFOLD.sub("", raw.replace("\r\n", "\n"))
    events = re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.DOTALL)
    out: List[Dict] = []
    for block in events:
        summary = _clean(_ics_field(block, "SUMMARY"))
        description = _clean(_ics_field(block, "DESCRIPTION"))
        location = _clean(_ics_field(block, "LOCATION"))
        organiser = _clean(_ics_field(block, "ORGANIZER"))
        uid = _clean(_ics_field(block, "UID"))
        start, start_params = _ics_parts(block, "DTSTART")
        body_bits = [b for b in (description, f"Location: {location}" if location else None) if b]
        body = "\n\n".join(body_bits) or (summary or "(no description)")
        organiser_address = _bare_address(organiser)
        participants = [{"address": organiser_address, "role": "organizer"}] if organiser_address else None
        out.append(
            {
                "channel": "calendar",
                "direction": "internal",
                "occurred_at": _when(start, now, start_params.get("TZID")),
                "subject": summary,
                "body": body,
                "participants": participants,
                "thread_key": uid,
                "external_id": uid or f"ics-{hashlib.sha1(block.encode()).hexdigest()[:24]}",
            }
        )
    if not out:
        raise Refusal("That calendar export has no events in it.")
    return out
