# app/services/mailbox_provider.py
"""
Module: Mailbox Provider
Context: The mail provider behind one interface, so the sign-in can be tested
without a Microsoft account.

Reading a mailbox is four calls: build the URL a person signs in at, exchange the
code they come back with, refresh an access token, and read messages. Three of
those are logic - the state, the storage, the refresh rotation, the mapping - and
only the fourth is an HTTP call to somebody else's server. So the interface has
two implementations: the real one that talks to Microsoft Graph, and a fake that
answers from a fixture. Everything worth testing is then testable, and the one
line left unproven is the request itself.

Microsoft Graph rather than Google, and not because it is easier: reading a Gmail
inbox needs a restricted scope, which means Google review plus a yearly
accredited-lab assessment that somebody has to decide to pay for. Mail.Read
delegated on Graph needs no assessment and no fee.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Protocol
from urllib.parse import urlencode

import requests

from app.core.config import settings


class MailboxRefused(Exception):
    """
    The provider refused: the code was wrong, the grant was revoked, the token
    is no longer good.

    Its own type because the caller's answer is not a 500. A refusal is a fact
    about the connection, and the connection says so on the screen.
    """


@dataclass(frozen=True)
class TokenSet:
    """What a provider hands back when a code is exchanged or a token refreshed."""

    access_token: str
    refresh_token: Optional[str]
    scopes: Optional[str]
    expires_at: Optional[datetime]
    # The mailbox the tokens belong to. Graph tells us with /me; the fake says it.
    address: Optional[str] = None


@dataclass(frozen=True)
class InboundMessage:
    """One message as the provider gives it, before it becomes anything of ours."""

    provider_id: str
    thread_id: str
    subject: str
    from_address: str
    to_addresses: List[str]
    sent_at: datetime
    body_text: str


class MailboxProvider(Protocol):
    """The four things a provider has to do, and nothing else."""

    name: str

    def authorize_url(self, state: str) -> str:
        """Where to send the person to sign in, carrying the state that ties it here."""

    def exchange_code(self, code: str) -> TokenSet:
        """Turn the code from the callback into tokens, or raise MailboxRefused."""

    def refresh(self, refresh_token: str) -> TokenSet:
        """Get a fresh access token, or raise MailboxRefused if the grant is gone."""

    def fetch_messages(self, access_token: str, since: Optional[datetime]) -> List[InboundMessage]:
        """The messages in the mailbox, newest first, or raise MailboxRefused."""


def _expires_at(payload: Dict) -> Optional[datetime]:
    """Graph answers with a number of seconds, not a timestamp."""
    seconds = payload.get("expires_in")
    if not seconds:
        return None
    return datetime.now(timezone.utc) + timedelta(seconds=int(seconds))


class GraphProvider:
    """
    Microsoft Graph, delegated Mail.Read.

    A work tenant may need one admin to consent before this returns tokens; a
    personal Outlook account needs nothing.
    """

    name = "outlook"
    scope = "offline_access Mail.Read"

    def __init__(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        redirect_uri: Optional[str] = None,
        tenant: Optional[str] = None,
        authority: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 20,
    ) -> None:
        self.client_id = client_id or settings.MS_GRAPH_CLIENT_ID
        self.client_secret = client_secret or settings.MS_GRAPH_CLIENT_SECRET
        self.redirect_uri = redirect_uri or settings.MS_GRAPH_REDIRECT_URI
        self.tenant = tenant or settings.MS_GRAPH_TENANT
        self.authority = (authority or settings.MS_GRAPH_AUTHORITY).rstrip("/")
        self.base_url = (base_url or settings.MS_GRAPH_BASE_URL).rstrip("/")
        self.timeout = timeout

    def authorize_url(self, state: str) -> str:
        """The Microsoft sign-in page, carrying the state that ties the callback here."""
        query = urlencode(
            {
                "client_id": self.client_id,
                "response_type": "code",
                "redirect_uri": self.redirect_uri,
                "response_mode": "query",
                "scope": self.scope,
                "state": state,
            }
        )
        return f"{self.authority}/{self.tenant}/oauth2/v2.0/authorize?{query}"

    def _token(self, form: Dict[str, str]) -> TokenSet:
        response = requests.post(
            f"{self.authority}/{self.tenant}/oauth2/v2.0/token",
            data={
                **form,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": self.redirect_uri,
            },
            timeout=self.timeout,
        )
        if response.status_code >= 400:
            raise MailboxRefused(_graph_error(response))
        payload = response.json()
        return TokenSet(
            access_token=payload["access_token"],
            refresh_token=payload.get("refresh_token"),
            scopes=payload.get("scope"),
            expires_at=_expires_at(payload),
            address=self._address(payload["access_token"]),
        )

    def _address(self, access_token: str) -> Optional[str]:
        response = requests.get(
            f"{self.base_url}/me",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=self.timeout,
        )
        if response.status_code >= 400:
            return None
        payload = response.json()
        return payload.get("mail") or payload.get("userPrincipalName")

    def exchange_code(self, code: str) -> TokenSet:
        """Trade the callback's code for tokens, or raise MailboxRefused with Microsoft's words."""
        return self._token({"grant_type": "authorization_code", "code": code})

    def refresh(self, refresh_token: str) -> TokenSet:
        """Get a new access token; a revoked grant raises MailboxRefused rather than returning one."""
        if not refresh_token:
            raise MailboxRefused("There is no refresh token to use.")
        return self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def fetch_messages(self, access_token: str, since: Optional[datetime]) -> List[InboundMessage]:
        """The inbox, newest first, as provider messages: ours to map, not to interpret here."""
        params = {"$top": "50", "$select": "id,conversationId,subject,from,toRecipients,receivedDateTime,bodyPreview"}
        if since is not None:
            params["$filter"] = f"receivedDateTime ge {since.astimezone(timezone.utc).isoformat()}"
        response = requests.get(
            f"{self.base_url}/me/mailFolders/inbox/messages",
            headers={"Authorization": f"Bearer {access_token}"},
            params=params,
            timeout=self.timeout,
        )
        if response.status_code >= 400:
            raise MailboxRefused(_graph_error(response))
        messages = []
        for row in response.json().get("value", []):
            sender = (row.get("from") or {}).get("emailAddress") or {}
            messages.append(
                InboundMessage(
                    provider_id=row["id"],
                    thread_id=row.get("conversationId") or row["id"],
                    subject=row.get("subject") or "",
                    from_address=(sender.get("address") or "").lower(),
                    to_addresses=[
                        (r.get("emailAddress") or {}).get("address", "").lower()
                        for r in row.get("toRecipients", [])
                    ],
                    sent_at=datetime.fromisoformat(
                        row["receivedDateTime"].replace("Z", "+00:00")
                    ),
                    body_text=row.get("bodyPreview") or "",
                )
            )
        return messages


def _graph_error(response) -> str:
    """Graph's own words when it has any, so the screen can say what happened."""
    try:
        payload = response.json()
    except ValueError:
        return f"Microsoft answered {response.status_code}."
    error = payload.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("code") or "Microsoft refused the request.")[:200]
    return str(payload.get("error_description") or error or "Microsoft refused the request.")[:200]


class FakeProvider:
    """
    A provider that answers from a fixture.

    Every test that is not about the HTTP call itself uses this one, which is why
    the state, the storage, the refresh rotation and the refusal path are all
    tested while the request to Microsoft is not.
    """

    name = "outlook"

    def __init__(
        self,
        address: str = "owner@example.com",
        refresh_token: Optional[str] = "refresh-1",
        expires_in: int = 3600,
        messages: Optional[List[InboundMessage]] = None,
        refuse: bool = False,
    ) -> None:
        self.address = address
        self.refresh_token = refresh_token
        self.expires_in = expires_in
        self.messages = messages or []
        self.refuse = refuse
        self.codes: List[str] = []
        self.refreshes: List[str] = []

    def authorize_url(self, state: str) -> str:
        """A URL that carries the state, so a test can read it back like a browser would."""
        return f"https://fake.example/authorize?state={state}"

    def _tokens(self, refresh_token: Optional[str]) -> TokenSet:
        return TokenSet(
            access_token="access-token",
            refresh_token=refresh_token,
            scopes="Mail.Read",
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=self.expires_in),
            address=self.address,
        )

    def exchange_code(self, code: str) -> TokenSet:
        """Tokens from the fixture, and the code is recorded so a test can count exchanges."""
        if self.refuse:
            raise MailboxRefused("The code was already used.")
        self.codes.append(code)
        return self._tokens(self.refresh_token)

    def refresh(self, refresh_token: str) -> TokenSet:
        """A rotated token from the fixture, or a refusal when the test has set one."""
        if self.refuse or not refresh_token:
            raise MailboxRefused("The grant was revoked.")
        self.refreshes.append(refresh_token)
        # A provider that rotates: the new refresh token replaces the old one.
        return self._tokens(f"{refresh_token}+1")

    def fetch_messages(self, access_token: str, since: Optional[datetime]) -> List[InboundMessage]:
        """The fixture's messages, or a refusal when the test has set one."""
        if self.refuse:
            raise MailboxRefused("The access token is no longer good.")
        return list(self.messages)


def provider_for(name: str) -> MailboxProvider:
    """
    The provider for a name.

    Only Graph is real. Gmail is deliberately absent: its OAuth needs a
    restricted scope, which needs Google review and a yearly lab assessment that
    somebody has to decide to pay for, so the provider that ships is the one that
    costs nothing to ship.
    """
    if name == GraphProvider.name:
        return GraphProvider()
    raise KeyError(name)
