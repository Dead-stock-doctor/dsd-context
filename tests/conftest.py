"""SQLite, fakeredis and a mocked Open-Meteo. TEST_DATABASE_URL runs the same tests on Postgres (it is emptied)."""
import os
import tempfile
from pathlib import Path

_tmp = Path(tempfile.mkdtemp())
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{(_tmp / 't.db').as_posix()}"
os.environ["CONTEXT_REFRESH_SECONDS"] = "0"
os.environ["CONTEXT_START_DATE"] = "2027-01-01"
os.environ["CONTEXT_EVENTS_FILE"] = (_tmp / "events.json").as_posix()

import httpx  # noqa: E402
import pytest  # noqa: E402
from fakeredis import FakeAsyncRedis  # noqa: E402

from app import main, store  # noqa: E402
from dsd_common import redis_client  # noqa: E402

EVENTS = _tmp / "events.json"
METEO = "https://api.open-meteo.com/v1/forecast"


def meteo(days: dict[str, tuple[float | None, float | None]]) -> dict:
    """Open-Meteo's daily block for {date: (precipitation_sum, temperature_2m_max)}."""
    return {"latitude": 12.97, "longitude": 77.59, "timezone": "Asia/Kolkata",
            "daily_units": {"time": "iso8601", "precipitation_sum": "mm", "temperature_2m_max": "°C"},
            "daily": {"time": list(days), "weather_code": [3] * len(days),
                      "precipitation_sum": [p for p, _ in days.values()],
                      "temperature_2m_max": [t for _, t in days.values()]}}


@pytest.fixture
async def redis():
    r = FakeAsyncRedis(decode_responses=True)
    redis_client.set_redis(r)
    yield r
    redis_client.set_redis(None)
    await r.aclose()


@pytest.fixture
async def api(redis, monkeypatch):
    EVENTS.write_text('[{"date": "2027-01-03", "event": "cricket_match"}, {"date": "01-26", "event": "festival"}]',
                      encoding="utf-8")
    monkeypatch.setattr(main, "http", httpx.AsyncClient())  # a fresh client per test, for respx
    await store.reset()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(main.app), base_url="http://context") as c:
        yield c
    await store.engine.dispose()
