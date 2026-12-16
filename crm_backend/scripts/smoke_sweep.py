#!/usr/bin/env python3
"""
Smoke sweep for the CRM API: call every GET route once, as a real signed-in user,
against a database built by `alembic upgrade head`.

This file began as the auditor's script and is kept as it was written: it walks
the served schema instead of the source, and it posts to the routes a signed-out
person uses, which is the thing the pytest suite could not see.

Why this exists: the pytest suite stayed green while main answered 500 to
/auth/users/me, because no test loads the endpoint the frontend calls first. A
missing migration is invisible to tests that never touch the column. This walks
the served schema instead of the source, so a model/migration drift shows up as a
failure the moment it is introduced.

Usage
    API_BASE=http://127.0.0.1:8000 ADMIN_EMAIL=admin@example.com \
    ADMIN_PASSWORD=... python smoke_sweep.py [sweep|flows] [--all]

    sweep  (default) every GET route in /openapi.json that takes no path params.
            Any 5xx fails the run; 4xx are reported but only fail with --strict-4xx.
    flows  the four flows the suite cannot see: sessions create/revoke, MFA
           enrol + sign-in with a TOTP code + one recovery code (and reuse
           refused), email verification with a freshly minted token, contact
           import preview/commit.

Exit code 0 only when every check passes.
"""
import base64
import hashlib
import hmac
import json
import os
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API_BASE = os.environ.get("API_BASE", "http://127.0.0.1:8000").rstrip("/")
API = API_BASE + "/v1/api"
EMAIL = os.environ.get("ADMIN_EMAIL", "admin@example.com")
PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

# Routes that are expected to answer outside 2xx even when everything is healthy,
# with the reason. Anything not listed here that answers 5xx fails the run.
EXPECTED = {
    "/v1/api/webhooks/whatsapp": (403, "Meta's verify handshake, needs the shared token"),
    "/v1/api/finance/gst/summary": (422, "needs a from/to date"),
    "/v1/api/finance/receivables/aging": (422, "needs as_of"),
}

failures = []
notes = []


def call(method, path, token=None, body=None, form=None):
    hdrs = {}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    if token:
        hdrs["Authorization"] = "Bearer " + token
    req = urllib.request.Request(API + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            try:
                return r.status, json.loads(raw)
            except ValueError:
                return r.status, raw[:200]
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw[:200]


def call_absolute(path, token=None):
    """A GET at the server root, outside the /v1/api prefix."""
    hdrs = {"Authorization": "Bearer " + token} if token else {}
    req = urllib.request.Request(API_BASE + path, headers=hdrs, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            try:
                return r.status, json.loads(raw)
            except ValueError:
                return r.status, raw[:200]
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:200]


def login(email=EMAIL, password=PASSWORD):
    status, body = call("POST", "/auth/token", form={
        "grant_type": "password", "username": email, "password": password,
    })
    if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
        raise SystemExit(f"sign-in failed ({status}): {body}")
    return body["access_token"]


def totp(secret):
    s = secret.strip().upper()
    s += "=" * (-len(s) % 8)
    counter = int(time.time()) // 30
    digest = hmac.new(base64.b32decode(s), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    return str((struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1000000).zfill(6)


def sweep(strict_4xx=False):
    token = login()
    spec = json.load(urllib.request.urlopen(API_BASE + "/openapi.json", timeout=30))
    checked = 0
    for path in sorted(spec["paths"]):
        if "{" in path:
            continue
        for method in spec["paths"][path]:
            if method.lower() != "get":
                continue
            # Paths outside /v1/api (the health probes, the root) live at the
            # server root, so they are called as they appear in the schema.
            if path.startswith("/v1/api"):
                status, body = call("GET", path.replace("/v1/api", "", 1), token=token)
            else:
                status, body = call_absolute(path, token=token)
            checked += 1
            expected = EXPECTED.get(path)
            if status >= 500:
                failures.append(f"{status} {path} {str(body)[:120]}")
            elif expected and status == expected[0]:
                continue
            elif status >= 400:
                (failures if strict_4xx else notes).append(f"{status} {path} {str(body)[:120]}")
    print(f"swept {checked} GET routes: {len(failures)} failing, {len(notes)} unexpected 4xx")
    for line in notes:
        print("  4xx", line)
    for line in failures:
        print("  FAIL", line)


def flows():
    token = login()
    # 1. Sessions: a second sign-in, then end it, then prove the token is dead.
    other = login()
    status, sessions = call("GET", "/auth/sessions", token=token)
    if status != 200 or not isinstance(sessions, list):
        failures.append(f"sessions list {status}")
        return
    target = next((s["id"] for s in sessions if not s["current"] and not s["revoked_at"]), None)
    if target is None:
        failures.append("no non-current session to end")
    else:
        status, _ = call("DELETE", f"/auth/sessions/{target}", token=token)
        if status != 200:
            failures.append(f"end session {status}")
        status, _ = call("GET", "/auth/users/me", token=other)
        if status != 401:
            failures.append(f"a revoked session still works ({status})")

    # 2. MFA: enrol, confirm with a real code, sign in with a code, then spend a
    #    recovery code once and prove it is refused the second time.
    status, enrol = call("POST", "/auth/mfa/enrol", token=token)
    if status != 200 or not isinstance(enrol, dict) or not enrol.get("secret"):
        failures.append(f"mfa enrol {status}")
    else:
        secret = enrol["secret"]
        status, confirm = call("POST", "/auth/mfa/confirm", token=token, body={"code": totp(secret)})
        codes = confirm.get("recovery_codes") if isinstance(confirm, dict) else None
        if status != 200 or not codes:
            failures.append(f"mfa confirm {status}")
        else:
            status, step = call("POST", "/auth/token", form={
                "grant_type": "password", "username": EMAIL, "password": PASSWORD})
            challenge = step.get("challenge_token") if isinstance(step, dict) else None
            if status != 200 or not challenge:
                failures.append(f"password step did not ask for the second factor ({status})")
            else:
                status, done = call("POST", "/auth/mfa/verify", body={
                    "challenge_token": challenge, "code": totp(secret)})
                if status != 200 or not done.get("access_token"):
                    failures.append(f"sign-in with a TOTP code {status}")
                status, step = call("POST", "/auth/token", form={
                    "grant_type": "password", "username": EMAIL, "password": PASSWORD})
                challenge = step.get("challenge_token") if isinstance(step, dict) else None
                status, used = call("POST", "/auth/mfa/verify", body={
                    "challenge_token": challenge, "recovery_code": codes[0]})
                if status != 200 or not used.get("access_token"):
                    failures.append(f"sign-in with a recovery code {status}")
                status, step = call("POST", "/auth/token", form={
                    "grant_type": "password", "username": EMAIL, "password": PASSWORD})
                challenge = step.get("challenge_token") if isinstance(step, dict) else None
                status, again = call("POST", "/auth/mfa/verify", body={
                    "challenge_token": challenge, "recovery_code": codes[0]})
                if status == 200:
                    failures.append("a spent recovery code was accepted again")
            status, _ = call("POST", "/auth/mfa/disable", token=token, body={"password": PASSWORD})
            if status != 200:
                failures.append(f"mfa disable {status}")

    # 3. Email verification: a link minted by the app itself must verify.
    #    MINT_CMD is a shell command that prints a token for ADMIN_EMAIL, so the
    #    sweep does not need to know how the app signs one.
    mint_cmd = os.environ.get("MINT_CMD")
    if mint_cmd:
        import subprocess
        minted = subprocess.run(mint_cmd, shell=True, capture_output=True, text=True)
        token_text = minted.stdout.strip()
        print(f"  mint: rc={minted.returncode} len={len(token_text)} err={minted.stderr.strip()[-200:]}")
        status, body = call("POST", "/auth/email/verify", body={"token": token_text})
        print(f"  verify: {status} {str(body)[:200]}")
        if status != 200:
            failures.append(f"a freshly minted verification link was refused ({status})")
    else:
        notes.append("email verification skipped: set MINT_CMD to mint a token")

    # 4. Import: preview and commit the same rows, and compare the two answers.
    rows = [{"Name": "Smoke Row", "Email": f"smoke-{int(time.time())}@example.in"}]
    status, preview = call("POST", "/imports/preview", token=token, body={"entity": "contacts", "rows": rows})
    if status != 200 or preview.get("would_create") != 1:
        failures.append(f"import preview {status} {preview}")
    else:
        status, commit = call("POST", "/imports/commit", token=token, body={"entity": "contacts", "rows": rows})
        if status != 200 or commit.get("created") != 1:
            failures.append(f"import commit {status} {commit}")


if __name__ == "__main__":
    if not PASSWORD:
        raise SystemExit("ADMIN_PASSWORD is required")
    mode = next((a for a in sys.argv[1:] if not a.startswith("-")), "sweep")
    if mode == "flows":
        flows()
    else:
        sweep(strict_4xx="--strict-4xx" in sys.argv)
    if failures:
        print(f"FAILED ({len(failures)})")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("all checks passed")
