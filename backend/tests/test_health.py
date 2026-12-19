from httpx import AsyncClient


async def test_health(client: AsyncClient) -> None:
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_liveness_needs_no_database(client: AsyncClient) -> None:
    resp = await client.get("/api/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_pool_settings_reach_the_engine() -> None:
    from app.config import get_settings
    from app.db import engine

    s = get_settings()
    assert engine.pool.size() == s.db_pool_size  # type: ignore[attr-defined]
    assert engine.pool._max_overflow == s.db_max_overflow  # type: ignore[attr-defined]
