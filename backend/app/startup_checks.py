"""Checks that only warn, run once when the API starts. Messages hold no setting values."""

import logging

from app.config import Settings

logger = logging.getLogger("coedit.startup")


def exposure_warning(settings: Settings) -> str | None:
    if not settings.council_allow_local_providers or settings.web_loopback_only:
        return None
    return (
        "COUNCIL_ALLOW_LOCAL_PROVIDERS is on and the web port is not declared loopback-only "
        "(WEB_LOOPBACK_ONLY): anyone who can reach the web app can register and make this server "
        "call internal services. Publish the web port on 127.0.0.1 only "
        "(docs/RUNNING_THE_SURVEY.md) or turn local providers off."
    )


def log_warnings(settings: Settings) -> None:
    if message := exposure_warning(settings):
        logger.warning(message)
