"""Consent-state helpers for optional TB-V3 product telemetry."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional


TELEMETRY_NOTICE_VERSION = "2026-07-20"
DECISION_ACCEPTED = "accepted"
DECISION_DECLINED = "declined"


def _text(value: Any) -> str:
    return str(value or "").strip()


def current_decision(settings: Any) -> Optional[bool]:
    """Return the decision for the current notice, or ``None`` if undecided."""
    if _text(settings.get("telemetry.notice_version", "")) != TELEMETRY_NOTICE_VERSION:
        return None
    decision = _text(settings.get("telemetry.decision", "")).lower()
    if decision == DECISION_ACCEPTED:
        return True
    if decision == DECISION_DECLINED:
        return False
    return None


def should_prompt(settings: Any) -> bool:
    """Prompt only when this privacy notice has no explicit decision."""
    return current_decision(settings) is None


def record_decision(
    settings: Any,
    accepted: bool,
    recorded_at: Optional[datetime] = None,
) -> str:
    """Persist an explicit opt-in or opt-out and return its ISO-8601 time."""
    moment = recorded_at or datetime.now(timezone.utc).astimezone()
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("recorded_at must include a timezone")
    timestamp = moment.isoformat(timespec="seconds")

    settings.set(
        "telemetry.decision",
        DECISION_ACCEPTED if accepted else DECISION_DECLINED,
    )
    settings.set("telemetry.notice_version", TELEMETRY_NOTICE_VERSION)
    settings.set("telemetry.decision_recorded_at", timestamp)
    settings.set("telemetry.enabled", bool(accepted))
    settings.set(
        "telemetry.consent_version", TELEMETRY_NOTICE_VERSION if accepted else ""
    )
    settings.set("telemetry.consent_recorded_at", timestamp if accepted else "")
    return timestamp
