# app/api/unsubscribe.py
"""
Module: Unsubscribe API
Context: Campaigns and consent

The public half of the unsubscribe link. No token, no session: the person
clicking it is a customer, not a user of this product, and asking them to sign
in before they can say "stop" is how a link gets marked as spam instead.

What protects it is the signed token (app/services/unsubscribe.py): it names one
workspace and one contact, and it cannot be edited to name another. The GET is
idempotent and so is the POST, so a mail client that prefetches the link and a
provider that posts it do not fight each other.
"""

import html
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from app.database import get_identity_db
from app.services.unsubscribe import UnsubscribeError, describe, unsubscribe

logger = logging.getLogger(__name__)

router = APIRouter()


PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{title}</title>
    <style>
      body {{ margin: 0; background: #F7F7F7; font: 15px/1.5 -apple-system, "Segoe UI", Inter, sans-serif; color: #191A1C; }}
      main {{ max-width: 460px; margin: 12vh auto; background: #fff; border: 1px solid #E4E4E4; border-radius: 10px; padding: 28px 28px 24px; }}
      h1 {{ font-size: 18px; margin: 0 0 8px; }}
      p {{ margin: 0 0 10px; color: #4A4E55; }}
      .note {{ color: #686C73; font-size: 13px; }}
    </style>
  </head>
  <body>
    <main>
      <h1>{heading}</h1>
      <p>{body}</p>
      <p class="note">{note}</p>
    </main>
  </body>
</html>
"""


def _page(heading: str, body: str, note: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        PAGE.format(
            title=html.escape(heading),
            heading=html.escape(heading),
            body=html.escape(body),
            note=html.escape(note),
        ),
        status_code=status_code,
    )


@router.get("/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe_page(token: str, db: Session = Depends(get_identity_db)):
    """
    The link in the email. Shows a button and changes nothing.

    Revoking on GET would let a mail scanner that prefetches every link
    unsubscribe a person who never clicked, so the click that counts is the one
    on the button, which posts to the route below.
    """
    try:
        contact, channel = describe(db, token)
    except UnsubscribeError:
        return _page(
            "This link is not valid",
            "We could not read this unsubscribe link. It may have been shortened or edited by your mail client.",
            "Reply to the message you received and ask them to stop sending, or contact the business directly.",
            status_code=404,
        )

    page = PAGE.format(
        title=html.escape("Stop these messages"),
        heading=html.escape("Stop these messages?"),
        body=html.escape(
            f"One click records that you no longer want marketing {channel} from this business. "
            "Nothing changes until you press the button."
        ),
        note=html.escape("This link is yours; it does not need a password."),
    )
    return HTMLResponse(
        page.replace(
            "</main>",
            '<form method="post" action="">'
            '<button type="submit" style="margin-top:6px;padding:10px 16px;border:0;border-radius:8px;'
            'background:#191A1C;color:#fff;font:inherit;cursor:pointer">Stop sending me messages</button>'
            "</form></main>",
        )
    )


@router.post("/unsubscribe/{token}")
def unsubscribe_one_click(token: str, request: Request, db: Session = Depends(get_identity_db)):
    """
    The one-click target a mailbox provider posts to (RFC 8058).

    A provider is not a browser, so this answers JSON and never a page.
    """
    try:
        result = unsubscribe(db, token, source="one-click")
    except UnsubscribeError:
        raise HTTPException(status_code=404, detail="This unsubscribe link is not valid.")

    if request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
        # The button on the page above posts as a form, so it gets the page back.
        return _page(
            "You are unsubscribed",
            result["message"],
            "You will not receive marketing messages from this business again.",
        )

    return JSONResponse({"status": "unsubscribed", "already": result["already"]})
