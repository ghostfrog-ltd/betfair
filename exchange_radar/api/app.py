"""FastAPI app for Exchange Radar operational data."""

from __future__ import annotations

from fastapi import FastAPI

from exchange_radar.core.database import health_check, table_counts


def create_app() -> FastAPI:
    """Create the FastAPI application."""

    app = FastAPI(title="Exchange Radar")

    @app.get("/healthz")
    def healthz() -> dict:
        """Return service and database health."""

        return {"status": "ok", **health_check()}

    @app.get("/tables")
    def tables() -> list[dict]:
        """Return row counts for core operational tables."""

        return table_counts()

    return app


app = create_app()
