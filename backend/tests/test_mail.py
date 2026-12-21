import logging
import smtplib
from typing import ClassVar

import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings
from app.services import mail
from app.services.mail import Mail, MailError, OutboxMailer, SmtpMailer


def _settings(**kw) -> Settings:
    base = {
        "mail_backend": "smtp",
        "smtp_host": "smtp.example.test",
        "smtp_port": 587,
        "smtp_username": "mailer",
        "smtp_password": SecretStr("secret-pw"),
        "mail_from": "Coedit <no-reply@example.test>",
    }
    return Settings(**{**base, **kw})


class FakeSMTP:
    calls: ClassVar[list[tuple]] = []
    fail_with: Exception | None = None

    def __init__(self, host, port, timeout=None):
        FakeSMTP.calls.append(("connect", host, port, timeout))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, *a, **k):
        FakeSMTP.calls.append(("starttls",))

    def login(self, user, password):
        if FakeSMTP.fail_with:
            raise FakeSMTP.fail_with
        FakeSMTP.calls.append(("login", user, password))

    def send_message(self, msg):
        FakeSMTP.calls.append(("send", msg))


@pytest.fixture(autouse=True)
def _fake_smtp(monkeypatch):
    FakeSMTP.calls = []
    FakeSMTP.fail_with = None
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)


async def test_outbox_records_mails_in_order() -> None:
    box = OutboxMailer()
    await box.send(Mail(to="a@example.com", subject="one", text="x"))
    await box.send(Mail(to="b@example.com", subject="two", text="y"))
    assert [m.to for m in box.sent] == ["a@example.com", "b@example.com"]
    box.clear()
    assert box.sent == []


async def test_smtp_mailer_uses_starttls_login_and_sends_one_message() -> None:
    m = SmtpMailer(_settings())
    await m.send(Mail(to="user@example.com", subject="Verify your email", text="link"))
    kinds = [c[0] for c in FakeSMTP.calls]
    assert kinds == ["connect", "starttls", "login", "send"]
    assert FakeSMTP.calls[2] == ("login", "mailer", "secret-pw")
    msg = FakeSMTP.calls[3][1]
    assert msg["From"] == "Coedit <no-reply@example.test>"
    assert msg["To"] == "user@example.com"
    assert msg["Subject"] == "Verify your email"
    assert "link" in msg.get_content()


async def test_smtp_without_starttls_skips_it() -> None:
    m = SmtpMailer(_settings(smtp_starttls=False))
    await m.send(Mail(to="u@example.com", subject="s", text="t"))
    assert "starttls" not in [c[0] for c in FakeSMTP.calls]


async def test_a_header_injection_attempt_in_the_address_is_refused() -> None:
    m = SmtpMailer(_settings())
    with pytest.raises(MailError):
        await m.send(Mail(to="a@example.com\nBcc: evil@example.com", subject="s", text="t"))
    assert FakeSMTP.calls == []


async def test_smtp_error_is_logged_by_class_only(caplog) -> None:
    FakeSMTP.fail_with = smtplib.SMTPAuthenticationError(535, b"secret-pw")
    m = SmtpMailer(_settings())
    with caplog.at_level(logging.DEBUG), pytest.raises(MailError) as err:
        await m.send(Mail(to="u@example.com", subject="s", text="t"))
    assert "secret-pw" not in caplog.text
    assert "secret-pw" not in str(err.value)
    assert "SMTPAuthenticationError" in caplog.text


def test_get_mailer_follows_the_setting(monkeypatch) -> None:
    mail.get_mailer.cache_clear()
    assert isinstance(mail.get_mailer(), OutboxMailer)  # test default
    mail.get_mailer.cache_clear()


def test_production_with_open_registration_requires_smtp() -> None:
    with pytest.raises(ValidationError, match="MAIL_BACKEND"):
        Settings(app_env="production", registration="open", mail_backend="outbox")


def test_production_smtp_needs_a_host_and_a_sender_and_tls() -> None:
    with pytest.raises(ValidationError, match="SMTP_HOST"):
        Settings(app_env="production", mail_backend="smtp", smtp_host="", mail_from="a@b.test")
    with pytest.raises(ValidationError, match="SMTP_STARTTLS"):
        _settings(app_env="production", smtp_starttls=False)


def test_verification_is_required_by_default_only_in_production() -> None:
    assert Settings(app_env="development").verification_required is False
    prod = _settings(app_env="production")  # smtp configured
    assert prod.verification_required is True
    assert Settings(app_env="development", require_verified_email=True).verification_required


def test_production_without_working_mail_does_not_lock_people_out() -> None:
    """Closed or invite-only production with the default outbox cannot deliver a verification link,
    so the rule must not turn itself on: people could never get past it."""
    prod = Settings(app_env="production", registration="closed", mail_backend="outbox")
    assert prod.verification_required is False


def test_asking_for_verification_without_a_mailer_is_refused_at_startup() -> None:
    with pytest.raises(ValidationError, match="REQUIRE_VERIFIED_EMAIL"):
        Settings(
            app_env="production",
            registration="closed",
            mail_backend="outbox",
            require_verified_email=True,
        )


def test_the_rule_can_be_turned_off_explicitly_even_with_mail() -> None:
    assert (
        _settings(app_env="production", require_verified_email=False).verification_required is False
    )
