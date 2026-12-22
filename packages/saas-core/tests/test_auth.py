"""Accounts, sessions, password policy, CSRF, rate limiting, security headers, settings."""

from __future__ import annotations

import pytest
from conftest import PASSWORD, make_settings, new_client, signup, token_from
from sqlalchemy import create_engine, text

from saas_core.settings import ConfigError, CoreSettings


async def test_login_requires_verified_email(app, core):
    client = await new_client(app)
    r = await client.post("/api/auth/register", json={"email": "u@example.com", "password": PASSWORD})
    assert r.status_code == 201
    assert r.json()["is_verified"] is False
    r = await client.post("/api/auth/login", data={"username": "u@example.com", "password": PASSWORD})
    assert r.status_code == 400 and r.json()["detail"] == "LOGIN_USER_NOT_VERIFIED"
    token = token_from(core.emailer.outbox, "/verify?token=", "u@example.com")
    assert (await client.post("/api/auth/verify", json={"token": token})).status_code == 200
    r = await client.post("/api/auth/login", data={"username": "u@example.com", "password": PASSWORD})
    assert r.status_code == 204
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    me = await client.get("/api/users/me")
    assert me.status_code == 200 and me.json()["email"] == "u@example.com"


async def test_passwords_are_hashed_with_argon2(alice, database_url):
    eng = create_engine(database_url)
    with eng.connect() as c:
        stored = c.execute(text("select hashed_password from users where email = 'alice@example.com'")).scalar_one()
    eng.dispose()
    assert stored.startswith("$argon2") and PASSWORD not in stored


@pytest.mark.parametrize(
    ("password", "reason"),
    [("short", "at least 12"), ("weakpw-weakpw-weakpw", None), ("x" * 129, "at most 128")],
)
async def test_password_policy(app, password, reason):
    client = await new_client(app)
    email = "weakpw@example.com" if reason is None else "p@example.com"
    r = await client.post("/api/auth/register", json={"email": email, "password": password})
    assert r.status_code == 400
    detail = r.json()["detail"]["reason"]
    assert (reason or "e-mail") in detail


async def test_wrong_password_and_unknown_user_look_the_same(app, alice):
    client = await new_client(app)
    a = await client.post("/api/auth/login", data={"username": alice.email, "password": "wrong password!!"})
    b = await client.post("/api/auth/login", data={"username": "nobody@example.com", "password": "wrong password!!"})
    assert a.status_code == b.status_code == 400
    assert a.json() == b.json() == {"detail": "LOGIN_BAD_CREDENTIALS"}


async def test_logout_revokes_session_server_side(alice):
    old_cookie = alice.client.cookies.get("session")
    assert (await alice.client.post("/api/auth/logout")).status_code == 204
    alice.client.cookies.set("session", old_cookie)
    assert (await alice.client.get("/api/users/me")).status_code == 401


async def test_password_reset_revokes_existing_sessions(app, core, alice):
    other = await new_client(app)
    assert (await other.post("/api/auth/forgot-password", json={"email": alice.email})).status_code == 202
    token = token_from(core.emailer.outbox, "/reset-password?token=", alice.email)
    new_password = "a completely new passphrase"
    r = await other.post("/api/auth/reset-password", json={"token": token, "password": new_password})
    assert r.status_code == 200
    assert (await alice.client.get("/api/users/me")).status_code == 401
    r = await other.post("/api/auth/login", data={"username": alice.email, "password": new_password})
    assert r.status_code == 204
    # The reset token is single-use.
    r = await other.post("/api/auth/reset-password", json={"token": token, "password": "yet another passphrase"})
    assert r.status_code == 400


async def test_forgot_password_does_not_reveal_unknown_emails(app, core):
    client = await new_client(app)
    r = await client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert r.status_code == 202
    assert core.emailer.outbox == []


async def test_cookie_requests_without_csrf_header_are_rejected(alice):
    r = await alice.client.post("/api/orgs", json={"name": "X"}, headers={"X-CSRF-Protection": ""})
    assert r.status_code == 403 and "CSRF" in r.json()["detail"]
    r = await alice.client.post("/api/orgs", json={"name": "X"})
    assert r.status_code == 201


async def test_login_endpoint_is_rate_limited_per_ip(core_factory):
    core = core_factory(auth_rate_limit=5)
    app = core.create_app("t", routers=[])
    client = await new_client(app)
    codes = [(await client.post("/api/auth/login", data={"username": "x@example.com", "password": "nope nope nope"})).status_code for _ in range(7)]
    assert codes[:5] == [400] * 5
    assert codes[5:] == [429, 429]


async def test_login_is_throttled_per_account(app, core, alice):
    client = await new_client(app)
    for _ in range(10):
        await client.post("/api/auth/login", data={"username": alice.email, "password": "wrong password!!"})
    # Even the correct password is refused while the account is throttled.
    r = await client.post("/api/auth/login", data={"username": alice.email, "password": PASSWORD})
    assert r.status_code == 400


async def test_failed_logins_are_audited(app, alice, database_url):
    client = await new_client(app)
    await client.post("/api/auth/login", data={"username": alice.email, "password": "wrong password!!"})
    eng = create_engine(database_url)
    with eng.connect() as c:
        n = c.execute(text("select count(*) from audit_events where action = 'auth.login_failed'")).scalar_one()
    eng.dispose()
    assert n == 1


async def test_security_headers(app):
    client = await new_client(app)
    r = await client.get("/api/health")
    assert r.json() == {"status": "ok"}
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"


async def test_interactive_docs_are_exempt_from_the_api_csp(app):
    # Swagger UI needs its CDN scripts; the exemption is the /api/docs path only, and docs are off in production.
    client = await new_client(app)
    r = await client.get("/api/docs")
    assert r.status_code == 200
    assert "content-security-policy" not in r.headers
    assert "content-security-policy" in (await client.get("/api/openapi.json")).headers


def test_settings_reject_weak_or_insecure_configuration(database_url):
    with pytest.raises(ConfigError, match="32 characters"):
        make_settings(database_url, secret_key="short")
    with pytest.raises(ConfigError, match="COOKIE_SECURE"):
        make_settings(database_url, environment="production", cookie_secure=False)
    with pytest.raises(ConfigError, match="https"):
        make_settings(database_url, environment="production", cookie_secure=True)
    with pytest.raises(ConfigError, match="psycopg"):
        CoreSettings(database_url="sqlite:///x.db", secret_key="t" * 40, app_base_url="http://x")
    with pytest.raises(ConfigError, match="SMTP_FROM"):
        make_settings(database_url, environment="production", cookie_secure=True, app_base_url="https://x.example")
    ok = make_settings(database_url, environment="production", cookie_secure=True, app_base_url="https://x.example", smtp_from="no-reply@x.example")
    assert ok.environment == "production"


def test_production_requires_an_smtp_host(monkeypatch):
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql+psycopg://u:p@h/db")
    monkeypatch.setenv("APP_SECRET_KEY", "t" * 40)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("APP_SMTP_HOST", raising=False)
    with pytest.raises(ConfigError, match="SMTP_HOST"):
        CoreSettings.from_env()


async def test_unverified_user_cannot_use_org_endpoints(app, core):
    acc = await signup(app, core, "late@example.com", login=False)
    r = await acc.client.post("/api/orgs", json={"name": "X"})
    assert r.status_code == 401
