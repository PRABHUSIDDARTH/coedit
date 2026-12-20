"""Outgoing mail: one `send` behind an interface.

`SmtpMailer` speaks plain SMTP with the standard library (no provider SDK, so any provider works).
`OutboxMailer` keeps messages in memory, for tests and for local development without a mail server.
Mail text can carry a one-time link: it is never logged, and a failure is logged by exception class
only (never `str(exc)`, which can echo credentials).
"""

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from functools import lru_cache
from typing import Protocol

from pydantic import BaseModel

from app.config import Settings, get_settings

log = logging.getLogger(__name__)


class MailError(Exception):
    """The message could not be handed to the mail server. Carries no detail on purpose."""


class Mail(BaseModel):
    to: str
    subject: str  # fixed text only: never put user-supplied text in a header
    text: str


class Mailer(Protocol):
    async def send(self, mail: Mail) -> None: ...


#: the outbox is for tests and development; it holds links, so it must not grow without limit
OUTBOX_LIMIT = 1000


class OutboxMailer:
    def __init__(self) -> None:
        self.sent: list[Mail] = []

    async def send(self, mail: Mail) -> None:
        self.sent.append(mail)
        del self.sent[:-OUTBOX_LIMIT]

    def clear(self) -> None:
        self.sent.clear()


class SmtpMailer:
    def __init__(self, settings: Settings) -> None:
        self._s = settings

    def _build(self, mail: Mail) -> EmailMessage:
        if any(c in field for field in (mail.to, mail.subject) for c in "\r\n"):
            raise MailError("invalid header")
        msg = EmailMessage()
        msg["From"] = self._s.mail_from
        msg["To"] = mail.to
        msg["Subject"] = mail.subject
        msg.set_content(mail.text)
        return msg

    def _send_blocking(self, msg: EmailMessage) -> None:
        s = self._s
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10) as server:
            if s.smtp_starttls:
                server.starttls(context=ssl.create_default_context())
            if s.smtp_username:
                server.login(s.smtp_username, s.smtp_password.get_secret_value())
            server.send_message(msg)

    async def send(self, mail: Mail) -> None:
        msg = self._build(mail)
        try:
            await asyncio.to_thread(self._send_blocking, msg)
        except (OSError, smtplib.SMTPException) as exc:
            log.warning("mail send failed: %s", type(exc).__name__)
            raise MailError("mail could not be sent") from None


@lru_cache
def get_mailer() -> Mailer:
    settings = get_settings()
    return SmtpMailer(settings) if settings.mail_backend == "smtp" else OutboxMailer()
