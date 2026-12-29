"""Turn the outside world into the simulator's vocabulary: weather clear|rain|hot, an event name, a payday flag.

Weather (D62), from Open-Meteo's daily values for the store's local date:
    precipitation_sum >= CONTEXT_RAIN_MM (2.0 mm)       -> "rain"   (rain wins: people order in)
    else temperature_2m_max >= CONTEXT_HOT_C (35.0 °C)  -> "hot"
    else                                                -> "clear"
A day without both values maps to nothing and is not stored.

Events come from a local JSON file: [{"date": "2027-01-14" | "01-26", "event": "festival", "name": "..."}].
"MM-DD" repeats every year. Use the simulator's names (festival, cricket_match) so lessons keep matching.
Paydays are days of the month (CONTEXT_PAYDAYS, default 5 and 20).
"""
import json
import logging
from datetime import date
from pathlib import Path
from typing import Literal

log = logging.getLogger("context")

Weather = Literal["clear", "rain", "hot"]
KNOWN_EVENTS = {"festival", "cricket_match"}


def map_weather(precipitation_mm: float | None, max_temp_c: float | None, rain_mm: float,
                hot_c: float) -> Weather | None:
    if precipitation_mm is None or max_temp_c is None:
        return None
    if precipitation_mm >= rain_mm:
        return "rain"
    if max_temp_c >= hot_c:
        return "hot"
    return "clear"


def daily_rows(payload: dict) -> dict[date, dict]:
    """Open-Meteo's column-wise `daily` block -> {date: {variable: value}}."""
    daily = payload.get("daily") or {}
    times = daily.get("time") or []
    rows: dict[date, dict] = {}
    for i, day in enumerate(times):
        rows[date.fromisoformat(day)] = {k: v[i] for k, v in daily.items() if k != "time" and i < len(v)}
    return rows


def load_events(path: str | Path) -> list[dict]:
    """The events file; a missing or broken file means no events (logged), never a crash."""
    p = Path(path)
    if not p.exists():
        log.warning("events file %s not found: no events", p)
        return []
    try:
        items = json.loads(p.read_text(encoding="utf-8"))
        events = [e for e in items if isinstance(e, dict) and e.get("date") and e.get("event")]
    except (OSError, ValueError, TypeError) as exc:
        log.warning("events file %s unreadable (%s): no events", p, exc)
        return []
    for e in events:
        if e["event"] not in KNOWN_EVENTS:
            log.warning("event %r is not one the simulator knows; lessons may not match it", e["event"])
    return events


def events_on(day: date, events: list[dict]) -> list[dict]:
    """Exact dates first, then yearly MM-DD ones."""
    exact = [e for e in events if e["date"] == day.isoformat()]
    yearly = [e for e in events if e["date"] == day.strftime("%m-%d")]
    return exact + yearly


def parse_paydays(text: str) -> list[int]:
    return sorted({int(x) for x in text.replace(" ", "").split(",") if x})


def is_payday(day: date, paydays: list[int]) -> bool:
    return day.day in paydays
