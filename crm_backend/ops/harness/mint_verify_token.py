#!/usr/bin/env python3
"""
A verification token for the harness admin, printed to stdout.

The flows check needs a token the application will accept, and minting it with
the application's own code is the only honest way to get one: a token built here
by hand would test this script instead of the route.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import sqlalchemy as sa  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.models.auth import User  # noqa: E402
from app.services import email_verification  # noqa: E402


def main() -> int:
    email = sys.argv[1] if len(sys.argv) > 1 else "admin@example.com"
    engine = sa.create_engine(os.environ["DATABASE_URL"])
    session = sessionmaker(bind=engine)()
    user = session.query(User).filter(User.email == email).first()
    if user is None:
        print(f"no user {email}", file=sys.stderr)
        return 1
    # A verified address cannot be verified again, and the flows check is about
    # whether the route can see the row at all.
    user.email_verified_at = None
    session.commit()
    print(email_verification.mint(user))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
