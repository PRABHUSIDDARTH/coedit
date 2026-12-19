"""Ask the provider whether a key works, with one free read-only call (list models).

Only a clear refusal (401/403, or Google's 400 "API key not valid") marks a key invalid. A timeout,
a 5xx or a 429 says nothing about the key, so those return "unverified" and the key is still
saved. The key goes in a header, is never logged, and the provider's reply is not passed on."""

from typing import Literal

import httpx

from app.config import get_settings
from app.models import Provider

Result = Literal["valid", "invalid", "unverified"]


def _request(provider: Provider, key: str) -> tuple[str, dict[str, str]]:
    s = get_settings()
    if provider is Provider.anthropic:
        base = (s.anthropic_base_url or "https://api.anthropic.com").rstrip("/")
        return f"{base}/v1/models", {"x-api-key": key, "anthropic-version": "2023-06-01"}
    if provider is Provider.openai:
        base = (s.openai_base_url or "https://api.openai.com/v1").rstrip("/")
        return f"{base}/models", {"Authorization": f"Bearer {key}"}
    base = (s.google_base_url or "https://generativelanguage.googleapis.com").rstrip("/")
    return f"{base}/v1beta/models", {"x-goog-api-key": key}


async def check_key(
    provider: Provider, key: str, transport: httpx.AsyncBaseTransport | None = None
) -> Result:
    if not get_settings().key_check_enabled:
        return "unverified"
    url, headers = _request(provider, key)
    try:
        async with httpx.AsyncClient(timeout=10.0, transport=transport) as client:
            response = await client.get(
                url,
                headers=headers,
                params={"pageSize": 1} if provider is Provider.google else None,
            )
    except httpx.HTTPError:
        return "unverified"
    if response.status_code == 200:
        return "valid"
    if response.status_code in (401, 403):
        return "invalid"
    if (
        provider is Provider.google
        and response.status_code == 400
        and "API key not valid" in response.text
    ):
        return "invalid"
    return "unverified"
