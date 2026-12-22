"""A broken mail server must not crash sign-up, leak which accounts exist, or hide that mail did not go out."""

from __future__ import annotations

import logging

import pytest
from conftest import PASSWORD, make_settings, new_client, token_from

from saas_core.emailer import EmailDeliveryError, Emailer, MemoryEmailer, SmtpEmailer


class FailingEmailer(Emailer):
    def __init__(self) -> None:
        self.attempts = 0

    async def send(self, to: str, subject: str, body: str) -> None:
        self.attempts += 1
        raise EmailDeliveryError("ConnectionRefusedError")


def set_mail(core, emailer: Emailer) -> Emailer:
    """Swap the mailer everywhere it is held: the auth hooks keep their own reference, separate from `core.emailer`."""
    core.emailer = core.auth.emailer = emailer
    return emailer


def _register(client, email: str):
    return client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "full_name": "T"})


async def test_sign_up_succeeds_and_says_the_mail_failed(app, core):
    client = await new_client(app)
    failing = set_mail(core, FailingEmailer())
    r = await _register(client, "new@example.com")
    assert failing.attempts == 1  # the failure path really ran
    assert r.status_code == 201  # the account exists; it is not a server error
    assert r.headers["x-email-delivery"] == "failed"

    # The person can recover with the resend endpoint once mail works; the account is not stuck.
    set_mail(core, MemoryEmailer())
    assert (await client.post("/api/auth/request-verify-token", json={"email": "new@example.com"})).status_code == 202
    token = token_from(core.emailer.outbox, "/verify?token=", "new@example.com")
    assert (await client.post("/api/auth/verify", json={"token": token})).status_code == 200


async def test_sign_up_with_working_mail_has_no_failure_header(app, core):
    client = await new_client(app)
    r = await _register(client, "ok@example.com")
    assert r.status_code == 201
    assert "x-email-delivery" not in r.headers
    assert len(core.emailer.outbox) == 1


async def test_resend_verification_cannot_be_used_to_find_registered_addresses(app, core):
    client = await new_client(app)
    await _register(client, "pending@example.com")  # unverified, so a resend really sends mail
    failing = set_mail(core, FailingEmailer())
    known = await client.post("/api/auth/request-verify-token", json={"email": "pending@example.com"})
    unknown = await client.post("/api/auth/request-verify-token", json={"email": "nobody@example.com"})
    assert failing.attempts == 1  # only the known address triggered a send, and it failed
    assert known.status_code == unknown.status_code == 202
    assert known.content == unknown.content
    assert "x-email-delivery" not in known.headers and "x-email-delivery" not in unknown.headers


async def test_forgot_password_answers_the_same_when_mail_is_down(app, core, alice):
    client = await new_client(app)
    failing = set_mail(core, FailingEmailer())
    known = await client.post("/api/auth/forgot-password", json={"email": alice.email})
    unknown = await client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert failing.attempts == 1  # only the known address triggered a send, and it failed
    assert known.status_code == unknown.status_code == 202
    assert known.content == unknown.content
    assert "x-email-delivery" not in known.headers


async def test_failed_invitation_is_saved_and_reported_as_a_mail_problem(app, core, alice):
    org = (await alice.client.post("/api/orgs", json={"name": "Acme"})).json()["id"]
    failing = set_mail(core, FailingEmailer())
    r = await alice.client.post(f"/api/orgs/{org}/invitations", json={"email": "friend@example.com", "role": "viewer"})
    assert failing.attempts == 1
    assert r.status_code == 502
    assert "saved, but the e-mail could not be sent" in r.json()["detail"]
    listed = (await alice.client.get(f"/api/orgs/{org}/invitations")).json()
    assert [i["email"] for i in listed] == ["friend@example.com"]  # nothing is silently lost


async def test_smtp_failure_becomes_a_typed_error_without_logging_the_recipient(database_url, caplog):
    emailer = SmtpEmailer(make_settings(database_url, smtp_host="127.0.0.1", smtp_port=1))
    with caplog.at_level(logging.ERROR, logger="saas_core.emailer"), pytest.raises(EmailDeliveryError):
        await emailer.send("private.person@example.com", "Subject", "token=secret-value")
    assert "email delivery failed" in caplog.text
    assert "private.person" not in caplog.text and "secret-value" not in caplog.text
