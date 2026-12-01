"""Nothing in the environment may change where the key-using scripts send it:
scripts/rag_smoke_real.py and scripts/rag_eval_real.py. Real SDK clients are built with a
placeholder key and inspected; nothing is sent."""

import os

import pytest

from app.council.adapters import build_adapters
from app.models import Provider
from tests.rag_script_helpers import CANARY, SCRIPTS, load, set_environment

smoke = load("rag_smoke_real")
evaluate = load("rag_eval_real")


@pytest.fixture(params=SCRIPTS)
def script(request, monkeypatch, tmp_path):
    """Each script in turn, with its own variables set and logging left alone."""
    module = {"rag_smoke_real": smoke, "rag_eval_real": evaluate}[request.param]
    set_environment(monkeypatch, tmp_path, module)
    return module


def environment_seen_by(script) -> dict:
    """The environment the script's run would start with."""
    seen: dict = {}

    def look(setup):
        seen.update(os.environ)
        return 0

    async def look_async(setup):
        return look(setup)

    run = look_async if script is smoke else look
    arguments = [] if script is smoke else ["--max-calls", "5"]
    assert script.main(arguments, run) == 0
    return seen


ELSEWHERE = "http://elsewhere.invalid:3128"

#: names that choose a destination, hold a credential, add headers, switch on logging or
#: recording, or change which certificates are trusted (taken from the installed SDKs)
REDIRECTING = [
    # Anthropic
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_CUSTOM_HEADERS",
    "ANTHROPIC_LOG", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR", "ANTHROPIC_BEDROCK_BASE_URL",
    "ANTHROPIC_VERTEX_BASE_URL", "ANTHROPIC_FOUNDRY_BASE_URL", "ANTHROPIC_FOUNDRY_API_KEY",
    "ANTHROPIC_AWS_BASE_URL", "ANTHROPIC_GOOGLE_CLOUD_BASE_URL", "ANTHROPIC_IDENTITY_TOKEN_FILE",
    "ANTHROPIC_OPEN_TELEMETRY", "CLOUD_ML_REGION",
    # OpenAI and Azure
    "OPENAI_API_KEY", "OPENAI_ADMIN_KEY", "OPENAI_BASE_URL", "OPENAI_CUSTOM_HEADERS",
    "OPENAI_ORG_ID", "OPENAI_PROJECT_ID", "OPENAI_LOG", "OPENAI_API_TYPE",
    "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY",
    # Google, including the app's own GOOGLE_BASE_URL and the SDK's recording switches
    "GOOGLE_BASE_URL", "GOOGLE_GEMINI_BASE_URL", "GOOGLE_VERTEX_BASE_URL", "GOOGLE_API_KEY",
    "GEMINI_API_KEY", "GOOGLE_GENAI_API_KEY", "GOOGLE_GENAI_ACCESS_TOKEN",
    "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_ENTERPRISE", "GOOGLE_GENAI_DEFAULT_HEADERS",
    "GOOGLE_GENAI_CLIENT_MODE", "GOOGLE_GENAI_REPLAYS_DIRECTORY", "GOOGLE_GENAI_DEBUG",
    "GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_CLOUD_PROJECT",
    # Bedrock
    "AWS_BEARER_TOKEN_BEDROCK", "AWS_BEDROCK_BASE_URL",
    # proxies, either case
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy",
    "Https_Proxy", "FTP_PROXY", "GRPC_PROXY",
    # trusted certificates, netrc, TLS key logging
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NETRC",
    "SSLKEYLOGFILE",
    # any other base URL or endpoint, in any letter case
    "Some_Vendor_Base_Url", "OTEL_EXPORTER_OTLP_ENDPOINT", "google_base_url",
]  # fmt: skip
KEPT = {
    "RAG_EMBED_DIR": "/models",
    "COUNCIL_MODEL_ANTHROPIC": "claude-sonnet-5-5",
    "COUNCIL_PRICES": "{}",
    "PATH": os.environ["PATH"],
    "HOME": "/home/someone",
}


@pytest.mark.parametrize("name", REDIRECTING)
def test_the_variable_is_gone_before_anything_runs(script, monkeypatch, name: str) -> None:
    monkeypatch.setenv(name, ELSEWHERE)
    seen = environment_seen_by(script)
    present = name in seen  # a bare boolean: a failure must not print the environment
    assert not present


def test_what_the_script_needs_is_kept_and_proxies_are_switched_off(script, monkeypatch) -> None:
    for name, value in KEPT.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("no_proxy", "something")
    seen = environment_seen_by(script)
    expected = dict(KEPT)
    if script is evaluate:
        del expected["RAG_EMBED_DIR"]  # set by set_environment to a real directory
    changed = [name for name, value in expected.items() if seen.get(name) != value]
    assert not changed
    # "*" turns off every proxy, including one set in the operating system's settings
    no_proxy = (seen.get("NO_PROXY"), "no_proxy" in seen)
    assert no_proxy == ("*", False)


#: app settings a shell with deploy values could hold, each of which would break or change a run
HOSTILE_SETTINGS = {
    "APP_ENV": "production",
    "REGISTRATION": "closed",
    "REGISTRATION_INVITE_CODES": "short",
    "REGISTRATION_ALLOWLIST": "not-an-address",
    "RATE_LIMIT_IP_MAX": "1",
    "RATE_LIMIT_EMAIL_MAX": "1",
    "RATE_LIMIT_REGISTER_IP_MAX": "1",
    "RAG_DAILY_QUESTIONS": "1",
    "COUNCIL_FAKE": "1",
    "STORAGE_BACKEND": "nexuscloud",
}


def test_deploy_settings_in_the_shell_do_not_reach_the_app(script, monkeypatch) -> None:
    from app.config import Settings

    for name, value in HOSTILE_SETTINGS.items():
        monkeypatch.setenv(name, value)
    before = dict(os.environ)
    try:
        script.pin_app_settings()
        for name in ("APP_SECRET", "WS_TICKET_SECRET"):
            os.environ[name] = "x" * 40
        settings = Settings(_env_file=None)
    finally:
        os.environ.clear()
        os.environ.update(before)
    assert (settings.app_env, settings.registration, settings.council_fake) == (
        "development",
        "open",
        False,
    )
    assert (settings.rate_limit_ip_max, settings.rate_limit_register_ip_max) == (0, 0)
    assert settings.rag_daily_questions >= 1000 and settings.storage_backend == "local"


def adapter_for(provider: str, base_url: str | None = None):
    from app.council.adapters.anthropic import AnthropicAdapter
    from app.council.adapters.google import GoogleAdapter
    from app.council.adapters.openai import OpenAIAdapter

    if base_url is None:
        return build_adapters({Provider(provider): CANARY})[Provider(provider)]
    kinds = {"anthropic": AnthropicAdapter, "openai": OpenAIAdapter, "google": GoogleAdapter}
    return kinds[provider](CANARY, "some-model", base_url)


@pytest.mark.parametrize("provider", smoke.PROVIDERS)
def test_after_clearing_the_real_client_goes_to_the_official_host_with_no_proxy(
    monkeypatch, provider: str
) -> None:
    for name in REDIRECTING:
        monkeypatch.setenv(name, ELSEWHERE)
    before = dict(os.environ)
    try:
        smoke.clear_environment()
        smoke.check_destination(adapter_for(provider), provider)
    finally:
        os.environ.clear()
        os.environ.update(before)  # monkeypatch then undoes its own values


@pytest.mark.parametrize("provider", smoke.PROVIDERS)
def test_a_client_pointed_elsewhere_is_refused(monkeypatch, provider: str) -> None:
    for name in list(os.environ):
        if smoke.must_clear(name):
            monkeypatch.delenv(name)
    for url in ("https://elsewhere.invalid", "http://api.anthropic.com"):
        with pytest.raises(smoke.CannotRun) as refused:
            smoke.check_destination(adapter_for(provider, url), provider)
        assert CANARY not in str(refused.value)


@pytest.mark.parametrize("provider", smoke.PROVIDERS)
def test_a_client_with_a_proxy_is_refused(monkeypatch, provider: str) -> None:
    for name in list(os.environ):
        if smoke.must_clear(name):
            monkeypatch.delenv(name)
    monkeypatch.setenv("HTTPS_PROXY", ELSEWHERE)
    with pytest.raises(smoke.CannotRun, match="proxy"):
        smoke.check_destination(adapter_for(provider), provider)


def test_the_apps_own_base_url_settings_must_be_unset(monkeypatch) -> None:
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "google_base_url", "https://elsewhere.invalid")
    with pytest.raises(smoke.CannotRun, match="google_base_url"):
        smoke.check_settings()


class Stopped(BaseException):
    """Raised in place of the first thing each script does with a database."""


def test_each_scripts_own_entry_point_pins_the_settings(script, monkeypatch) -> None:
    """Through the real run function, up to the database: without the pin, COUNCIL_FAKE=1
    would send to the provider and label the answers "demo", and REGISTRATION=closed would
    stop the run."""
    from rag_eval import run as eval3

    for name, value in HOSTILE_SETTINGS.items():
        monkeypatch.setenv(name, value)
    seen: dict = {}

    def stop(*_args):
        seen.update(os.environ)
        raise Stopped

    async def stop_async(*_args):
        stop()

    monkeypatch.setattr(eval3, "prepare_database", stop)  # rag_eval_real
    monkeypatch.setattr(smoke, "_create_database", stop_async)  # rag_smoke_real
    arguments = [] if script is smoke else ["--yes", "--max-calls", "5"]
    before = dict(os.environ)
    try:
        assert script.main(arguments) == 2  # the marker ends the run, as any error would
    finally:
        os.environ.clear()
        os.environ.update(before)
    wrong = [name for name, value in script.APP_SETTINGS.items() if seen.get(name) != value]
    assert seen and not wrong
