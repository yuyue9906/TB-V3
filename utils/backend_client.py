"""Backend API compatibility facade and structured telemetry singleton."""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional

from utils.telemetry import DEFAULT_SERVER_URL, TelemetryClient, sanitize_text


logger = logging.getLogger("TB_Auto.telemetry")


def _as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def is_update_for_current_version(
    update_info: Optional[Dict[str, Any]], current_version: Any
) -> bool:
    """Return whether a server release should be shown to this client.

    The release service intentionally treats every non-matching version as an
    update candidate. This supports both older clients and test clients whose
    version differs from the currently published release. A same-version
    response is suppressed client-side as a defensive backstop.
    """
    if not isinstance(update_info, dict):
        return False
    target = str(update_info.get("version") or "").strip()
    current = str(current_version or "").strip()
    return bool(target) and target.casefold() != current.casefold()


class BackendClient:
    """Keep legacy call sites working while exposing the v1 telemetry API.

    All reporting methods only enqueue local work.  ``check_update`` remains a
    synchronous request because it is already invoked from ``UpdateCheckWorker``.
    """

    def __init__(
        self,
        server_url: Optional[str] = None,
        user_id: Optional[str] = None,
        app_version: Optional[str] = None,
        token: str = "",
        telemetry_client: Optional[TelemetryClient] = None,
        **telemetry_options: Any,
    ):
        self.server_url = (server_url or DEFAULT_SERVER_URL).rstrip("/")
        self.user_id = user_id or "unknown"
        self.app_version = app_version or ""
        self.telemetry = telemetry_client or TelemetryClient(
            server_url=self.server_url,
            token=token,
            user_id=self.user_id,
            app_version=self.app_version,
            **telemetry_options,
        )

    @property
    def client_id(self) -> str:
        return self.telemetry.client_id

    @property
    def session_id(self) -> Optional[str]:
        return self.telemetry._session_id

    def _refresh_identity(self) -> None:
        try:
            from config.settings import settings

            self.user_id = settings.get("user.name", None) or "unknown"
            self.app_version = settings.get("app.version", self.app_version) or self.app_version
            self.telemetry.refresh_identity(self.user_id, self.app_version)
        except Exception:
            pass

    def start(self) -> None:
        self._refresh_identity()
        self.telemetry.start()

    def switch_user(self, user_id: str, restart_session: bool = True) -> None:
        self.user_id = user_id or "unknown"
        self.telemetry.switch_user(self.user_id, restart_session=restart_session)

    def report_event(self, *args: Any, **kwargs: Any) -> str:
        self._refresh_identity()
        return self.telemetry.report_event(*args, **kwargs)

    def report_error(self, *args: Any, **kwargs: Any) -> str:
        self._refresh_identity()
        return self.telemetry.report_error(*args, **kwargs)

    def set_current_activity(self, feature: str, action: str) -> None:
        self.telemetry.set_current_activity(feature, action)

    def clear_current_activity(self, feature: str = "", action: str = "") -> None:
        self.telemetry.clear_current_activity(feature, action)

    def report_log(self, content: str, log_type: str = "info") -> None:
        """Queue a sanitized legacy log when explicitly enabled in config."""
        self._refresh_identity()
        self.telemetry.report_legacy_log(content, log_type)

    def check_update(self, current_version: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Check the backward-compatible update endpoint from a worker thread."""
        self._refresh_identity()
        version = current_version or self.app_version
        self.report_event(
            "update_check_started", "update", "check", "started", metadata={"version": version}
        )
        url = (
            f"{self.server_url}/api/check_update?current_version="
            f"{urllib.parse.quote(version)}"
        )
        headers = {"User-Agent": f"TB-V3/{version or 'unknown'}"}
        if self.telemetry.enabled and self.client_id:
            headers["X-Client-ID"] = self.client_id
        if self.telemetry.enabled and self.telemetry.token:
            headers["Authorization"] = f"Bearer {self.telemetry.token}"
        try:
            started = time.monotonic()
            request = urllib.request.Request(url, headers=headers, method="GET")
            with urllib.request.urlopen(
                request, timeout=self.telemetry.timeout_seconds
            ) as response:
                response_body = response.read()
                status_code = getattr(response, "status", 200)
                result = json.loads(response_body.decode("utf-8"))
            candidate = result.get("data") if result.get("code") == 200 else None
            update_info = (
                candidate
                if is_update_for_current_version(candidate, version)
                else None
            )
            self.report_event(
                "update_checked",
                "update",
                "check",
                "succeeded",
                duration_ms=max(0, int((time.monotonic() - started) * 1000)),
                metadata={
                    "direction": "outbound",
                    "endpoint": "/api/check_update",
                    "status_code": status_code,
                    "response_size": len(response_body),
                    "current_version": version,
                    "update_available": bool(update_info),
                    "target_version": (update_info or {}).get("version", ""),
                },
            )
            return update_info
        except Exception as exc:
            logger.debug("[Telemetry] Update check failed: %s", sanitize_text(exc))
            self.report_event("update_checked", "update", "check", "failed")
            self.report_error(
                exc,
                "update",
                "check",
                error_code="UPDATE_CHECK_FAILED",
                metadata={"direction": "outbound", "endpoint": "/api/check_update"},
            )
            return None

    def record_pending_update(self, version: str) -> None:
        self.telemetry.record_pending_update(version)

    def shutdown(self, reason: str = "normal_exit", timeout: float = 3.0) -> None:
        self.telemetry.shutdown(reason=reason, timeout=timeout)


_client_instance: Optional[BackendClient] = None
_client_lock = threading.Lock()


def get_backend_client() -> BackendClient:
    """Return the process-wide backend client configured from YAML and env.

    The enrollment credential is read from ``TB_TELEMETRY_TOKEN`` (or the
    configured env-var name).  The server-issued installation credential is
    DPAPI-protected by ``TelemetryClient`` and neither credential is persisted
    to the telemetry outbox.
    """
    global _client_instance
    if _client_instance is None:
        with _client_lock:
            if _client_instance is None:
                try:
                    from config.settings import settings

                    server_url = os.environ.get("TB_TELEMETRY_URL") or settings.get(
                        "server.url", DEFAULT_SERVER_URL
                    )
                    user_id = settings.get("user.name", "unknown") or "unknown"
                    app_version = settings.get("app.version", "") or ""
                    token_env = settings.get("telemetry.token_env", "TB_TELEMETRY_TOKEN")
                    token = os.environ.get(str(token_env), "")
                    enabled = _as_bool(settings.get("telemetry.enabled", False), False)
                    consent_version = settings.get("telemetry.consent_version", "") or ""
                    consent_recorded_at = (
                        settings.get("telemetry.consent_recorded_at", "") or ""
                    )
                    legacy_logs = _as_bool(
                        settings.get("telemetry.legacy_log_upload", False), False
                    )
                    heartbeat = settings.get("telemetry.heartbeat_seconds", 45)
                    batch_size = settings.get("telemetry.batch_size", 50)
                    max_pending = settings.get("telemetry.max_pending", 5000)
                    timeout_seconds = settings.get("telemetry.timeout_seconds", 8)
                    state_dir = settings.get(
                        "telemetry.state_dir", os.path.join("data", "telemetry")
                    )
                    if not os.path.isabs(state_dir):
                        app_base = (
                            os.path.dirname(sys.executable)
                            if getattr(sys, "frozen", False)
                            else os.getcwd()
                        )
                        state_dir = os.path.join(app_base, state_dir)
                except Exception:
                    server_url = DEFAULT_SERVER_URL
                    user_id = "unknown"
                    app_version = ""
                    token = os.environ.get("TB_TELEMETRY_TOKEN", "")
                    enabled = False
                    consent_version = ""
                    consent_recorded_at = ""
                    legacy_logs = False
                    heartbeat = 45
                    batch_size = 50
                    max_pending = 5000
                    timeout_seconds = 8
                    app_base = (
                        os.path.dirname(sys.executable)
                        if getattr(sys, "frozen", False)
                        else os.getcwd()
                    )
                    state_dir = os.path.join(app_base, "data", "telemetry")

                _client_instance = BackendClient(
                    server_url=server_url,
                    user_id=user_id,
                    app_version=app_version,
                    token=token,
                    state_dir=state_dir,
                    enabled=enabled,
                    consent_version=consent_version,
                    consent_recorded_at=consent_recorded_at,
                    heartbeat_seconds=heartbeat,
                    batch_size=batch_size,
                    max_pending=max_pending,
                    timeout_seconds=timeout_seconds,
                    legacy_log_upload=legacy_logs,
                )
    return _client_instance


def reset_backend_client(reason: str = "privacy_settings_changed") -> BackendClient:
    """Rebuild the singleton after an explicit privacy-setting change.

    Revocation shuts down the active session before the disabled replacement
    purges locally queued telemetry and installation credentials.
    """
    global _client_instance
    with _client_lock:
        previous = _client_instance
        _client_instance = None
    if previous is not None:
        try:
            from config.settings import settings

            if not _as_bool(settings.get("telemetry.enabled", False), False):
                # Do not enqueue or deliver a final event after consent was revoked.
                previous.telemetry.enabled = False
            previous.shutdown(reason=reason)
        except Exception:
            logger.exception("[Telemetry] Could not close the previous telemetry client")
    return get_backend_client()
