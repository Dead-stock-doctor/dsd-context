"""context (A, :8003): what the real world says about a day, in the simulator's vocabulary (D62).

Once at startup and then every CONTEXT_REFRESH_SECONDS it pulls Open-Meteo's daily forecast (and the last few days)
for STORE_LAT/STORE_LON, reads the local events file and the payday calendar, and stores one JSONB record per real
date in the `context` schema. Sim day N is the real date start_date + (N - 1) days.

If a pull fails, the records of the last good one stay. domain_mcp reads `GET /context/{sim_day}` only when
CONTEXT_SOURCE=live; by default it asks the simulator, so experiments stay reproducible.
"""
import asyncio
import contextlib
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, HTTPException, Path
from sqlalchemy import select

from dsd_common import clock
from dsd_common.clock import OPEN_HOUR
from dsd_common.log import get_logger
from dsd_common.metrics import instrument
from dsd_common.redis_client import close_redis, init_redis
from dsd_contracts import DayContext
from dsd_contracts import api as A

from . import facts, store
from .settings import settings
from .store import Anchor, DayRecord, Pull, Session

SERVICE = "context"
DAILY = "weather_code,temperature_2m_max,precipitation_sum"
log = get_logger(SERVICE, settings.log_level)
# Only coordinates leave the machine, with a generic User-Agent.
http = httpx.AsyncClient(timeout=15, headers={"User-Agent": "dsd-context/0.1"})
_refresh_lock = asyncio.Lock()

Day = Annotated[int, Path(ge=1)]


def _now() -> datetime:
    """Wall clock: when a pull happened and today's real date. Business time stays on the simulated clock."""
    return datetime.now(UTC)


async def start_date() -> date:
    """The real date of sim day 1: CONTEXT_START_DATE, else the one stored at first start, else today (stored)."""
    if settings.context_start_date:
        return date.fromisoformat(settings.context_start_date)
    async with Session.begin() as s:
        row = await s.get(Anchor, "start_date")
        if row is None:
            row = Anchor(key="start_date", value=_now().astimezone(ZoneInfo(settings.store_tz)).date().isoformat())
            s.add(row)
        return date.fromisoformat(row.value)


async def date_of(sim_day: int) -> date:
    return await start_date() + timedelta(days=sim_day - 1)


async def fetch_weather() -> dict:
    params = {"latitude": settings.store_lat, "longitude": settings.store_lon, "daily": DAILY,
              "timezone": settings.store_tz, "past_days": settings.context_past_days,
              "forecast_days": settings.context_forecast_days}
    response = await http.get(settings.open_meteo_url, params=params)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or "daily" not in payload:
        raise ValueError("answer has no daily block")
    return payload


def _facts(day: date, events: list[dict], paydays: list[int]) -> tuple[str | None, bool, list[dict]]:
    todays = facts.events_on(day, events)
    return (todays[0]["event"] if todays else None), facts.is_payday(day, paydays), todays


async def refresh() -> A.ContextRefresh:
    """Pull the weather, then (good pull or not) re-apply the events file and the paydays to every record."""
    async with _refresh_lock:
        at, error, payload = _now(), None, None
        try:
            payload = await fetch_weather()
        except (httpx.HTTPError, ValueError) as exc:
            error = f"{type(exc).__name__}: {exc}"[:500]
            log.warning("weather pull failed, keeping the last good records", extra={"error": error})
        events = facts.load_events(settings.context_events_file)
        paydays = facts.parse_paydays(settings.context_paydays)
        async with Session.begin() as s:
            s.add(Pull(at=at, ok=error is None, error=error, raw=payload))
            if payload is not None:
                for day, values in facts.daily_rows(payload).items():
                    weather = facts.map_weather(values.get("precipitation_sum"), values.get("temperature_2m_max"),
                                                settings.context_rain_mm, settings.context_hot_c)
                    if weather is None:
                        continue  # keep whatever an earlier pull said about this date
                    await s.merge(DayRecord(day=day, weather=weather, event=None, is_payday=False,
                                            raw={"weather": values}, fetched_at=at))
                await s.flush()
            records = (await s.scalars(select(DayRecord))).all()
            for rec in records:
                rec.event, rec.is_payday, todays = _facts(rec.day, events, paydays)
                rec.raw = {**rec.raw, "events": todays, "paydays": paydays}
        log.info("context refreshed", extra={"ok": error is None, "days": len(records)})
        return A.ContextRefresh(ok=error is None, days=len(records), error=error)


async def _every(seconds: int) -> None:
    while True:
        try:
            await refresh()
        except Exception:  # the schedule must survive a database hiccup
            log.exception("refresh failed")
        await asyncio.sleep(seconds)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_redis(settings.redis_url)
    await store.init()
    await start_date()
    task = asyncio.create_task(_every(settings.context_refresh_seconds)) if settings.context_refresh_seconds else None
    yield
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    await http.aclose()
    await close_redis()
    await store.engine.dispose()


app = FastAPI(title=SERVICE, description="Real weather, local events and paydays per sim day", lifespan=lifespan)
instrument(app)


@app.get("/health")
async def health() -> dict:
    return {"service": SERVICE, "status": "ok"}


async def _record(sim_day: int) -> A.ContextRecord:
    day = await date_of(sim_day)
    async with Session() as s:
        rec = await s.get(DayRecord, day)
    if rec is None:
        raise HTTPException(404, f"no weather stored for {day.isoformat()} (sim day {sim_day})")
    return A.ContextRecord(sim_day=sim_day, date=rec.day, weather=rec.weather, event=rec.event,
                           is_payday=rec.is_payday, raw=rec.raw, fetched_at=rec.fetched_at)


async def _hour(sim_day: int) -> int:
    """Like the simulator: the current hour on the current sim day, else opening time."""
    try:
        now = await clock.get_now()
    except Exception:  # no clock (Redis down): the context still answers
        return OPEN_HOUR
    return min(now.hour, 23) if now.day == sim_day else OPEN_HOUR


@app.get("/context/{sim_day}", response_model=DayContext)
async def day_context(sim_day: Day):
    rec = await _record(sim_day)
    return DayContext(sim_day=sim_day, hour=await _hour(sim_day), weather=rec.weather, event=rec.event,
                      is_payday=rec.is_payday)


@app.get("/context/{sim_day}/raw", response_model=A.ContextRecord)
async def raw_record(sim_day: Day):
    return await _record(sim_day)


@app.post("/context/refresh", response_model=A.ContextRefresh)
async def refresh_now():
    return await refresh()
