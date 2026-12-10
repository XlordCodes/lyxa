#!/usr/bin/env python3
"""
Merge conversation threads that are the same customer under different spellings.

Before phone normalisation landed, the webhook stored whatever WhatsApp sent and
the manual path stored whatever the user typed, so one customer could end up with
several conversations: "+91 99999 00011", "+919999900011" and "919999900011" were
three threads in the inbox.

THIS IS A DRY RUN BY DEFAULT. Without --apply it prints exactly what it would
merge and writes nothing.

    # what would it do? (writes nothing)
    DATABASE_URL=... python scripts/merge_split_conversations.py

    # one workspace only
    DATABASE_URL=... python scripts/merge_split_conversations.py --tenant 7

    # do it
    DATABASE_URL=... python scripts/merge_split_conversations.py --apply

Idempotent, the way the roles backfill is: a second run finds nothing to do,
because after a merge there is one conversation per (workspace, normalised
number) and the groups are gone. Each group is one transaction - move the
messages, delete the emptied conversation, commit - so an interrupted run leaves
that group untouched and a re-run repeats it cleanly.

It never deletes a conversation that still has messages: if a re-point did not
take, the script stops rather than dropping history.
"""

import argparse
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

# Run from anywhere: the app package is one directory up from this file.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.phones import normalise_phone
from app.database import SessionLocal
from app.models.chat import ChatMessage, Conversation


def find_groups(session, tenant_id=None):
    """Every (workspace, normalised number) that owns more than one conversation."""
    query = session.query(Conversation)
    if tenant_id is not None:
        query = query.filter(Conversation.tenant_id == tenant_id)

    grouped = defaultdict(list)
    for conversation in query.order_by(Conversation.tenant_id, Conversation.id):
        number = normalise_phone(conversation.customer_number) or conversation.customer_number
        grouped[(conversation.tenant_id, number)].append(conversation)

    return {key: convos for key, convos in grouped.items() if len(convos) > 1}


def message_count(session, conversation_id):
    return session.query(ChatMessage).filter(ChatMessage.conversation_id == conversation_id).count()


def merge_group(session, tenant_id, number, convos, apply):
    keep, duplicates = convos[0], convos[1:]

    print(f"\nworkspace {tenant_id}  {number}")
    print(f"  keep  conversation {keep.id}  ({message_count(session, keep.id)} messages, "
          f"spelling {keep.customer_number!r}, created {keep.created_at})")
    for duplicate in duplicates:
        print(f"  merge conversation {duplicate.id}  ({message_count(session, duplicate.id)} messages, "
              f"spelling {duplicate.customer_number!r}, created {duplicate.created_at})")

    if not apply:
        return

    moved = 0
    for duplicate in duplicates:
        moved += (
            session.query(ChatMessage)
            .filter(ChatMessage.conversation_id == duplicate.id)
            .update({ChatMessage.conversation_id: keep.id}, synchronize_session=False)
        )
        session.flush()

        left = message_count(session, duplicate.id)
        if left:
            session.rollback()
            sys.exit(
                f"Refusing to delete conversation {duplicate.id}: {left} messages still point at it. "
                "Nothing in this workspace was changed."
            )
        session.delete(duplicate)

    # One spelling for the thread, and the newest activity, so the inbox sorts it
    # where the customer's last message actually was.
    keep.customer_number = number
    timestamps = [t for t in (c.last_message_at for c in convos) if t is not None]
    if timestamps:
        keep.last_message_at = max(timestamps)

    session.commit()
    print(f"  merged {moved} messages into conversation {keep.id}")


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--apply", action="store_true",
                        help="write the merge (default: print and change nothing)")
    parser.add_argument("--tenant", type=int, default=None, help="only this workspace id")
    args = parser.parse_args()

    session = SessionLocal()
    try:
        groups = find_groups(session, args.tenant)
        if not groups:
            print("Nothing to merge: every workspace has one conversation per customer number.")
            return 0

        total = sum(len(convos) - 1 for convos in groups.values())
        print(f"{len(groups)} customer number(s) split across more than one conversation; "
              f"{total} conversation(s) would be merged away.")
        print(f"Started {datetime.now(timezone.utc).isoformat()}")

        for (tenant_id, number), convos in sorted(groups.items()):
            merge_group(session, tenant_id, number, convos, args.apply)

        if not args.apply:
            print("\nDry run: nothing was written. Re-run with --apply to merge.")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
