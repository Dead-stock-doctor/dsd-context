from datetime import date

import httpx
import pytest
import respx

from app import facts, main
from dsd_common import clock
from dsd_common.clock import SimNow
from dsd_contracts import DayContext
from dsd_contracts import api as A

from .conftest import EVENTS, METEO, meteo

GOOD = meteo({"2027-01-01": (0.0, 29.0), "2027-01-02": (5.1, 31.0), "2027-01-03": (0.4, 36.2),
              "2027-01-05": (2.0, 38.0), "2027-01-26": (0.0, 28.0), "2027-01-27": (None, 30.0)})


@pytest.mark.parametrize(("mm", "temp", "weather"), [
    (0.0, 20.0, "clear"), (1.99, 34.9, "clear"), (2.0, 20.0, "rain"), (12.0, 40.0, "rain"), (0.0, 35.0, "hot"),
    (None, 30.0, None), (1.0, None, None),
])
def test_weather_thresholds(mm, temp, weather):
    assert facts.map_weather(mm, temp, rain_mm=2.0, hot_c=35.0) == weather


def test_events_exact_and_yearly(tmp_path):
    f = tmp_path / "e.json"
    f.write_text('[{"date": "2027-03-22", "event": "festival"}, {"date": "03-22", "event": "cricket_match"},'
                 ' {"event": "no date"}]', encoding="utf-8")
    events = facts.load_events(f)
    assert len(events) == 2
    assert [e["event"] for e in facts.events_on(date(2027, 3, 22), events)] == ["festival", "cricket_match"]
    assert [e["event"] for e in facts.events_on(date(2028, 3, 22), events)] == ["cricket_match"]
    assert facts.events_on(date(2027, 3, 23), events) == []


def test_broken_or_missing_events_file_means_no_events(tmp_path):
    assert facts.load_events(tmp_path / "missing.json") == []
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    assert facts.load_events(tmp_path / "bad.json") == []


def test_paydays():
    paydays = facts.parse_paydays("20, 5")
    assert paydays == [5, 20]
    assert facts.is_payday(date(2027, 2, 5), paydays) and not facts.is_payday(date(2027, 2, 6), paydays)


def test_the_shipped_events_file_is_valid():
    events = facts.load_events("data/events.json")
    assert events and all(e["event"] in facts.KNOWN_EVENTS for e in events)


async def test_health(api):
    assert (await api.get("/health")).json() == {"service": "context", "status": "ok"}


@respx.mock
async def test_pull_is_stored_and_mapped_to_sim_days(api):
    route = respx.get(METEO).mock(return_value=httpx.Response(200, json=GOOD))
    body = (await api.post("/context/refresh")).json()
    assert body == {"ok": True, "days": 5, "error": None}  # 2027-01-27 has no precipitation: not stored
    sent = route.calls[0].request.url.params
    assert (sent["latitude"], sent["longitude"], sent["timezone"]) == ("12.97", "77.59", "Asia/Kolkata")
    assert set(sent["daily"].split(",")) >= {"precipitation_sum", "temperature_2m_max"}
    assert "user-agent" in route.calls[0].request.headers

    days = {d: DayContext.model_validate((await api.get(f"/context/{d}")).json()) for d in (1, 2, 3, 5, 26)}
    assert [days[d].weather for d in (1, 2, 3, 5, 26)] == ["clear", "rain", "hot", "rain", "clear"]
    assert days[3].event == "cricket_match" and days[26].event == "festival" and days[1].event is None
    assert days[5].is_payday and not days[3].is_payday  # 2027-01-05 is the 5th
    assert all(c.hour == 8 for c in days.values())

    raw = A.ContextRecord.model_validate((await api.get("/context/2/raw")).json())
    assert raw.date == date(2027, 1, 2) and raw.raw["weather"]["precipitation_sum"] == 5.1
    assert raw.raw["paydays"] == [5, 20]
    assert (await api.get("/context/4")).status_code == 404  # no weather for 2027-01-04
    assert (await api.get("/context/27")).status_code == 404
    assert (await api.get("/context/0")).status_code == 422


@respx.mock
async def test_a_failed_pull_keeps_the_last_good_records(api):
    respx.get(METEO).mock(side_effect=[httpx.Response(200, json=GOOD), httpx.Response(503),
                                       httpx.ConnectError("offline"), httpx.Response(200, json={"error": True})])
    assert (await api.post("/context/refresh")).json()["ok"]
    for _ in range(3):
        body = (await api.post("/context/refresh")).json()
        assert body["ok"] is False and body["days"] == 5 and body["error"]
    assert (await api.get("/context/2")).json()["weather"] == "rain"


@respx.mock
async def test_a_newer_pull_overwrites_weather_and_events_follow_the_file(api):
    respx.get(METEO).mock(side_effect=[httpx.Response(200, json=GOOD),
                                       httpx.Response(200, json=meteo({"2027-01-02": (0.0, 36.0)}))])
    await api.post("/context/refresh")
    EVENTS.write_text('[{"date": "2027-01-02", "event": "festival"}]', encoding="utf-8")
    await api.post("/context/refresh")
    ctx = (await api.get("/context/2")).json()
    assert (ctx["weather"], ctx["event"]) == ("hot", "festival")
    assert (await api.get("/context/3")).json()["event"] is None  # the cricket match left the file


@respx.mock
async def test_hour_follows_the_simulated_clock(api):
    respx.get(METEO).mock(return_value=httpx.Response(200, json=GOOD))
    await api.post("/context/refresh")
    await clock.set_now(SimNow(2, 15))
    assert (await api.get("/context/2")).json()["hour"] == 15
    assert (await api.get("/context/3")).json()["hour"] == 8


async def test_start_date_is_stored_once_when_not_configured(api, monkeypatch):
    monkeypatch.setattr(main.settings, "context_start_date", "")
    first = await main.start_date()
    monkeypatch.setattr(main, "_now", lambda: main.datetime(2030, 6, 1, tzinfo=main.UTC))
    assert await main.start_date() == first  # a restart a year later keeps the same mapping
    assert await main.date_of(3) == first + main.timedelta(days=2)
