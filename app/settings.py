"""Settings for the context service, read from the environment (see .env.example)."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "dev"
    log_level: str = "INFO"
    database_url: str = "postgresql+asyncpg://dsd:dsd@db:5432/dsd"
    redis_url: str = "redis://redis:6379/0"

    # Where the store is. Open-Meteo only ever receives these coordinates.
    store_lat: float = 12.97
    store_lon: float = 77.59
    store_tz: str = "Asia/Kolkata"  # dates are local to the store
    open_meteo_url: str = "https://api.open-meteo.com/v1/forecast"
    context_past_days: int = 7  # Open-Meteo allows up to 92
    context_forecast_days: int = 16  # Open-Meteo allows up to 16
    context_refresh_seconds: int = 3600  # 0: pull only on POST /context/refresh (tests)

    # Sim day 1 is this date (YYYY-MM-DD). Empty: the store's local date when the service first started,
    # stored in context.anchor so later restarts keep the same mapping.
    context_start_date: str = ""

    # Weather thresholds (D62): rain wins over hot.
    context_rain_mm: float = 2.0  # daily precipitation at or above this is "rain"
    context_hot_c: float = 35.0  # else a daily maximum at or above this is "hot"; else "clear"

    context_events_file: str = "data/events.json"
    context_paydays: str = "5,20"  # days of the month, like the simulator


settings = Settings()
