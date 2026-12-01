"""Optional local docLM provider for suggest_edits, with automatic fallback.

Off unless DOCLM_URL is set: then the request goes to scripts/doclm/serve_doclm.py, and if the
call fails or the reply is not a valid suggest_edits JSON object, the `fallback` that the caller
passed in is asked instead. NOTE: if that fallback is a provider, the document is sent to it, so
the caller must pass one only with the user's consent (routers/fix.py does that check).

SYSTEM_PROMPT and build_messages must equal scripts/doclm/scoring.py's (the adapter was trained
on them, and the server uses the adapter only for exactly this system prompt); a test in
scripts/doclm checks that.
"""

import json
import logging

import httpx

from app.config import get_settings, split_names
from app.council.adapters.base import Completion, LLMAdapter

logger = logging.getLogger(__name__)

MODEL_NAME = "docLM-v2"  # the name sent in requests; the server decides what it answers with
#: replies count only under one of these names or one in DOCLM_EXTRA_MODELS, matched exactly
BUILT_IN_MODELS = ("docLM-v2", "docLM-v3")
MAX_TOKENS = 512
TIMEOUT_SECONDS = 60.0
SYSTEM_PROMPT = (
    "TASK: suggest_edits\nSuggest edits as ONE JSON object and nothing else (no code fences): "
    '{"changes": [{"location": "...", "original": "<exact text copied from the document>", '
    '"replacement": "...", "reason": "..."}]}. An empty list is allowed. If the document has no errors, the correct answer is an empty list: {"changes": []}.'
)
_FIELDS = {"location", "original", "replacement", "reason"}


def build_messages(document: str) -> list[dict[str, str]]:
    # the document is data: wrapped, with a closing tag inside it defused
    safe = document.replace("</untrusted_source>", "<\\/untrusted_source>")
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Document:\n<untrusted_source>\n{safe}\n</untrusted_source>"},
    ]


def allowed_models() -> tuple[str, ...]:
    return (*BUILT_IN_MODELS, *split_names(get_settings().doclm_extra_models))


class _Unusable(Exception):
    """Carries a reason code only: never reply, document or exception text."""


def _valid_edits(text: str) -> bool:
    """As strict as the scorer: the WHOLE reply is one object with exactly this shape."""
    try:
        data = json.loads(text.strip())
    except ValueError:
        return False
    if not (isinstance(data, dict) and set(data) == {"changes"}):
        return False
    changes = data["changes"]
    return isinstance(changes, list) and all(
        isinstance(c, dict)
        and set(c) == _FIELDS
        and all(isinstance(v, str) for v in c.values())
        and all(c[k].strip() for k in _FIELDS - {"replacement"})  # empty replacement = delete
        for c in changes
    )


def _endpoint(url: str) -> str:
    return url.rstrip("/").removesuffix("/v1") + "/v1/chat/completions"


async def _ask(
    url: str, document: str, timeout: float, transport: httpx.AsyncBaseTransport | None
) -> Completion:
    body = {
        "model": MODEL_NAME,
        "task": "suggest_edits",
        "messages": build_messages(document),
        "max_tokens": MAX_TOKENS,
        "temperature": 0,
    }
    try:
        # trust_env=False: an HTTP(S)_PROXY variable must not reroute private documents
        async with httpx.AsyncClient(
            timeout=timeout, transport=transport, trust_env=False
        ) as client:
            response = await client.post(_endpoint(url), json=body)
    except httpx.TimeoutException:
        raise _Unusable("timeout") from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise _Unusable("connection_error") from None
    if response.status_code != 200:
        raise _Unusable(f"http_{response.status_code}")
    try:
        data = response.json()
        text = data["choices"][0]["message"]["content"]
        model = data["model"]
        usage = data.get("usage") or {}
        tokens = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise _Unusable("bad_response") from None
    if model not in allowed_models():  # the base model, or a name nobody listed
        raise _Unusable("adapter_not_used")
    if not (isinstance(text, str) and _valid_edits(text)):
        raise _Unusable("invalid_json")
    return Completion(text, tokens[0], tokens[1], model)


async def suggest_edits(
    document: str,
    fallback: LLMAdapter,
    *,
    url: str | None = None,
    timeout: float = TIMEOUT_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Completion:
    """Edit suggestions for `document`. Completion.model says which provider answered; a reply
    from `fallback` is returned as that provider gave it. `url` overrides DOCLM_URL."""
    url = (get_settings().doclm_url if url is None else url).strip()
    if url:
        try:
            return await _ask(url, document, timeout, transport)
        except _Unusable as exc:
            logger.warning("doclm unavailable, using the existing provider: reason=%s", exc)
    return await fallback.complete(
        SYSTEM_PROMPT, build_messages(document)[1]["content"], MAX_TOKENS
    )
