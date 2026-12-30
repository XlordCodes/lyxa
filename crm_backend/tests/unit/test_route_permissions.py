# tests/unit/test_route_permissions.py
"""
Module: Route Permission Gate
Context: Pod B - Module 4 (RBAC & Security)

Every authenticated route has to declare a role. This test walks the app's own
route table and fails the build when one does not.

It exists because the alternative is noticing: before it, four routes checked a
role and fifty did not, and nothing in the suite could tell you that. The public
routes are listed here by hand, so adding a public route is a deliberate edit
rather than something that slips in.
"""

import pytest
from fastapi.routing import APIRoute

from tests.route_table import app_routes

# Routes that are public on purpose. (method, path) exactly as FastAPI records
# them. Adding one should be a decision someone makes in a review.
PUBLIC_ROUTES = {
    ("GET", "/"),
    ("GET", "/metrics"),
    ("GET", "/ops/health"),
    ("GET", "/ops/ready"),
    ("GET", "/ops/limits"),
    ("POST", "/v1/api/auth/register"),
    # The challenge that signup answers. It is public for the same reason
    # register is: the person has no session yet. It hands out a question and
    # keeps the answer, so it reveals nothing and grants nothing.
    ("GET", "/v1/api/auth/captcha"),
    # The signup screen has to show which version of the terms it is asking
    # someone to accept before that person has an account, so this one is
    # public by design. It returns two version strings and nothing else.
    ("GET", "/v1/api/legal/documents"),
    ("POST", "/v1/api/auth/token"),
    # A person who cannot sign in cannot present a token. Both routes are rate
    # limited per network and per account, and the reset one answers the same
    # thing whether or not the address exists.
    ("POST", "/v1/api/auth/password-reset/request"),
    ("POST", "/v1/api/auth/password-reset/confirm"),
    # Accepting an invitation: the person has no session yet, and the token in
    # the body is the only thing that authorises it. Single use, expiring.
    ("POST", "/v1/api/auth/invite/accept"),
    # Confirming an email address: the link is clicked from a mail client, often
    # signed out. The signed token in the body is the whole authorisation, it
    # names the address it was minted for, and it expires in two days.
    ("POST", "/v1/api/auth/email/verify"),
    # The second half of signing in: the caller has a password and no session
    # yet, which is the point. What authorises it is the signed challenge token
    # in the body (five minutes, purpose-bound, refused as an access token) plus
    # a code from the person's own authenticator app.
    ("POST", "/v1/api/auth/mfa/verify"),
    # A pay link: the person opening it is a customer with an invoice, not a
    # user of this product. What authorises it is the signed token in the path,
    # which names one invoice in one workspace and cannot be edited to name
    # another (tests/integration/test_pay_link.py proves that).
    # The form a shop puts on its own website. The person filling it in is a
    # stranger with no account, and the token in the path is the only thing that
    # names a workspace. It is off until the workspace turns it on, it is capped
    # per form and per network, and every outcome answers the same thing in the
    # same time (tests/integration/test_the_form_on_a_shops_website.py).
    ("POST", "/v1/api/capture/{token}"),
    # The same form's second door: a shop that posts JSON instead of a form.
    # Same token, same ceilings, same single answer (tests/integration/
    # test_intake_doors.py).
    ("POST", "/v1/api/capture/hook/{token}"),
    # The page-view beacon the same snippet posts to. The visitor reading a
    # page has no account, and the token in the path is what names a workspace.
    # It answers every outcome the same way and is capped per form and per
    # network (tests/integration/test_evidence_of_interest.py).
    ("POST", "/v1/api/capture/view/{token}"),
    ("GET", "/v1/api/pay/{token}"),
    # The customer's own page: public by design, because the person opening it
    # is the customer and the signed token in the path is the credential. It
    # shows only their own invoices and nothing about them.
    ("GET", "/v1/api/portal/{token}"),
    # The two halves of paying: starting an order and receiving the provider's
    # signed webhook. The customer has no session (they are the customer), the
    # token in the path authorises the start, and the webhook is authorised by
    # the HMAC over the raw body with the workspace's own webhook secret.
    ("POST", "/v1/api/pay/{token}/start"),
    ("POST", "/v1/api/pay/{token}/webhook"),
    # The webhook is authenticated by its HMAC signature, not by a token.
    ("GET", "/v1/api/webhooks/whatsapp"),
    ("POST", "/v1/api/webhooks/whatsapp"),
    # Ingest is authenticated by a per-workspace key, not by a token: a mail
    # provider posting a forwarded message has no user session.
    ("POST", "/v1/api/ingest/email"),
    ("POST", "/v1/api/ingest/calendar"),
    # The unsubscribe link is opened by a customer, not a user. The signed token
    # in the path is what protects it, and it names one workspace and one
    # contact.
    ("GET", "/v1/api/unsubscribe/{token}"),
    ("POST", "/v1/api/unsubscribe/{token}"),
}

# The dependencies that are a role check. ``require_owner`` is one: it is not a
# workspace role, but it is the door on the console routes, and a route behind it
# is protected in the way this file means. A route with no entry here and no role
# check is the failure this list exists to catch.
ROLE_DEPENDENCIES = ("RoleChecker", "require_owner")


def _dependency_names(route: APIRoute) -> set[str]:
    """Every dependency callable under the route, including nested ones."""
    names: set[str] = set()
    stack = list(route.dependant.dependencies)
    while stack:
        dep = stack.pop()
        call = getattr(dep, "call", None)
        if call is not None:
            names.add(getattr(call, "__qualname__", getattr(call, "__name__", str(call))))
        stack.extend(getattr(dep, "dependencies", []) or [])
    return names


def _authenticated_routes():
    for path, route in app_routes():
        for method in sorted(route.methods):
            yield method, path, route


def test_every_authenticated_route_declares_a_role():
    unprotected = []

    for method, path, route in _authenticated_routes():
        if (method, path) in PUBLIC_ROUTES:
            continue

        names = _dependency_names(route)
        if not any(role in name for name in names for role in ROLE_DEPENDENCIES):
            unprotected.append((method, path, sorted(names)))

    assert not unprotected, (
        "These routes are reachable without a role check. Give each one "
        "require_admin(), require_member() or require_viewer(), or add it to "
        "PUBLIC_ROUTES if it is genuinely public:\n"
        + "\n".join(f"  {method} {path} (dependencies: {names})" for method, path, names in unprotected)
    )


def test_the_public_allowlist_has_no_stale_entries():
    """
    A route that was removed or renamed should not leave its allowlist entry
    behind, or the next route to take that path would inherit its exemption.
    """
    live = {(method, path) for method, path, _route in _authenticated_routes()}
    stale = PUBLIC_ROUTES - live
    assert not stale, f"PUBLIC_ROUTES lists routes that no longer exist: {sorted(stale)}"


def test_no_route_falls_back_to_bare_authentication():
    """
    get_current_user() without a role is authentication without authorization,
    which is how a viewer ended up able to write.
    """
    offenders = []
    for method, path, route in _authenticated_routes():
        names = _dependency_names(route)
        # The console routes authenticate the caller and then ask the owner table;
        # that is an authorization check, so require_owner counts here too.
        if "get_current_user" in names and not any(
            role in n for n in names for role in ROLE_DEPENDENCIES
        ):
            offenders.append((method, path))

    assert not offenders, (
        "These routes authenticate the caller and never check their role: "
        f"{offenders}"
    )
