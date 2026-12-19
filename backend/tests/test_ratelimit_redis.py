"""The shared limiter against a real Redis (skipped when redis-server is not installed)."""

import asyncio
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator

import pytest

import app.ratelimit as rl
from app.config import get_settings

REDIS_SERVER = shutil.which("redis-server") or "redis-server"
pytestmark = pytest.mark.skipif(shutil.which("redis-server") is None, reason="no redis-server")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def redis_url(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    port = _free_port()
    proc = subprocess.Popen(  # noqa: S603
        [REDIS_SERVER, "--port", str(port), "--save", "", "--appendonly", "no"],
        stdout=subprocess.DEVNULL,
    )
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.1).close()
            break
        except OSError:
            time.sleep(0.1)
    url = f"redis://127.0.0.1:{port}/0"
    monkeypatch.setattr(get_settings(), "redis_url", url)
    rl._redis = None
    yield url
    rl._redis = None
    proc.terminate()
    proc.wait()


async def test_two_replicas_share_one_count(redis_url: str) -> None:
    assert await rl.ahit("k", 2, 30) == 0
    rl._redis = None  # a second process connecting to the same Redis
    assert await rl.ahit("k", 2, 30) == 0
    wait = await rl.ahit("k", 2, 30)
    assert 1 <= wait <= 30
    assert await rl.ahit("other", 2, 30) == 0
    assert await rl.ahit("k", 0, 30) == 0  # limit 0 = off


async def test_window_expires(redis_url: str) -> None:
    assert await rl.ahit("e", 1, 1) == 0
    assert await rl.ahit("e", 1, 1) >= 1
    await asyncio.sleep(1.1)
    assert await rl.ahit("e", 1, 1) == 0


async def test_falls_back_to_process_memory_when_redis_is_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "redis_url", f"redis://127.0.0.1:{_free_port()}/0")
    rl._redis = None
    assert await rl.ahit("down", 1, 30) == 0
    assert await rl.ahit("down", 1, 30) >= 1  # still limited, by this process
    rl._redis = None
