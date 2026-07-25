from datetime import datetime, timezone
import unittest

from utils.privacy_consent import (
    DECISION_ACCEPTED,
    DECISION_DECLINED,
    TELEMETRY_NOTICE_VERSION,
    current_decision,
    record_decision,
    should_prompt,
)


class FakeSettings:
    def __init__(self):
        self.values = {}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


class PrivacyConsentTests(unittest.TestCase):
    def setUp(self):
        self.settings = FakeSettings()
        self.now = datetime(2026, 7, 20, 9, 30, tzinfo=timezone.utc)

    def test_first_run_requires_an_explicit_choice(self):
        self.assertTrue(should_prompt(self.settings))
        self.assertIsNone(current_decision(self.settings))

    def test_acceptance_enables_current_version_with_timezone_timestamp(self):
        recorded = record_decision(self.settings, True, self.now)

        self.assertEqual(self.settings.values["telemetry.decision"], DECISION_ACCEPTED)
        self.assertEqual(
            self.settings.values["telemetry.notice_version"],
            TELEMETRY_NOTICE_VERSION,
        )
        self.assertTrue(self.settings.values["telemetry.enabled"])
        self.assertEqual(
            self.settings.values["telemetry.consent_version"],
            TELEMETRY_NOTICE_VERSION,
        )
        self.assertEqual(recorded, "2026-07-20T09:30:00+00:00")
        self.assertFalse(should_prompt(self.settings))
        self.assertTrue(current_decision(self.settings))

    def test_decline_disables_and_clears_consent_metadata(self):
        record_decision(self.settings, True, self.now)
        record_decision(self.settings, False, self.now)

        self.assertEqual(self.settings.values["telemetry.decision"], DECISION_DECLINED)
        self.assertFalse(self.settings.values["telemetry.enabled"])
        self.assertEqual(self.settings.values["telemetry.consent_version"], "")
        self.assertEqual(self.settings.values["telemetry.consent_recorded_at"], "")
        self.assertFalse(should_prompt(self.settings))
        self.assertFalse(current_decision(self.settings))

    def test_new_notice_version_prompts_again(self):
        self.settings.values.update(
            {
                "telemetry.notice_version": "older-notice",
                "telemetry.decision": DECISION_ACCEPTED,
                "telemetry.enabled": True,
            }
        )
        self.assertTrue(should_prompt(self.settings))
        self.assertIsNone(current_decision(self.settings))

    def test_naive_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            record_decision(self.settings, True, datetime(2026, 7, 20, 9, 30))


if __name__ == "__main__":
    unittest.main()
