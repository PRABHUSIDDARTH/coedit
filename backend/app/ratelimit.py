"""Sliding-window limiter for login, registration, Fix and Ask.

Without REDIS_URL, state lives in this process only: it resets on restart and is not shared
between API replicas (run more than one and each enforces its own count). That is fine for one
container. With REDIS_URL set, every replica shares one count (a sorted set per key, updated by
one Lua script, so concurrent replicas cannot both take the last slot). If Redis is unreachable
the limiter falls back to this process's memory and logs once per outage: a Redis outage must
not lock everyone out of login, and the per-process limit still applies.

Every attempt counts, successful or not, per client IP and per (scope, email). Limits come from
`RATE_LIMIT_*` settings; a max of 0 turns that limit off.
"""

import ipaddress
import logging
import math
import time
import uuid
from collections import deque

from fastapi import HTTPException, Request, status
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import get_settings
from app.observability import RATELIMIT_FALLBACKS

_MAX_KEYS = 50_000  # hard cap on tracked keys; expired ones are swept first


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}

    def clear(self) -> None:
        self._hits.clear()

    def _sweep(self, now: float, window: float) -> None:
        for key in [k for k, q in self._hits.items() if not q or q[-1] <= now - window]:
            del self._hits[key]

    def hit(self, key: str, limit: int, window: float, now: float | None = None) -> int:
        """Record an attempt. Returns 0 if allowed, else the seconds until it would be allowed."""
        if limit <= 0:
            return 0
        now = time.monotonic() if now is None else now
        queue = self._hits.get(key)
        if queue is None:
            if len(self._hits) >= _MAX_KEYS:
                self._sweep(now, window)
            queue = self._hits[key] = deque()
        while queue and queue[0] <= now - window:
            queue.popleft()
        if len(queue) >= limit:
            return max(1, math.ceil(queue[0] + window - now))
        queue.append(now)
        return 0


limiter = SlidingWindowLimiter()
logger = logging.getLogger(__name__)

# KEYS[1]=key; ARGV: now_ms, window_ms, limit, member. Returns 0 if allowed, else ms until allowed.
_LUA = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, ARGV[1] - ARGV[2])
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[3]) then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  return math.max(1, oldest[2] + ARGV[2] - ARGV[1])
end
redis.call('ZADD', KEYS[1], ARGV[1], ARGV[4])
redis.call('PEXPIRE', KEYS[1], ARGV[2])
return 0
"""

_redis: Redis | None = None
_redis_url: str | None = None
_redis_down = False


def _client() -> Redis | None:
    global _redis, _redis_url
    url = get_settings().redis_url
    if not url:
        return None
    if _redis is None or _redis_url != url:
        _redis = Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)
        _redis_url = url
    return _redis


async def ahit(key: str, limit: int, window: float) -> int:
    """Record an attempt: 0 if allowed, else seconds to wait. Shared across replicas when
    REDIS_URL is set; otherwise (or while Redis is down) this process's own count."""
    global _redis_down
    if limit <= 0:
        return 0
    client = _client()
    if client is not None:
        try:
            now_ms = int(time.time() * 1000)
            wait_ms = await client.eval(  # type: ignore[misc]
                _LUA, 1, f"coedit:rl:{key}", now_ms, int(window * 1000), limit, uuid.uuid4().hex
            )
            if _redis_down:
                logger.info("rate limiter: Redis is back")
                _redis_down = False
            return math.ceil(int(wait_ms) / 1000) if int(wait_ms) else 0
        except (RedisError, OSError):
            RATELIMIT_FALLBACKS.inc()
            if not _redis_down:
                logger.error("rate limiter: Redis unreachable, using per-process limits")
                _redis_down = True
    return limiter.hit(key, limit, window)


def _parse_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(value.strip())
    except ValueError:
        return None


def client_ip(request: Request) -> str:
    """The socket peer, unless that peer is a configured trusted proxy (RATE_LIMIT_TRUSTED_PROXIES):
    then the last X-Forwarded-For entry (the address that proxy saw), if it is a valid IP.

    From any other peer the header is ignored, so a client cannot choose its own bucket. Caveat for the
    bundled web proxy: Next sets X-Forwarded-For to the client's address only when the client sent none
    and passes a client-supplied value through unchanged, so with :5173 exposed directly a client can
    still pick its bucket. The per-email limit is unaffected. Put a reverse proxy that overwrites the
    header in front of the web port if the per-IP limit has to hold against a determined client.
    """
    peer = request.client.host if request.client else "unknown"
    networks = get_settings().trusted_proxy_networks
    peer_ip = _parse_ip(peer)
    if networks and peer_ip is not None and any(peer_ip in net for net in networks):
        last = request.headers.get("x-forwarded-for", "").split(",")[-1]
        forwarded = _parse_ip(last)
        if forwarded is not None:
            return str(forwarded)
    return peer


async def enforce(request: Request, scope: str, email: str) -> None:
    """Raise 429 with Retry-After if this IP or this email is over its limit. Call before hashing.
    An address over its limit is refused before the email is looked at: it can neither use up
    that email's attempts nor make the limiter remember ever more emails."""
    s = get_settings()
    window = float(s.rate_limit_window_seconds)
    ip_max = s.rate_limit_ip_max
    if scope == "register" and s.rate_limit_register_ip_max is not None:
        ip_max = s.rate_limit_register_ip_max
    wait = await ahit(f"{scope}:ip:{client_ip(request)}", ip_max, window) or await ahit(
        f"{scope}:email:{email.strip().lower()}", s.rate_limit_email_max, window
    )
    if wait:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many attempts. Try again later.",
            headers={"Retry-After": str(wait)},
        )


async def enforce_ip(request: Request, scope: str) -> None:
    """The per-address half of `enforce`, for public routes with no email to key on (a mailed
    token is the credential): 429 with Retry-After when this address is over its limit."""
    s = get_settings()
    wait = await ahit(
        f"{scope}:ip:{client_ip(request)}", s.rate_limit_ip_max, float(s.rate_limit_window_seconds)
    )
    if wait:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many attempts. Try again later.",
            headers={"Retry-After": str(wait)},
        )
