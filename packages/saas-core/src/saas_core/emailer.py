"""Outbound e-mail. SMTP in every environment (MailHog locally); an in-memory outbox for tests."""

from __future__ import annotations

import logging
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage

from starlette.concurrency import run_in_threadpool

from saas_core.settings import CoreSettings

log = logging.getLogger(__name__)


@dataclass
class SentEmail:
    to: str
    subject: str
    body: str


class Emailer:
    async def send(self, to: str, subject: str, body: str) -> None:  # pragma: no cover - interface
        raise NotImplementedError


class SmtpEmailer(Emailer):
    def __init__(self, settings: CoreSettings) -> None:
        self.s = settings

    def _send_sync(self, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"] = self.s.smtp_from
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(self.s.smtp_host, self.s.smtp_port, timeout=10) as smtp:
            if self.s.smtp_starttls:
                smtp.starttls()
            if self.s.smtp_username and self.s.smtp_password:
                smtp.login(self.s.smtp_username, self.s.smtp_password)
            smtp.send_message(msg)

    async def send(self, to: str, subject: str, body: str) -> None:
        await run_in_threadpool(self._send_sync, to, subject, body)
        log.info("email sent", extra={"subject": subject})  # recipient deliberately not logged


@dataclass
class MemoryEmailer(Emailer):
    outbox: list[SentEmail] = field(default_factory=list)

    async def send(self, to: str, subject: str, body: str) -> None:
        self.outbox.append(SentEmail(to, subject, body))
