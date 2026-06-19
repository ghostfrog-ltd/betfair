"""Tests for alert publication controls."""

from __future__ import annotations

import unittest

from exchange_radar.pipelines.alerting.nodes import _alert_type_enabled


class AlertSettingsTest(unittest.TestCase):
    """Verify noisy signal types can be suppressed from Slack alerts."""

    def test_empty_enabled_types_mutes_all_alerts(self) -> None:
        """An empty enabled set should mute all movement alert types."""

        enabled = set()
        self.assertFalse(_alert_type_enabled("STEAM", enabled))
        self.assertFalse(_alert_type_enabled("DRIFT", enabled))
        self.assertFalse(_alert_type_enabled("VOLUME_SPIKE", enabled))

    def test_only_enabled_types_create_alerts(self) -> None:
        """Disabled detector signal types should not become operator alerts."""

        enabled = {"STEAM"}
        self.assertTrue(_alert_type_enabled("STEAM", enabled))
        self.assertFalse(_alert_type_enabled("DRIFT", enabled))
        self.assertFalse(_alert_type_enabled("VOLUME_SPIKE", enabled))


if __name__ == "__main__":
    unittest.main()
