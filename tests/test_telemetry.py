import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing

from utils.telemetry import (
    TelemetryClient,
    classify_activity_step,
    safe_project_ref,
    sanitize_exception_text,
    sanitize_metadata,
    sanitize_text,
)


class FakeTokenProtector:
    _MASK = 0xA5

    def protect(self, plaintext):
        return bytes(byte ^ self._MASK for byte in plaintext)

    def unprotect(self, protected):
        return bytes(byte ^ self._MASK for byte in protected)


class RecordingTransport:
    def __init__(self, error=None, installation_token="installation-token-v1"):
        self.calls = []
        self.error = error
        self.installation_token = installation_token

    def __call__(self, endpoint, payload, headers):
        self.calls.append((endpoint, payload, headers))
        if self.error:
            raise self.error
        if endpoint.endswith("/client/register") and self.installation_token:
            return {"data": {"installation_token": self.installation_token}}
        return {"ok": True}


class TelemetryClientTests(unittest.TestCase):
    def make_client(self, state_dir, transport=None, **kwargs):
        options = {
            "server_url": "http://127.0.0.1:59999",
            "token": "test-client-token",
            "user_id": "测试用户",
            "app_version": "TBTool_TEST",
            "state_dir": state_dir,
            "consent_version": "test-consent-v1",
            "consent_recorded_at": "2026-07-20T00:00:00+08:00",
            "token_protector": FakeTokenProtector(),
            "transport": transport or RecordingTransport(),
            "auto_start_worker": False,
            "retry_jitter": False,
            "heartbeat_seconds": 60,
        }
        options.update(kwargs)
        return TelemetryClient(**options)

    @staticmethod
    def drain(client, limit=30):
        for _ in range(limit):
            if client.pending_count() == 0:
                return
            client.flush_once()
        raise AssertionError("telemetry outbox did not drain")

    def test_client_id_is_random_and_stable_per_installation(self):
        with tempfile.TemporaryDirectory() as state_dir:
            first = self.make_client(state_dir)
            second = self.make_client(state_dir)
            self.assertEqual(first.client_id, second.client_id)
            self.assertEqual(len(first.client_id), 36)

    def test_unknown_users_are_distinct_per_installation(self):
        with tempfile.TemporaryDirectory() as first_dir, tempfile.TemporaryDirectory() as second_dir:
            first = self.make_client(first_dir, user_id="已登录")
            second = self.make_client(second_dir, user_id="unknown")
            first.start()
            second.start()
            first._persist_pending_items()
            second._persist_pending_items()

            def registered_identity(client):
                with closing(sqlite3.connect(client._db_path)) as conn:
                    payload = conn.execute(
                        "SELECT payload FROM outbound WHERE kind = 'register' LIMIT 1"
                    ).fetchone()[0]
                return json.loads(payload)

            first_identity = registered_identity(first)
            second_identity = registered_identity(second)
            self.assertTrue(first_identity["user_id"].startswith("unknown:"))
            self.assertTrue(second_identity["user_id"].startswith("unknown:"))
            self.assertNotEqual(first_identity["user_id"], second_identity["user_id"])
            self.assertEqual(first_identity["display_name"], "待识别")

    def test_identity_rebind_queues_old_end_before_new_registration(self):
        with tempfile.TemporaryDirectory() as state_dir:
            client = self.make_client(state_dir, user_id="unknown")
            client.start()
            old_session = client._session_id
            client.switch_user("真实用户", restart_session=True)
            new_session = client._session_id
            client._persist_pending_items()

            with closing(sqlite3.connect(client._db_path)) as conn:
                rows = conn.execute(
                    "SELECT kind, payload FROM outbound ORDER BY id"
                ).fetchall()
            kinds = [row[0] for row in rows]
            self.assertEqual(
                kinds[-3:], ["session_end", "register", "session_start"]
            )
            old_end = json.loads(rows[-3][1])
            new_start = json.loads(rows[-1][1])
            self.assertEqual(old_end["session_id"], old_session)
            self.assertEqual(new_start["session_id"], new_session)
            self.assertEqual(new_start["user_id"], "真实用户")

    def test_disabled_consent_state_creates_no_session_or_events(self):
        with tempfile.TemporaryDirectory() as state_dir:
            client = self.make_client(state_dir, enabled=False)
            client.start()
            client.report_event("download_started", "download", "run", "started")
            client.report_error("failure", "download", "run")
            client.report_legacy_log("ordinary log")
            self.assertIsNone(client._session_id)
            self.assertEqual(client.pending_count(), 0)

    def test_sanitizer_removes_credentials_paths_and_url_queries(self):
        sanitized = sanitize_metadata(
            {
                "password": "do-not-send",
                "authorization": "Bearer top-secret",
                "file_path": r"C:\Users\someone\private\report.docx",
                "message": (
                    "token=abc123 path=C:\\Users\\someone\\private\\a.txt "
                    "https://example.invalid/api?q=private"
                ),
            }
        )
        encoded = json.dumps(sanitized, ensure_ascii=False)
        self.assertNotIn("do-not-send", encoded)
        self.assertNotIn("top-secret", encoded)
        self.assertNotIn("someone", encoded)
        self.assertNotIn("abc123", encoded)
        self.assertNotIn("q=private", encoded)
        self.assertIn("path_hash", encoded)

    def test_sanitizer_handles_quoted_credentials_unc_and_posix_paths(self):
        raw = (
            'request failed: {"password":"example-secret"} '
            r"at \\fileserver\alice\private\report.docx "
            "and /tmp/alice/private.txt"
        )
        sanitized = sanitize_text(raw)
        self.assertNotIn("example-secret", sanitized)
        self.assertNotIn("fileserver", sanitized)
        self.assertNotIn("alice", sanitized)
        self.assertNotIn("private.txt", sanitized)

    def test_playwright_error_discards_locator_dom_and_call_log_details(self):
        raw = (
            'Locator.click: strict mode violation at get_by_text("Customer Alpha")\n'
            "Call log:\n"
            '  - waiting for locator("#private-project")\n'
            "  1) <div>Secret Project Name</div>"
        )
        sanitized = sanitize_exception_text(raw)
        self.assertNotIn("Customer Alpha", sanitized)
        self.assertNotIn("private-project", sanitized)
        self.assertNotIn("Secret Project Name", sanitized)
        self.assertIn("PLAYWRIGHT_DETAILS_REDACTED", sanitized)

    def test_project_reference_is_readable_without_leaking_local_path(self):
        self.assertEqual(safe_project_ref("12345-1.2-B"), "12345-1.2-B")
        self.assertEqual(
            safe_project_ref(r"C:\Users\someone\12345-1.2-B\输出文件"),
            "12345-1.2-B",
        )
        private_ref = safe_project_ref(r"C:\Users\someone\private\report.docx")
        self.assertTrue(private_ref.startswith("sha256:"))
        self.assertNotIn("someone", private_ref)
        username_like_ref = safe_project_ref(
            r"C:\Users\john-doe1\private\report.docx"
        )
        self.assertTrue(username_like_ref.startswith("sha256:"))
        self.assertNotIn("john-doe1", username_like_ref)

    def test_disabled_client_creates_no_state_directory_or_database(self):
        with tempfile.TemporaryDirectory() as base_dir:
            state_dir = os.path.join(base_dir, "telemetry-not-created")
            client = TelemetryClient(
                state_dir=state_dir,
                enabled=False,
                auto_start_worker=False,
            )
            self.assertFalse(client.enabled)
            self.assertFalse(os.path.exists(state_dir))
            self.assertEqual(client.pending_count(), 0)

    def test_enabled_client_requires_explicit_valid_consent(self):
        with tempfile.TemporaryDirectory() as base_dir:
            missing_dir = os.path.join(base_dir, "missing-consent")
            missing = TelemetryClient(
                server_url="http://127.0.0.1:5000",
                state_dir=missing_dir,
                enabled=True,
                auto_start_worker=False,
            )
            self.assertFalse(missing.enabled)
            self.assertEqual(missing.disabled_reason, "missing_or_invalid_consent")
            self.assertFalse(os.path.exists(missing_dir))

            invalid_dir = os.path.join(base_dir, "invalid-consent")
            invalid = TelemetryClient(
                server_url="http://127.0.0.1:5000",
                state_dir=invalid_dir,
                enabled=True,
                consent_version="v1",
                consent_recorded_at="2026-07-20 12:00:00",
                auto_start_worker=False,
            )
            self.assertFalse(invalid.enabled)
            self.assertFalse(os.path.exists(invalid_dir))

    def test_remote_plain_http_is_rejected_but_https_is_allowed(self):
        with tempfile.TemporaryDirectory() as base_dir:
            insecure_dir = os.path.join(base_dir, "insecure")
            insecure = self.make_client(
                insecure_dir,
                server_url="http://telemetry.example.invalid:8443",
            )
            self.assertFalse(insecure.enabled)
            self.assertEqual(insecure.disabled_reason, "insecure_server_url")
            self.assertFalse(os.path.exists(insecure_dir))

            secure_dir = os.path.join(base_dir, "secure")
            secure = self.make_client(
                secure_dir,
                server_url="https://telemetry.example.invalid:8443",
            )
            self.assertTrue(secure.enabled)
            self.assertTrue(os.path.exists(secure._db_path))

    def test_storage_initialization_failure_disables_only_telemetry(self):
        with tempfile.TemporaryDirectory() as base_dir:
            state_path = os.path.join(base_dir, "state-is-a-file")
            with open(state_path, "w", encoding="utf-8") as handle:
                handle.write("not a directory")
            client = self.make_client(state_path)
            self.assertFalse(client.enabled)
            self.assertEqual(client.disabled_reason, "storage_initialization_failed")
            self.assertTrue(os.path.isfile(state_path))
            client.start()
            self.assertEqual(client.pending_count(), 0)

    def test_revocation_and_consent_change_never_replay_old_queue(self):
        with tempfile.TemporaryDirectory() as state_dir:
            first = self.make_client(state_dir)
            first.start()
            first.report_event("private_old_event", "download", "run")
            first._persist_pending_items()
            self.assertGreater(first.pending_count(), 0)
            self.assertTrue(os.path.exists(first._db_path))

            revoked = TelemetryClient(
                state_dir=state_dir,
                enabled=False,
                auto_start_worker=False,
            )
            self.assertEqual(revoked.pending_count(), 0)
            self.assertFalse(os.path.exists(os.path.join(state_dir, "outbox.sqlite3")))
            self.assertFalse(os.path.exists(os.path.join(state_dir, "consent.json")))

            reconsented = self.make_client(
                state_dir,
                consent_version="test-consent-v2",
                consent_recorded_at="2026-07-20T01:00:00+08:00",
            )
            self.assertEqual(reconsented.pending_count(), 0)

    def test_generated_status_maps_to_safe_step_without_raw_values(self):
        raw = "正在选择并校验项目号: 12345-1.2-B，执行人: 张三"
        step = classify_activity_step("software_change", raw)
        self.assertEqual(step, "select_project")
        self.assertNotIn("12345", step)
        self.assertNotIn("张三", step)

    def test_duplicate_event_id_is_idempotent_in_outbox(self):
        with tempfile.TemporaryDirectory() as state_dir:
            client = self.make_client(state_dir)
            event_id = "11111111-1111-4111-8111-111111111111"
            client.report_event(
                "feature_opened", "download", "open", event_id=event_id
            )
            client.report_event(
                "feature_opened", "download", "open", event_id=event_id
            )
            client._persist_pending_items()
            with closing(sqlite3.connect(client._db_path)) as conn:
                count = conn.execute(
                    "SELECT COUNT(*) FROM outbound WHERE dedupe_key = ?", (event_id,)
                ).fetchone()[0]
            self.assertEqual(count, 1)

    def test_auth_token_is_never_persisted_in_outbox(self):
        with tempfile.TemporaryDirectory() as state_dir:
            transport = RecordingTransport()
            client = self.make_client(state_dir, transport=transport)
            client.start()
            self.drain(client)
            with closing(sqlite3.connect(client._db_path)) as conn:
                payloads = "\n".join(
                    row[0] for row in conn.execute("SELECT payload FROM outbound")
                )
            self.assertNotIn("test-client-token", payloads)
            self.assertNotIn("installation-token-v1", payloads)
            with open(client._installation_token_path, "rb") as handle:
                protected = handle.read()
            self.assertNotIn(b"test-client-token", protected)
            self.assertNotIn(b"installation-token-v1", protected)

    def test_delivery_uses_bearer_auth_and_batches_events(self):
        with tempfile.TemporaryDirectory() as state_dir:
            transport = RecordingTransport()
            client = self.make_client(state_dir, transport=transport)
            client.start()
            client.report_event("feature_opened", "download", "open")
            client.report_event("download_started", "download", "run", "started")
            self.drain(client)

            self.assertTrue(transport.calls)
            self.assertTrue(transport.calls[0][0].endswith("/client/register"))
            self.assertEqual(
                transport.calls[0][2]["Authorization"], "Bearer test-client-token"
            )
            self.assertTrue(
                all(
                    call[2]["Authorization"] == "Bearer installation-token-v1"
                    for call in transport.calls[1:]
                )
            )
            self.assertTrue(
                all(call[2]["X-Client-ID"] == client.client_id for call in transport.calls)
            )
            self.assertTrue(transport.calls[1][0].endswith("/sessions/start"))
            event_calls = [call for call in transport.calls if call[0].endswith("events/batch")]
            self.assertEqual(len(event_calls), 1)
            self.assertGreaterEqual(len(event_calls[0][1]["events"]), 3)
            event_ids = [item["event_id"] for item in event_calls[0][1]["events"]]
            self.assertEqual(len(event_ids), len(set(event_ids)))

    def test_public_registration_bootstraps_without_enrollment_token(self):
        with tempfile.TemporaryDirectory() as state_dir:
            transport = RecordingTransport()
            client = self.make_client(state_dir, transport=transport, token="")
            client.start()
            self.drain(client)

            self.assertTrue(transport.calls[0][0].endswith("/client/register"))
            self.assertNotIn("Authorization", transport.calls[0][2])
            self.assertEqual(client.token, "installation-token-v1")
            self.assertTrue(
                all(
                    call[2].get("Authorization")
                    == "Bearer installation-token-v1"
                    for call in transport.calls[1:]
                )
            )

    def test_missing_installation_token_never_advances_past_register(self):
        with tempfile.TemporaryDirectory() as state_dir:
            transport = RecordingTransport(installation_token=None)
            client = self.make_client(state_dir, transport=transport, token="")
            client.start()
            client.report_event("feature_opened", "download", "open")
            for _ in range(3):
                client.flush_once()
            self.assertGreater(client.pending_count(), 0)
            self.assertEqual(client.token, "")
            self.assertTrue(transport.calls)
            self.assertTrue(
                all(call[0].endswith("/client/register") for call in transport.calls)
            )

    def test_persisted_installation_token_is_used_for_register_and_rotates(self):
        with tempfile.TemporaryDirectory() as state_dir:
            first_transport = RecordingTransport(
                installation_token="installation-token-original"
            )
            first = self.make_client(state_dir, transport=first_transport)
            first.start()
            self.drain(first)

            second_transport = RecordingTransport(
                installation_token="installation-token-rotated"
            )
            second = self.make_client(state_dir, transport=second_transport)
            self.assertEqual(second.token, "installation-token-original")
            second.start()
            self.drain(second)
            self.assertEqual(
                second_transport.calls[0][2]["Authorization"],
                "Bearer installation-token-original",
            )
            self.assertTrue(
                all(
                    call[2]["Authorization"] == "Bearer installation-token-rotated"
                    for call in second_transport.calls[1:]
                )
            )
            self.assertEqual(second.token, "installation-token-rotated")

            third = self.make_client(state_dir)
            self.assertEqual(third.token, "installation-token-rotated")
            self.assertEqual(third.client_id, second.client_id)

    def test_corrupt_protected_token_resets_identity_and_old_outbox(self):
        with tempfile.TemporaryDirectory() as state_dir:
            first = self.make_client(state_dir, transport=RecordingTransport())
            first.start()
            self.drain(first)
            old_client_id = first.client_id
            first.report_event("old_private_event", "download", "run")
            first._persist_pending_items()
            self.assertGreater(first.pending_count(), 0)
            with open(first._installation_token_path, "wb") as handle:
                handle.write(b"corrupt-protected-value")

            reset = self.make_client(state_dir)
            self.assertTrue(reset.enabled)
            self.assertEqual(reset.token, "")
            self.assertNotEqual(reset.client_id, old_client_id)
            self.assertEqual(reset.pending_count(), 0)
            reset.start()
            self.drain(reset)
            self.assertEqual(reset.token, "installation-token-v1")

    def test_failed_delivery_remains_persistent_for_next_process(self):
        with tempfile.TemporaryDirectory() as state_dir:
            failing = RecordingTransport(error=OSError("network unavailable"))
            first = self.make_client(state_dir, transport=failing)
            first.start()
            first.flush_once()
            pending = first.pending_count()
            self.assertGreater(pending, 0)

            second = self.make_client(state_dir, transport=RecordingTransport())
            self.assertEqual(second.pending_count(), pending)

    def test_gui_call_path_does_not_wait_for_network(self):
        with tempfile.TemporaryDirectory() as state_dir:
            transport_entered = threading.Event()
            release_transport = threading.Event()

            def blocking_transport(endpoint, payload, headers):
                transport_entered.set()
                release_transport.wait(1)
                if endpoint.endswith("/client/register"):
                    return {"data": {"installation_token": "installation-token-v1"}}
                return {"ok": True}

            client = self.make_client(
                state_dir,
                transport=blocking_transport,
                auto_start_worker=True,
            )
            try:
                client.start()
                self.assertTrue(transport_entered.wait(1))
                started = time.perf_counter()
                client.report_event("feature_opened", "download", "open")
                elapsed = time.perf_counter() - started
                self.assertLess(elapsed, 0.2)
            finally:
                release_transport.set()
                client.shutdown(timeout=1)

    def test_persistent_queue_is_bounded(self):
        with tempfile.TemporaryDirectory() as state_dir:
            client = self.make_client(state_dir)
            client.max_pending = 5
            for index in range(20):
                client.report_event(
                    "upload_progress",
                    "upload",
                    "run",
                    "in_progress",
                    metadata={"current_step": index, "total_steps": 20},
                )
            with self.assertLogs("TB_Auto.telemetry", level="WARNING"):
                client._persist_pending_items()
            with closing(sqlite3.connect(client._db_path)) as conn:
                count = conn.execute("SELECT COUNT(*) FROM outbound").fetchone()[0]
            self.assertLessEqual(count, 5)


class PackagingSafetyTests(unittest.TestCase):
    def test_release_build_only_bundles_public_template(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "build_lite.ps1"), encoding="utf-8") as handle:
            build_script = handle.read()
        with open(
            os.path.join(root, "TB_Auto_Assistant_Lite.spec"), encoding="utf-8"
        ) as handle:
            spec = handle.read()

        self.assertIn("config.example.yaml", build_script)
        self.assertIn("config.example.yaml", spec)
        self.assertNotIn('"config\\config.yaml"', build_script)
        self.assertNotIn("config\\\\config.yaml", spec)

    def test_public_template_is_opt_in_and_contains_no_token(self):
        import yaml

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(
            os.path.join(root, "config", "config.example.yaml"), encoding="utf-8"
        ) as handle:
            config = yaml.safe_load(handle)
        self.assertFalse(config["telemetry"]["enabled"])
        self.assertNotIn("token", config["telemetry"])
        self.assertIsNone(config["user"]["name"])
        self.assertEqual(config["paths"]["download_dir"], "")

    def test_first_run_generates_local_config_from_public_template(self):
        from config.settings import Settings

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with tempfile.TemporaryDirectory() as install_dir:
            config_dir = os.path.join(install_dir, "config")
            os.makedirs(config_dir)
            shutil.copyfile(
                os.path.join(root, "config", "config.example.yaml"),
                os.path.join(config_dir, "config.example.yaml"),
            )

            class IsolatedSettings(Settings):
                _instance = None

                @staticmethod
                def _app_base_dir():
                    return install_dir

            generated = IsolatedSettings()
            generated_path = os.path.join(config_dir, "config.yaml")
            self.assertTrue(os.path.exists(generated_path))
            self.assertFalse(generated.get("telemetry.enabled", True))
            self.assertIsNone(generated.get("user.name"))


if __name__ == "__main__":
    unittest.main()
