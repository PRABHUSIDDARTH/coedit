"""The startup warning for local providers on a web port that others on the network may reach."""

import logging

import pytest

from app.config import Settings, get_settings
from app.main import app, lifespan


@pytest.mark.parametrize(
    ("allow_local", "loopback_only", "warns"),
    [(True, False, True), (True, True, False), (False, False, False), (False, True, False)],
)
async def test_startup_warns_only_for_local_providers_without_a_loopback_web_port(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    allow_local: bool,
    loopback_only: bool,
    warns: bool,
) -> None:
    monkeypatch.setattr(get_settings(), "council_allow_local_providers", allow_local)
    monkeypatch.setattr(get_settings(), "web_loopback_only", loopback_only)
    with caplog.at_level(logging.WARNING, logger="coedit.startup"):
        async with lifespan(app):
            pass
    messages = [r.getMessage() for r in caplog.records if r.name == "coedit.startup"]
    assert len(messages) == (1 if warns else 0)
    if warns:
        assert "COUNCIL_ALLOW_LOCAL_PROVIDERS" in messages[0]
        assert "WEB_LOOPBACK_ONLY" in messages[0]


def test_the_web_port_is_not_assumed_to_be_loopback_only() -> None:
    assert Settings().web_loopback_only is False


def test_the_warning_holds_no_setting_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.startup_checks import exposure_warning

    settings = get_settings()
    monkeypatch.setattr(settings, "council_allow_local_providers", True)
    monkeypatch.setattr(settings, "web_loopback_only", False)
    message = exposure_warning(settings)
    assert message is not None
    for value in (settings.app_secret, settings.ws_ticket_secret, settings.key_encryption_key):
        assert value not in message
    assert settings.database_url not in message and settings.web_origin not in message
