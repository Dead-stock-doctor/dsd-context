"""Tables of the `context` schema: the sim-day anchor, one record per real date (JSONB) and a log of weather pulls."""
from datetime import date, datetime

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from dsd_common.db import create_tables, get_engine, session_factory

from .settings import settings

SCHEMA = "context"
Json = JSON().with_variant(JSONB(), "postgresql")

engine = get_engine(settings.database_url, schema=SCHEMA)
Session = session_factory(engine)


class Base(DeclarativeBase):
    pass


class Anchor(Base):
    """key "start_date": the real date of sim day 1."""
    __tablename__ = "anchor"
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[str]


class DayRecord(Base):
    """What is known about one real date. Weather is only ever overwritten by a successful pull."""
    __tablename__ = "day_record"
    day: Mapped[date] = mapped_column(primary_key=True)
    weather: Mapped[str]
    event: Mapped[str | None]
    is_payday: Mapped[bool]
    raw: Mapped[dict] = mapped_column(Json)  # {"weather": {...Open-Meteo daily...}, "events": [...], "paydays": [...]}
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Pull(Base):
    """Every weather pull, good or not; `raw` keeps the whole Open-Meteo answer of a good one."""
    __tablename__ = "pull"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ok: Mapped[bool]
    error: Mapped[str | None]
    raw: Mapped[dict | None] = mapped_column(Json)


async def init() -> None:
    await create_tables(engine, Base.metadata, schema=SCHEMA)


async def reset() -> None:
    """Drop and recreate every table (tests)."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await init()
