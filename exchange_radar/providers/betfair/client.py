"""Read-only Betfair Exchange API client."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from exchange_radar.core.config import BetfairSettings, load_betfair_settings


class BetfairError(RuntimeError):
    """Raised when Betfair authentication or read-only API calls fail."""


class BetfairClient:
    """Small read-only client for the Betfair Exchange API.

    The client blocks every method except explicitly allowed read methods. This
    keeps the v1 collector incapable of placing or modifying bets.
    """

    LOGIN_URL = "https://identitysso.betfair.com/api/login"
    BETTING_RPC_URL = "https://api.betfair.com/exchange/betting/json-rpc/v1"
    HORSE_RACING_EVENT_TYPE_ID = "7"

    READ_ONLY_METHODS = {
        "SportsAPING/v1.0/listEventTypes",
        "SportsAPING/v1.0/listMarketCatalogue",
        "SportsAPING/v1.0/listMarketBook",
    }

    def __init__(self, settings: Optional[BetfairSettings] = None) -> None:
        """Create a client using explicit or environment-loaded settings."""

        self.settings = settings or load_betfair_settings()
        self._session_token: Optional[str] = None

    def login(self) -> str:
        """Authenticate with Betfair and return a session token."""

        payload = urlencode(
            {
                "username": self.settings.username,
                "password": self.settings.password.get_secret_value(),
            }
        ).encode()
        request = Request(
            self.LOGIN_URL,
            data=payload,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Application": self.settings.app_key.get_secret_value(),
            },
            method="POST",
        )

        data = self._open_json(request, "login")
        if data.get("status") != "SUCCESS" or not data.get("token"):
            raise BetfairError(
                f"Betfair login failed: {data.get('status')} {data.get('error')}"
            )

        self._session_token = data["token"]
        return self._session_token

    def list_upcoming_horse_racing_win_markets(self) -> list[dict]:
        """Fetch upcoming horse-racing WIN market catalogues."""

        now = datetime.now(timezone.utc)
        window_end = now + timedelta(hours=self.settings.market_window_hours)
        return self._rpc(
            "SportsAPING/v1.0/listMarketCatalogue",
            {
                "filter": {
                    "eventTypeIds": [self.HORSE_RACING_EVENT_TYPE_ID],
                    "marketTypeCodes": ["WIN"],
                    "marketStartTime": {
                        "from": self._format_betfair_time(now),
                        "to": self._format_betfair_time(window_end),
                    },
                },
                "marketProjection": [
                    "EVENT",
                    "MARKET_START_TIME",
                    "RUNNER_DESCRIPTION",
                ],
                "sort": "FIRST_TO_START",
                "maxResults": str(self.settings.max_markets),
            },
        )

    def list_market_books(
        self, market_ids: list[str], include_traded_volume: bool = True
    ) -> list[dict]:
        """Fetch market books for the supplied market IDs."""

        if not market_ids:
            return []

        price_data = ["EX_BEST_OFFERS"]
        if include_traded_volume:
            price_data.append("EX_TRADED")

        return self._rpc(
            "SportsAPING/v1.0/listMarketBook",
            {
                "marketIds": market_ids,
                "priceProjection": {
                    "priceData": price_data,
                },
            },
        )

    def _rpc(self, method: str, params: dict) -> list[dict]:
        """Call an allowed read-only Betfair JSON-RPC method."""

        if method not in self.READ_ONLY_METHODS:
            raise BetfairError(f"Blocked non-read-only Betfair method: {method}")

        token = self._session_token or self.login()
        payload = json.dumps(
            {
                "jsonrpc": "2.0",
                "method": method,
                "params": params,
                "id": 1,
            }
        ).encode()
        request = Request(
            self.BETTING_RPC_URL,
            data=payload,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "X-Application": self.settings.app_key.get_secret_value(),
                "X-Authentication": token,
            },
            method="POST",
        )

        data = self._open_json(request, method)
        if "error" in data:
            error = data["error"]
            raise BetfairError(
                f"Betfair RPC failed: {method} {error.get('code')} {error.get('message')}"
            )

        return data.get("result", [])

    @staticmethod
    def _open_json(request: Request, stage: str) -> dict:
        """Open a URL request and parse the JSON response."""

        try:
            with urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode())
        except HTTPError as exc:
            body = exc.read().decode(errors="replace")[:500]
            raise BetfairError(f"Betfair HTTP error during {stage}: {exc.code} {body}")
        except URLError as exc:
            raise BetfairError(f"Betfair network error during {stage}: {exc.reason}")

    @staticmethod
    def _format_betfair_time(value: datetime) -> str:
        """Format a datetime using Betfair's expected UTC timestamp form."""

        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
