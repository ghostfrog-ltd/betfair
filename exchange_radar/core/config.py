"""Configuration loading for Exchange Radar.

Settings are loaded from environment variables and `.env`. Secrets are kept out
of logs and represented as Pydantic secret values where possible.
"""

from __future__ import annotations

import os
from urllib.parse import quote

from dotenv import load_dotenv
from pydantic import BaseModel, SecretStr


DEFAULT_PROJECT_DB = "exchange_radar"


class Settings(BaseModel):
    """Application-level settings."""

    database_url: str
    project_database: str
    api_host: str = "127.0.0.1"
    api_port: int = 8000


class BetfairSettings(BaseModel):
    """Betfair provider settings.

    Live app-key mode is intentionally blocked unless the environment explicitly
    opts in with `BETFAIR_ALLOW_LIVE=true`.
    """

    username: str
    password: SecretStr
    app_key: SecretStr
    app_key_mode: str
    market_window_hours: int
    max_markets: int
    market_book_batch_size: int
    collection_interval_seconds: int


class SlackSettings(BaseModel):
    """Slack webhook settings for human-facing notifications."""

    enabled: bool
    webhook_url: SecretStr
    alert_channel: str = ""
    status_channel: str = ""


class AlertSettings(BaseModel):
    """Settings for which detector signals may create human-facing alerts."""

    enabled_types: set[str]


class DetectionSettings(BaseModel):
    """Thresholds for the first deterministic movement detector."""

    lookback_minutes: int
    active_snapshot_minutes: int
    min_snapshots: int
    min_seconds_to_start: int
    max_seconds_to_start: int
    min_odds: float
    max_odds: float
    min_liquidity: float
    max_spread: float
    steam_move_fraction: float
    drift_move_fraction: float
    volume_spike_delta: float
    alert_dedupe_minutes: int
    fake_stake: float


class RiskSettings(BaseModel):
    """Risk envelope for paper trading and future live execution."""

    currency: str
    starting_bankroll: float
    max_active_slots: int
    max_slot_exposure: float
    max_total_exposure: float


class NotificationSettings(BaseModel):
    """Cadence settings for Slack operational summaries."""

    timezone: str
    health_interval_minutes: int
    daily_summary_hour: int


class FitnessSettings(BaseModel):
    """Thresholds for deterministic strategy fitness scoring."""

    min_sample_size: int
    approval_score_threshold: float
    max_drawdown_fraction: float


def _derive_database_url(project_database: str) -> str:
    """Build a PostgreSQL URL from discrete `.env` values."""

    host = os.environ["POSTGRES_HOST"]
    port = os.environ.get("POSTGRES_PORT", "5432")
    user = quote(os.environ["POSTGRES_USER"], safe="")
    password = quote(os.environ["POSTGRES_PASSWORD"], safe="")
    return f"postgresql://{user}:{password}@{host}:{port}/{project_database}"


def load_settings() -> Settings:
    """Load application settings from environment and `.env`."""

    load_dotenv()
    project_database = os.environ.get("EXCHANGE_RADAR_DB", DEFAULT_PROJECT_DB)
    database_url = os.environ.get("EXCHANGE_RADAR_DATABASE_URL")

    if not database_url:
        database_url = _derive_database_url(project_database)

    return Settings(
        database_url=database_url,
        project_database=project_database,
        api_host=os.environ.get("API_HOST", "127.0.0.1"),
        api_port=int(os.environ.get("API_PORT", "8000")),
    )


def load_betfair_settings() -> BetfairSettings:
    """Load Betfair settings and enforce the delayed-key default."""

    load_dotenv()
    mode = os.environ.get("BETFAIR_APP_KEY_MODE", "delayed").lower()
    if mode not in {"delayed", "live"}:
        raise RuntimeError("BETFAIR_APP_KEY_MODE must be 'delayed' or 'live'")

    if mode == "live" and os.environ.get("BETFAIR_ALLOW_LIVE") != "true":
        raise RuntimeError("Live Betfair key use requires BETFAIR_ALLOW_LIVE=true")

    key_name = "BETFAIR_APP_KEY_LIVE" if mode == "live" else "BETFAIR_APP_KEY_DELAYED"
    required = ["BETFAIR_USERNAME", "BETFAIR_PASSWORD", key_name]
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise RuntimeError(f"Missing Betfair environment variables: {', '.join(missing)}")

    return BetfairSettings(
        username=os.environ["BETFAIR_USERNAME"],
        password=SecretStr(os.environ["BETFAIR_PASSWORD"]),
        app_key=SecretStr(os.environ[key_name]),
        app_key_mode=mode,
        market_window_hours=int(os.environ.get("BETFAIR_MARKET_WINDOW_HOURS", "12")),
        max_markets=int(os.environ.get("BETFAIR_MAX_MARKETS", "100")),
        market_book_batch_size=int(os.environ.get("BETFAIR_MARKET_BOOK_BATCH_SIZE", "5")),
        collection_interval_seconds=int(
            os.environ.get("BETFAIR_COLLECTION_INTERVAL_SECONDS", "60")
        ),
    )


def load_slack_settings() -> SlackSettings:
    """Load Slack settings from `.env` without exposing the webhook URL."""

    load_dotenv()
    webhook_url = os.environ.get("SLACK_WEBHOOK_URL")
    if not webhook_url:
        raise RuntimeError("Missing Slack environment variable: SLACK_WEBHOOK_URL")

    return SlackSettings(
        enabled=os.environ.get("SLACK_ENABLED", "true").lower() == "true",
        webhook_url=SecretStr(webhook_url),
        alert_channel=os.environ.get("SLACK_ALERT_CHANNEL", ""),
        status_channel=os.environ.get("SLACK_STATUS_CHANNEL", ""),
    )


def load_alert_settings() -> AlertSettings:
    """Load the alert types allowed to create Slack alerts and paper trades."""

    load_dotenv()
    raw_types = os.environ.get("ALERT_ENABLED_TYPES", "")
    enabled_types = {
        item.strip().upper()
        for item in raw_types.split(",")
        if item.strip()
    }
    return AlertSettings(enabled_types=enabled_types)


def load_detection_settings() -> DetectionSettings:
    """Load detector thresholds from environment with conservative defaults."""

    load_dotenv()
    return DetectionSettings(
        lookback_minutes=int(os.environ.get("DETECTION_LOOKBACK_MINUTES", "30")),
        active_snapshot_minutes=int(os.environ.get("DETECTION_ACTIVE_SNAPSHOT_MINUTES", "5")),
        min_snapshots=int(os.environ.get("DETECTION_MIN_SNAPSHOTS", "2")),
        min_seconds_to_start=int(os.environ.get("DETECTION_MIN_SECONDS_TO_START", "0")),
        max_seconds_to_start=int(os.environ.get("DETECTION_MAX_SECONDS_TO_START", "3600")),
        min_odds=float(os.environ.get("DETECTION_MIN_ODDS", "3.0")),
        max_odds=float(os.environ.get("DETECTION_MAX_ODDS", "15.0")),
        min_liquidity=float(os.environ.get("DETECTION_MIN_LIQUIDITY", "100.0")),
        max_spread=float(os.environ.get("DETECTION_MAX_SPREAD", "1.0")),
        steam_move_fraction=float(os.environ.get("DETECTION_STEAM_MOVE_FRACTION", "0.15")),
        drift_move_fraction=float(os.environ.get("DETECTION_DRIFT_MOVE_FRACTION", "0.15")),
        volume_spike_delta=float(os.environ.get("DETECTION_VOLUME_SPIKE_DELTA", "200.0")),
        alert_dedupe_minutes=int(os.environ.get("DETECTION_ALERT_DEDUPE_MINUTES", "30")),
        fake_stake=float(os.environ.get("PAPER_TRADE_FAKE_STAKE", "10.0")),
    )


def load_notification_settings() -> NotificationSettings:
    """Load Slack summary cadence settings."""

    load_dotenv()
    return NotificationSettings(
        timezone=os.environ.get("OPERATION_TIMEZONE", "Europe/London"),
        health_interval_minutes=int(os.environ.get("SLACK_HEALTH_INTERVAL_MINUTES", "60")),
        daily_summary_hour=int(os.environ.get("SLACK_DAILY_SUMMARY_HOUR", "20")),
    )


def load_risk_settings() -> RiskSettings:
    """Load the provisional risk envelope for simulated and future live trades."""

    load_dotenv()
    return RiskSettings(
        currency=os.environ.get("RISK_CURRENCY", "GBP"),
        starting_bankroll=float(os.environ.get("RISK_STARTING_BANKROLL", "100.0")),
        max_active_slots=int(os.environ.get("RISK_MAX_ACTIVE_SLOTS", "10")),
        max_slot_exposure=float(os.environ.get("RISK_MAX_SLOT_EXPOSURE", "10.0")),
        max_total_exposure=float(os.environ.get("RISK_MAX_TOTAL_EXPOSURE", "100.0")),
    )


def load_fitness_settings() -> FitnessSettings:
    """Load strategy fitness thresholds with deliberately cautious defaults."""

    load_dotenv()
    return FitnessSettings(
        min_sample_size=int(os.environ.get("FITNESS_MIN_SAMPLE_SIZE", "100")),
        approval_score_threshold=float(
            os.environ.get("FITNESS_APPROVAL_SCORE_THRESHOLD", "0.65")
        ),
        max_drawdown_fraction=float(
            os.environ.get("FITNESS_MAX_DRAWDOWN_FRACTION", "0.25")
        ),
    )
