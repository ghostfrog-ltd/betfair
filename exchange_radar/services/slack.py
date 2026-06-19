"""Slack notification service boundary.

Slack is the human-facing operating surface for Exchange Radar. The service
uses an incoming webhook in v1 and keeps the webhook URL out of logs.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from exchange_radar.core.config import SlackSettings, load_slack_settings


class SlackError(RuntimeError):
    """Raised when Slack notification delivery fails."""


class SlackNotifier:
    """Send Exchange Radar messages to Slack via incoming webhook."""

    def __init__(self, settings: Optional[SlackSettings] = None) -> None:
        """Create a notifier from explicit or environment-loaded settings."""

        self.settings = settings or load_slack_settings()

    def send_text(self, text: str) -> None:
        """Send a plain text Slack message if Slack notifications are enabled."""

        if not self.settings.enabled:
            return

        payload = {"text": text}
        request = Request(
            self.settings.webhook_url.get_secret_value(),
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urlopen(request, timeout=15) as response:
                body = response.read().decode(errors="replace")
                if response.status != 200 or body != "ok":
                    raise SlackError(f"Slack webhook returned {response.status}: {body[:200]}")
        except HTTPError as exc:
            body = exc.read().decode(errors="replace")[:200]
            raise SlackError(f"Slack HTTP error: {exc.code} {body}")
        except URLError as exc:
            raise SlackError(f"Slack network error: {exc.reason}")

    def send_test_message(self) -> None:
        """Send a safe operational test message."""

        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.send_text(f"Exchange Radar Slack test ok - {timestamp}")
