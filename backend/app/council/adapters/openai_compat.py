"""Any OpenAI-compatible Chat Completions endpoint (Groq, NVIDIA NIM, Ollama, vLLM, ...).

Same policy as the OpenAI adapter: one SDK retry with backoff, a time limit per attempt (the
seat's own, else 300 s for a local server and 110 s for any other), errors reduced
to the HTTP status (no provider body, no chained exception), a refusal or a reply without usage
is a failure. The HTTP client is the SSRF-guarded one from `netguard`.
"""

import ipaddress
from urllib.parse import urlsplit

import httpx
import openai

from app.council import netguard
from app.council.adapters.base import SENT_REQUESTS, Completion, ProviderError, ProviderTimeout
from app.council.prices import Price
from app.council.seats import SeatConfig

NO_KEY = "not-needed"  # the SDK insists on a non-empty key; keyless servers ignore it

CLOUD_TIMEOUT_SECONDS = 110
#: a model on your own machine may need minutes, and its calls wait for each other
LOCAL_TIMEOUT_SECONDS = 300
_LOCAL_NAMES = ("localhost", "host.docker.internal")


def is_local_url(url: str) -> bool:
    """localhost, the Docker host, or a loopback or private address. Other names, such as a
    machine on your network, are not looked up and count as not local."""
    host = (urlsplit(url.strip()).hostname or "").lower()
    if host in _LOCAL_NAMES:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private


async def _count_request(_: httpx.Request) -> None:
    if (sent := SENT_REQUESTS.get()) is not None:
        sent[0] += 1


class OpenAICompatAdapter:
    accepts_sampling = True

    def __init__(
        self,
        seat: SeatConfig,
        *,
        allow_local: bool,
        preset_hosts: frozenset[str] = frozenset(),
        resolver: netguard.Resolver = netguard.system_resolver,
        local_server: bool = False,
    ) -> None:
        #: the seat is the local model server (DOCLM_URL), which serves one model whatever
        #: name is asked for and accepts a repetition_penalty
        self.local_server = local_server
        self.model_key = (
            "local-model-server" if local_server else f"{seat.base_url.rstrip('/')}|{seat.model}"
        )
        self.name = seat.seat_id
        self.model = seat.model
        self.price = Price(seat.price_in, seat.price_out)
        self.token_cap = seat.token_cap
        local = local_server or is_local_url(seat.base_url)
        self.timeout_seconds = seat.timeout_seconds or (
            LOCAL_TIMEOUT_SECONDS if local else CLOUD_TIMEOUT_SECONDS
        )
        http_client = netguard.guarded_client(
            allow_local=allow_local,
            preset_hosts=preset_hosts,
            resolver=resolver,
            timeout=float(self.timeout_seconds),
        )
        http_client.event_hooks = {"request": [_count_request]}  # observes only
        self._client = openai.AsyncOpenAI(
            api_key=seat.api_key or NO_KEY,
            base_url=seat.base_url,
            max_retries=1,
            timeout=float(self.timeout_seconds),
            http_client=http_client,
        )

    async def complete(
        self, system: str, user: str, max_tokens: int, sampling: dict | None = None
    ) -> Completion:
        options = dict(sampling or {})
        penalty = options.pop("repetition_penalty", None)
        # not part of the OpenAI API: other providers may reject it, so it goes only to ours
        if penalty is not None and self.local_server:
            options["extra_body"] = {"repetition_penalty": penalty}
        try:
            response = await self._client.chat.completions.create(
                model=self.model,
                max_tokens=max_tokens,  # the portable spelling; compat servers reject newer ones
                **options,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
        # `from None`: SDK errors carry request details, which include the Authorization header.
        except openai.APIStatusError as exc:
            raise ProviderError(self.name, exc.status_code) from None
        except openai.APITimeoutError:
            raise ProviderTimeout(self.name, None) from None
        except openai.OpenAIError:  # connection, SSRF refusal, malformed reply
            raise ProviderError(self.name, None) from None
        choice = response.choices[0] if response.choices else None
        if (
            choice is None
            or getattr(choice.message, "refusal", None)
            or choice.finish_reason == "content_filter"
        ):
            raise ProviderError(self.name, None, "refused")
        usage = response.usage
        if usage is None or usage.prompt_tokens is None or usage.completion_tokens is None:
            raise ProviderError(self.name, None, "no usage reported")  # cannot account the cost
        return Completion(
            choice.message.content or "",
            usage.prompt_tokens,
            usage.completion_tokens,
            response.model or self.model,
        )
