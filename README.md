<!-- repo-header -->
# dsd-context

Part of Dead Stock Doctor: the whole system, its docs and how to run it are in [dead-stock-doctor/dsd-platform](https://github.com/dead-stock-doctor/dsd-platform).

**In short:**

- Live context for pricing: real weather, local events and paydays (`live` profile).
- domain-mcp reads it when `CONTEXT_SOURCE=live`; otherwise the simulator's own context is used.
- Refreshes on a timer and stores the latest facts, which domain-mcp reads.
- Optional: the demo runs fully without it.
- Owner: team-data.

- **Owner:** Dev Tank (A), team `@dead-stock-doctor/team-data`
- **Port:** 8003
- **Image:** `ghcr.io/dead-stock-doctor/dsd-context:<git sha>` (and `:main`)

## Endpoints

- `POST /context/refresh`
- `GET /context/{sim_day}`
- `GET /context/{sim_day}/raw`
- `GET /health`

## Run

```sh
docker build -t dsd-context . && docker run --env-file .env -p 8003:8003 dsd-context
# or the whole system: see dsd-platform (make clone-all && make up)
```

## Test

```sh
uv sync
uv run ruff check .
uv run pytest -q
```

The database tests need Postgres with pgvector: set `DATABASE_URL` and `TEST_DATABASE_URL` to `postgresql+asyncpg://dsd:dsd@localhost:5432/dsd` (CI starts `pgvector/pgvector:pg16`); without them they skip or use SQLite.

<!-- /repo-header -->

# context

What the real world says about a day, in the simulator's vocabulary: real weather from
[Open-Meteo](https://open-meteo.com/) (free, no key), a local events file and a payday calendar (D62).

- **Owner:** A
- **Port:** 8003 (compose profile `live`)

| Endpoint | Notes |
|---|---|
| `GET /context/{sim_day}` | `DayContext`; 404 when that date has no weather stored |
| `GET /context/{sim_day}/raw` | `ContextRecord`: the stored JSONB (Open-Meteo daily values, events, paydays) and when it was pulled |
| `POST /context/refresh` | pull now; also runs once at startup and every `CONTEXT_REFRESH_SECONDS` (3600) |

**Sim day ↔ date.** Sim day N is `start_date + (N - 1)` days. `start_date` is `CONTEXT_START_DATE`, else the store's
local date (`STORE_TZ`) when the service first started, kept in `context.anchor`.

**Weather.** Daily precipitation ≥ `CONTEXT_RAIN_MM` (2.0 mm) → `rain`; else daily maximum ≥ `CONTEXT_HOT_C` (35 °C)
→ `hot`; else `clear`. Each pull covers the last 7 and the next 16 days. A failed pull keeps the last good records.

**Events** come from `CONTEXT_EVENTS_FILE` (default `data/events.json`): `[{date: "YYYY-MM-DD" | "MM-DD", event, name}]`,
where `MM-DD` repeats yearly; use the simulator's names `festival` and `cricket_match`. **Paydays** are the days of the
month in `CONTEXT_PAYDAYS` (5, 20). The file and paydays are re-read at every pull.

Only `STORE_LAT`, `STORE_LON` and `STORE_TZ` are sent to Open-Meteo, with a generic User-Agent.

```bash
CONTEXT_SOURCE=live docker compose --profile live up -d --build context domain_mcp
curl -s -X POST localhost:8003/context/refresh; curl -s localhost:8003/context/1
```

domain_mcp reads it only when `CONTEXT_SOURCE=live`; by default the simulator answers, so experiments stay
reproducible. Real weather does not change the simulated shoppers.

Test: `uv run pytest` (SQLite, fakeredis, Open-Meteo mocked with respx; `TEST_DATABASE_URL` runs them on Postgres).
