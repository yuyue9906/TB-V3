"""Production telemetry transport for the TB-V3 desktop client.

The public methods in this module never perform network I/O on the caller's
thread.  Events are sanitized, queued in memory, persisted to a bounded SQLite
outbox and delivered by one daemon thread.  A random installation identifier is
used instead of hardware identifiers.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import platform
import queue
import random
import re
import sqlite3
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, Optional


_logger = logging.getLogger("TB_Auto.telemetry")

DEFAULT_SERVER_URL = "http://127.0.0.1:5000"
DEFAULT_HEARTBEAT_SECONDS = 45
DEFAULT_BATCH_SIZE = 50
DEFAULT_MAX_PENDING = 5000
DEFAULT_TIMEOUT_SECONDS = 8

_SENSITIVE_KEY_PARTS = (
    "authorization",
    "password",
    "passwd",
    "secret",
    "token",
    "cookie",
    "storage_state",
    "auth_json",
    "access_key",
    "private_key",
)
_PATH_KEY_PARTS = ("path", "directory", "folder", "filename", "file_name")
_STRUCTURED_PROJECT_REF = re.compile(
    r"^(?=.{1,64}$)(?=.*\d)[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)+$"
)
_PATH_PROJECT_REF = re.compile(r"^\d{3,32}(?:[._-][A-Za-z0-9]+)+$")
_PLAIN_NUMERIC_PROJECT_REF = re.compile(r"^\d{3,32}$")
_DOCUMENT_EXTENSIONS = {
    ".doc",
    ".docx",
    ".pdf",
    ".xls",
    ".xlsx",
    ".md",
    ".txt",
    ".zip",
    ".exe",
}

_CREDENTIAL_NAME = (
    r"authorization|bearer|password|passwd|secret|token|cookie|"
    r"storage_state|auth_json|access_key|private_key"
)
_PLAYWRIGHT_DETAIL_MARKER = re.compile(
    r"(?im)^\s*(?:call log:|waiting for |locator resolved to|\d+\)\s*<)"
)


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(parsed, maximum))


def valid_consent(consent_version: Any, consent_recorded_at: Any) -> bool:
    """Return whether an explicit, timezone-aware consent record is present."""
    version = str(consent_version or "").strip()
    recorded_at = str(consent_recorded_at or "").strip()
    if not version or len(version) > 64 or any(ord(char) < 32 for char in version):
        return False
    if not recorded_at or len(recorded_at) > 64:
        return False
    try:
        parsed = datetime.fromisoformat(recorded_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def secure_telemetry_url(server_url: Any) -> bool:
    """Allow HTTPS everywhere and plain HTTP only on a loopback host."""
    try:
        parsed = urllib.parse.urlsplit(str(server_url or "").strip())
        host = parsed.hostname
    except (TypeError, ValueError):
        return False
    if not host or parsed.username is not None or parsed.password is not None:
        return False
    if parsed.scheme.lower() == "https":
        return True
    if parsed.scheme.lower() != "http":
        return False
    normalized_host = host.rstrip(".").lower()
    if normalized_host == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized_host).is_loopback
    except ValueError:
        return False


class DpapiTokenProtector:
    """Protect installation credentials with the current Windows user DPAPI key."""

    def protect(self, plaintext: bytes) -> bytes:
        if os.name != "nt":
            raise RuntimeError("DPAPI installation token storage requires Windows")
        import win32crypt

        protected = win32crypt.CryptProtectData(
            plaintext,
            "TB-V3 telemetry installation credential",
            None,
            None,
            None,
            0,
        )
        return bytes(protected)

    def unprotect(self, protected: bytes) -> bytes:
        if os.name != "nt":
            raise RuntimeError("DPAPI installation token storage requires Windows")
        import win32crypt

        _, plaintext = win32crypt.CryptUnprotectData(
            protected,
            None,
            None,
            None,
            0,
        )
        return bytes(plaintext)

_STEP_KEYWORDS = {
    "download": (
        (("登录", "Cookie", "凭证"), "validate_session"),
        (("打开", "任务页面", "浏览器"), "open_task_list"),
        (("匹配", "筛选", "定位", "查找"), "locate_task"),
        (("下载",), "download_files"),
        (("文件夹", "目录"), "prepare_workspace"),
        (("客户", "名称"), "resolve_customer"),
        (("文档", "概要设计"), "process_document"),
        (("状态", "切换"), "update_task_status"),
        (("完成", "关闭"), "finalize"),
    ),
    "upload": (
        (("登录", "Cookie", "凭证"), "validate_session"),
        (("概要设计",), "upload_design"),
        (("软件编码", "调试"), "upload_software"),
        (("哈希",), "write_hash"),
        (("工时",), "record_work_hours"),
        (("审核", "核对", "校验"), "manual_review"),
        (("上传",), "upload_files"),
        (("处理",), "process_item"),
        (("浏览器",), "browser_session"),
        (("完成", "关闭"), "finalize"),
    ),
    "software_change": (
        (("登录", "Cookie", "凭证"), "validate_session"),
        (("新建", "创建"), "create_task"),
        (("标题",), "fill_title"),
        (("截止时间", "开始时间"), "schedule"),
        (("项目号", "选择项目", "定位项目"), "select_project"),
        (("执行人", "当前用户"), "assign_user"),
        (("任务类型", "任务种类"), "select_task_type"),
        (("迭代",), "select_iteration"),
        (("工程师",), "select_engineer"),
        (("变更原因",), "change_reason"),
        (("计划工时",), "planned_hours"),
        (("实际工时", "工作进展"), "actual_hours"),
        (("隐私", "公开模式"), "privacy_prompt"),
        (("浏览器", "检查并继续"), "manual_review"),
        (("完成", "关闭"), "complete_task"),
    ),
}


def utc_now() -> str:
    """Return an RFC3339 UTC timestamp with millisecond precision."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def safe_project_ref(value: Any) -> str:
    """Return a readable safe identifier or a stable opaque reference.

    Standalone project/version numbers are useful on the management timeline and
    are allowed through a narrow ASCII whitelist.  Path-like input is never sent
    verbatim; only a structured version component may be extracted from it.
    """
    if value is None:
        return ""
    normalized = str(value).strip()
    if not normalized:
        return ""

    def is_safe_identifier(candidate: str, from_path: bool = False) -> bool:
        if not candidate or len(candidate) > 64:
            return False
        if os.path.splitext(candidate)[1].lower() in _DOCUMENT_EXTENSIONS:
            return False
        if from_path:
            return bool(_PATH_PROJECT_REF.fullmatch(candidate))
        if _STRUCTURED_PROJECT_REF.fullmatch(candidate):
            return True
        return bool(_PLAIN_NUMERIC_PROJECT_REF.fullmatch(candidate))

    path_like = bool(re.search(r"[\\/]", normalized)) or bool(
        re.match(r"^[A-Za-z]:", normalized)
    )
    if not path_like and is_safe_identifier(normalized):
        return normalized
    if path_like:
        components = [part for part in re.split(r"[\\/]", normalized) if part]
        for component in reversed(components):
            if is_safe_identifier(component, from_path=True):
                return component
    digest = hashlib.sha256(normalized.encode("utf-8", errors="replace")).hexdigest()
    return f"sha256:{digest[:16]}"


def classify_activity_step(feature: str, message: Any) -> str:
    """Map generated UI status text to a safe, stable step code.

    The original status text can contain a user name, project number or local
    filename, so callers must upload only this returned code.
    """
    text = str(message or "")
    for keywords, step in _STEP_KEYWORDS.get(feature, ()):
        if any(keyword in text for keyword in keywords):
            return step
    return "workflow_step"


def _safe_file_reference(value: Any) -> Any:
    if not isinstance(value, str) or not value:
        return value
    digest = hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:16]
    return {"path_hash": f"sha256:{digest}"}


def sanitize_text(value: Any, limit: int = 2048) -> str:
    """Remove common credentials and local paths from arbitrary text."""
    text = str(value or "")
    text = re.sub(
        r"(?im)\b(set-cookie|cookie|authorization)\b\s*[:=]\s*[^\r\n]+",
        r"\1=[REDACTED]",
        text,
    )
    text = re.sub(
        rf'''(?ix)
        (["']?(?:{_CREDENTIAL_NAME})["']?\s*[:=]\s*)
        (?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;}}\]]+)
        ''',
        r'\1"[REDACTED]"',
        text,
    )
    text = re.sub(
        rf"(?i)\b({_CREDENTIAL_NAME})\b\s+(?:is|was)\s+[^\s,;]+",
        r"\1=[REDACTED]",
        text,
    )
    text = re.sub(
        rf"(?i)\b({_CREDENTIAL_NAME})\b"
        r"\s*[:=]\s*[^\s,;]+",
        r"\1=[REDACTED]",
        text,
    )
    text = re.sub(r"(?i)Bearer\s+[A-Za-z0-9._~+\-/]+=*", "Bearer [REDACTED]", text)
    text = re.sub(
        r"(?i)\b(https?://)[^/\s:@]+:[^@\s/]+@",
        r"\1[REDACTED]@",
        text,
    )
    text = re.sub(
        r"(?i)(https?://[^\s?#]+)(?:[?#][^\s]*)",
        r"\1?<redacted>",
        text,
    )
    text = re.sub(
        r"(?i)\b[A-Z]:[\\/][^\r\n\t\"'<>]*",
        "<local-path>",
        text,
    )
    text = re.sub(
        r"(?i)(?<![\w])\\\\[^\\/\s\"'<>]+[\\/][^\r\n\t\"'<>]*",
        "<local-path>",
        text,
    )
    text = re.sub(
        r"(?<![:\w])/(?:[^/\s\"'<>]+/)*[^/\s\"'<>]*",
        "<local-path>",
        text,
    )
    if len(text) > limit:
        return text[:limit] + "…[truncated]"
    return text


def sanitize_exception_text(value: Any, limit: int = 2048) -> str:
    """Sanitize an exception while discarding Playwright DOM/call-log details."""
    text = str(value or "")
    marker = _PLAYWRIGHT_DETAIL_MARKER.search(text)
    if marker:
        text = text[: marker.start()].rstrip() + "\n[PLAYWRIGHT_DETAILS_REDACTED]"
    text = re.sub(
        r"(?i)\b(locator|get_by_text|get_by_role|get_by_label|get_by_placeholder)"
        r"\s*\([^\r\n)]*\)",
        r"\1([REDACTED])",
        text,
    )
    text = re.sub(
        r"(?m)^.*<[^>\r\n]{1,2000}>.*$",
        "[PLAYWRIGHT_DOM_REDACTED]",
        text,
    )
    return sanitize_text(text, limit=limit)


def sanitize_metadata(value: Any, key: str = "", depth: int = 0) -> Any:
    """Recursively sanitize JSON-compatible metadata.

    Credential-like values are never retained.  Values under path-like keys are
    reduced to a basename and an opaque hash so the local directory is not sent.
    The depth/size limits protect the outbox from accidentally receiving a page
    dump or other unbounded object.
    """
    lowered_key = str(key).lower()
    if any(part in lowered_key for part in _SENSITIVE_KEY_PARTS):
        return "[REDACTED]"
    if any(part in lowered_key for part in _PATH_KEY_PARTS):
        if isinstance(value, (list, tuple)):
            return [_safe_file_reference(item) for item in list(value)[:50]]
        return _safe_file_reference(value)
    if depth >= 5:
        return "[MAX_DEPTH]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return sanitize_text(value)
    if isinstance(value, dict):
        sanitized: Dict[str, Any] = {}
        for index, (child_key, child_value) in enumerate(value.items()):
            if index >= 100:
                sanitized["_truncated"] = True
                break
            safe_key = sanitize_text(child_key, limit=80)
            sanitized[safe_key] = sanitize_metadata(
                child_value, key=safe_key, depth=depth + 1
            )
        return sanitized
    if isinstance(value, (list, tuple, set)):
        return [sanitize_metadata(item, depth=depth + 1) for item in list(value)[:100]]
    return sanitize_text(value)


def sanitize_exception_stack(stack: str) -> str:
    return sanitize_exception_text(stack, limit=6000)


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class TelemetryClient:
    """Thread-safe, non-blocking, persistent telemetry client."""

    _ENDPOINTS = {
        "register": "/api/v1/client/register",
        "session_start": "/api/v1/sessions/start",
        "heartbeat": "/api/v1/sessions/heartbeat",
        "session_end": "/api/v1/sessions/end",
        "events": "/api/v1/events/batch",
        "errors": "/api/v1/errors/batch",
        "legacy_logs": "/api/upload_log_batch",
    }

    def __init__(
        self,
        server_url: str = DEFAULT_SERVER_URL,
        token: str = "",
        user_id: str = "unknown",
        app_version: str = "",
        state_dir: Optional[str] = None,
        enabled: bool = True,
        consent_version: str = "",
        consent_recorded_at: str = "",
        heartbeat_seconds: int = DEFAULT_HEARTBEAT_SECONDS,
        batch_size: int = DEFAULT_BATCH_SIZE,
        max_pending: int = DEFAULT_MAX_PENDING,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        max_backoff_seconds: int = 300,
        legacy_log_upload: bool = False,
        transport: Optional[Callable[[str, Dict[str, Any], Dict[str, str]], Any]] = None,
        token_protector: Optional[Any] = None,
        auto_start_worker: bool = True,
        retry_jitter: bool = True,
    ):
        self.server_url = str(server_url or DEFAULT_SERVER_URL).strip().rstrip("/")
        self.enrollment_token = str(token or "")
        self.installation_token = ""
        self._token_protector = token_protector or DpapiTokenProtector()
        self.user_id = self._normalize_user(user_id)
        self.app_version = str(app_version or "")
        self.requested_enabled = _coerce_bool(enabled)
        self.enabled = self.requested_enabled
        self.consent_version = str(consent_version or "").strip()
        self.consent_recorded_at = str(consent_recorded_at or "").strip()
        self.heartbeat_seconds = _bounded_int(
            heartbeat_seconds, DEFAULT_HEARTBEAT_SECONDS, 10, 3600
        )
        self.batch_size = _bounded_int(batch_size, DEFAULT_BATCH_SIZE, 1, 200)
        self.max_pending = _bounded_int(
            max_pending, DEFAULT_MAX_PENDING, 100, 100000
        )
        self.timeout_seconds = _bounded_int(
            timeout_seconds, DEFAULT_TIMEOUT_SECONDS, 1, 30
        )
        self.max_backoff_seconds = _bounded_int(max_backoff_seconds, 300, 10, 3600)
        self.legacy_log_upload = _coerce_bool(legacy_log_upload)
        self._transport = transport or self._http_transport
        self._retry_jitter = _coerce_bool(retry_jitter)

        try:
            self.state_dir = os.path.abspath(
                os.fspath(state_dir or os.path.join("data", "telemetry"))
            )
        except (TypeError, ValueError, OSError):
            self.state_dir = ""
        self.client_id = ""
        self._db_path = (
            os.path.join(self.state_dir, "outbox.sqlite3") if self.state_dir else ""
        )
        self._installation_token_path = (
            os.path.join(self.state_dir, "installation_token.dpapi")
            if self.state_dir
            else ""
        )
        self._storage_ready = False
        self.disabled_reason = ""

        self._memory_queue: queue.Queue = queue.Queue(maxsize=1000)
        self._db_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        self._worker: Optional[threading.Thread] = None
        self._shutdown_deadline = 0.0
        self._started = False
        self._shutdown_started = False
        self._session_id: Optional[str] = None
        self._session_started_monotonic: Optional[float] = None
        self._current_feature = ""
        self._current_action = ""
        self._last_heartbeat = 0.0
        self._warned_missing_token = False

        if self.enabled and not valid_consent(
            self.consent_version, self.consent_recorded_at
        ):
            self.enabled = False
            self.disabled_reason = "missing_or_invalid_consent"
            _logger.warning(
                "[Telemetry] Disabled because explicit consent metadata is missing or invalid"
            )
        if self.enabled and not secure_telemetry_url(self.server_url):
            self.enabled = False
            self.disabled_reason = "insecure_server_url"
            _logger.warning(
                "[Telemetry] Disabled because remote telemetry requires HTTPS"
            )

        if not self.enabled:
            self._purge_existing_outbox(remove_consent=True)
            return

        try:
            self._prepare_storage()
        except Exception as exc:
            self.enabled = False
            self.disabled_reason = "storage_initialization_failed"
            self._storage_ready = False
            self.client_id = ""
            self._purge_existing_outbox(remove_consent=True)
            _logger.warning(
                "[Telemetry] Disabled because local storage initialization failed: %s",
                sanitize_exception_text(exc, limit=300),
            )
            return

        if auto_start_worker and self.enabled:
            self._start_worker()

    def _prepare_storage(self) -> None:
        if not self.state_dir:
            raise OSError("telemetry state path is unavailable")
        os.makedirs(self.state_dir, exist_ok=True)
        consent = {
            "version": self.consent_version,
            "recorded_at": self.consent_recorded_at,
        }
        marker_path = os.path.join(self.state_dir, "consent.json")
        previous = None
        try:
            with open(marker_path, "r", encoding="utf-8") as handle:
                previous = json.load(handle)
        except (OSError, ValueError, TypeError):
            previous = None
        if previous != consent:
            if not self._purge_existing_outbox(remove_consent=False):
                raise OSError("could not purge telemetry queued under previous consent")

        temp_path = f"{marker_path}.{uuid.uuid4().hex}.tmp"
        try:
            with open(temp_path, "w", encoding="utf-8") as handle:
                json.dump(consent, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, marker_path)
        finally:
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass

        self.client_id = self._load_or_create_client_id()
        self._load_installation_token_or_reset()
        self._initialize_db()
        self._validate_existing_queue_identity()
        self._storage_ready = True

    def _purge_existing_outbox(self, remove_consent: bool) -> bool:
        """Remove only known telemetry queue files without creating any state."""
        if not self.state_dir or not os.path.isdir(self.state_dir):
            return True
        success = True
        names = [
            "outbox.sqlite3",
            "outbox.sqlite3-wal",
            "outbox.sqlite3-shm",
            "pending_update.json",
        ]
        if remove_consent:
            names[0:0] = [
                "consent.json",
                "installation_token.dpapi",
                "client_id",
            ]
        for name in names:
            path = os.path.join(self.state_dir, name)
            try:
                if os.path.isfile(path) or os.path.islink(path):
                    os.remove(path)
            except OSError as exc:
                success = False
                _logger.warning(
                    "[Telemetry] Could not purge revoked telemetry state: %s",
                    sanitize_exception_text(exc, limit=300),
                )
        return success

    @property
    def token(self) -> str:
        """Compatibility view of the installation credential only."""
        with self._state_lock:
            return self.installation_token

    @staticmethod
    def _valid_installation_token(token: Any) -> bool:
        value = str(token or "")
        return 16 <= len(value) <= 8192 and not any(char.isspace() for char in value)

    def _load_installation_token_or_reset(self) -> None:
        if not self._installation_token_path or not os.path.exists(
            self._installation_token_path
        ):
            return
        try:
            with open(self._installation_token_path, "rb") as handle:
                protected = handle.read(1024 * 1024 + 1)
            if not protected or len(protected) > 1024 * 1024:
                raise ValueError("invalid protected installation credential size")
            plaintext = self._token_protector.unprotect(protected)
            if not isinstance(plaintext, (bytes, bytearray)):
                raise TypeError("token protector returned an invalid plaintext type")
            stored = json.loads(bytes(plaintext).decode("utf-8"))
            token = str(stored.get("installation_token") or "")
            stored_client_id = str(stored.get("client_id") or "")
            if stored_client_id != self.client_id or not self._valid_installation_token(
                token
            ):
                raise ValueError("protected installation credential is invalid")
            with self._state_lock:
                self.installation_token = token
        except Exception as exc:
            _logger.warning(
                "[Telemetry] Protected installation credential could not be read; "
                "resetting local telemetry identity: %s",
                sanitize_exception_text(exc, limit=300),
            )
            self._reset_local_identity()

    def _store_installation_token(self, token: Any) -> None:
        value = str(token or "")
        if not self._valid_installation_token(value):
            raise ValueError("registration returned an invalid installation credential")
        payload = _json_dumps(
            {"client_id": self.client_id, "installation_token": value}
        ).encode("utf-8")
        with self._state_lock:
            protected = self._token_protector.protect(payload)
            if not isinstance(protected, (bytes, bytearray)) or not protected:
                raise TypeError("token protector returned invalid protected data")
            temp_path = (
                f"{self._installation_token_path}.{uuid.uuid4().hex}.tmp"
            )
            try:
                with open(temp_path, "xb") as handle:
                    handle.write(bytes(protected))
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_path, self._installation_token_path)
                self.installation_token = value
            finally:
                try:
                    if os.path.exists(temp_path):
                        os.remove(temp_path)
                except OSError:
                    pass

    def _reset_local_identity(self) -> None:
        """Drop a broken credential and every event bound to its old identity."""
        names = [
            "installation_token.dpapi",
            "client_id",
            "outbox.sqlite3",
            "outbox.sqlite3-wal",
            "outbox.sqlite3-shm",
            "pending_update.json",
        ]
        success = True
        for name in names:
            path = os.path.join(self.state_dir, name)
            try:
                if os.path.isfile(path) or os.path.islink(path):
                    os.remove(path)
            except OSError:
                success = False
        if not success:
            raise OSError("could not reset invalid local telemetry identity")
        with self._state_lock:
            self.installation_token = ""
        self.client_id = self._load_or_create_client_id()

    def _validate_existing_queue_identity(self) -> None:
        if self.token:
            return
        with self._db_connection() as conn:
            first = conn.execute(
                "SELECT kind, payload FROM outbound ORDER BY id LIMIT 1"
            ).fetchone()
        if not first:
            return
        valid_leading_registration = False
        if first[0] == "register":
            try:
                payload = json.loads(first[1])
                valid_leading_registration = payload.get("client_id") == self.client_id
            except (TypeError, ValueError):
                valid_leading_registration = False
        if valid_leading_registration:
            return
        self._reset_local_identity()
        self._initialize_db()

    @staticmethod
    def _normalize_user(user_id: Any) -> str:
        value = str(user_id or "").strip()
        placeholders = {
            "",
            "None",
            "unknown",
            "已登录",
            "__LOGGED_IN__",
            "请填写当前用户姓名",
        }
        return value if value not in placeholders else "unknown"

    def _wire_user_id(self, user_id: Any = None) -> str:
        normalized = self._normalize_user(self.user_id if user_id is None else user_id)
        if normalized == "unknown":
            return f"unknown:{self.client_id}"
        return normalized

    def _load_or_create_client_id(self) -> str:
        path = os.path.join(self.state_dir, "client_id")
        try:
            with open(path, "r", encoding="ascii") as handle:
                existing = handle.read().strip()
            return str(uuid.UUID(existing))
        except (OSError, ValueError):
            generated = str(uuid.uuid4())
            temp_path = f"{path}.{uuid.uuid4().hex}.tmp"
            try:
                with open(temp_path, "w", encoding="ascii") as handle:
                    handle.write(generated)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_path, path)
            except OSError as exc:
                try:
                    if os.path.exists(temp_path):
                        os.remove(temp_path)
                except OSError:
                    pass
                raise OSError("could not persist a stable telemetry client id") from exc
            return generated

    def _initialize_db(self) -> None:
        with self._db_connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS outbound (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    dedupe_key TEXT NOT NULL UNIQUE,
                    payload TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt REAL NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    last_error TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_outbound_ready "
                "ON outbound(id, next_attempt)"
            )

    @contextmanager
    def _db_connection(self):
        conn = sqlite3.connect(self._db_path, timeout=5)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _start_worker(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._worker = threading.Thread(
            target=self._worker_loop,
            name="tb-telemetry-sender",
            daemon=True,
        )
        self._worker.start()

    def start(self) -> None:
        """Start the application/user session and enqueue ``app_started``."""
        if not self.enabled:
            return
        with self._state_lock:
            if self._started:
                return
            self._started = True
            self._shutdown_started = False
        self.start_session()
        self._queue_event("app_started", "app", "start", "succeeded")
        self._report_pending_update_result()

    def start_session(self) -> str:
        if not self.enabled:
            return ""
        with self._state_lock:
            if self._session_id:
                return self._session_id
            session_id = str(uuid.uuid4())
            self._session_id = session_id
            self._session_started_monotonic = time.monotonic()
            self._last_heartbeat = 0.0
            user_id = self._wire_user_id()
            now = utc_now()
            register_id = str(uuid.uuid4())
            self._enqueue(
                "register",
                {
                    "event_id": register_id,
                    "client_id": self.client_id,
                    "user_id": user_id,
                    "display_name": (
                        "待识别" if user_id.startswith("unknown:") else user_id
                    ),
                    "app_version": self.app_version,
                    "platform": platform.system(),
                    "platform_version": platform.release(),
                    "occurred_at": now,
                },
                register_id,
            )
            start_id = str(uuid.uuid4())
            self._enqueue(
                "session_start",
                {
                    "event_id": start_id,
                    "session_id": session_id,
                    "client_id": self.client_id,
                    "user_id": user_id,
                    "app_version": self.app_version,
                    "started_at": now,
                },
                start_id,
            )
            return session_id

    def end_session(self, reason: str = "normal_exit") -> None:
        with self._state_lock:
            session_id = self._session_id
            if not session_id:
                return
            user_id = self._wire_user_id()
            started = self._session_started_monotonic
            self._session_id = None
            self._session_started_monotonic = None
            self._current_feature = ""
            self._current_action = ""
        duration_ms = None
        if started is not None:
            duration_ms = max(0, int((time.monotonic() - started) * 1000))
        event_id = str(uuid.uuid4())
        self._enqueue(
            "session_end",
            {
                "event_id": event_id,
                "session_id": session_id,
                "client_id": self.client_id,
                "user_id": user_id,
                "app_version": self.app_version,
                "ended_at": utc_now(),
                "duration_ms": duration_ms,
                "reason": sanitize_text(reason, limit=80),
            },
            event_id,
        )

    def switch_user(self, user_id: str, restart_session: bool = True) -> None:
        """End the old user's session and optionally begin one for ``user_id``."""
        normalized = self._normalize_user(user_id)
        with self._state_lock:
            unchanged = normalized == self.user_id
            active = bool(self._session_id)
        if unchanged:
            return
        if active:
            self.end_session("user_changed")
        with self._state_lock:
            self.user_id = normalized
        if restart_session:
            self.start_session()

    def refresh_identity(self, user_id: Any = None, app_version: Any = None) -> None:
        with self._state_lock:
            if user_id is not None:
                self.user_id = self._normalize_user(user_id)
            if app_version is not None:
                self.app_version = str(app_version or "")

    def report_event(
        self,
        event_type: str,
        feature: str,
        action: str,
        status: str = "succeeded",
        duration_ms: Optional[int] = None,
        project_ref: Any = "",
        metadata: Optional[Dict[str, Any]] = None,
        event_id: Optional[str] = None,
    ) -> str:
        if not self.enabled:
            return ""
        if not self._started:
            self.start()
        return self._queue_event(
            event_type,
            feature,
            action,
            status,
            duration_ms,
            project_ref,
            metadata,
            event_id,
        )

    def _queue_event(
        self,
        event_type: str,
        feature: str,
        action: str,
        status: str = "succeeded",
        duration_ms: Optional[int] = None,
        project_ref: Any = "",
        metadata: Optional[Dict[str, Any]] = None,
        event_id: Optional[str] = None,
    ) -> str:
        session_id = self.start_session()
        event_id = event_id or str(uuid.uuid4())
        normalized_status = sanitize_text(status, limit=40)
        feature = sanitize_text(feature, limit=80)
        action = sanitize_text(action, limit=120)
        if normalized_status in {"started", "running", "in_progress"}:
            self.set_current_activity(feature, action)
        elif normalized_status in {
            "succeeded",
            "failed",
            "cancelled",
            "completed",
            "partial",
            "skipped",
        }:
            self.clear_current_activity(feature)
        with self._state_lock:
            user_id = self._wire_user_id()
            app_version = self.app_version
        payload = {
            "event_id": event_id,
            "session_id": session_id,
            "client_id": self.client_id,
            "user_id": user_id,
            "app_version": app_version,
            "event_type": sanitize_text(event_type, limit=100),
            "feature": feature,
            "action": action,
            "status": normalized_status,
            "occurred_at": utc_now(),
            "duration_ms": max(0, int(duration_ms)) if duration_ms is not None else None,
            "project_ref": safe_project_ref(project_ref),
            "metadata": sanitize_metadata(metadata or {}),
        }
        self._enqueue("events", payload, event_id)
        return event_id

    def report_error(
        self,
        error: Any,
        feature: str,
        action: str,
        error_code: str = "CLIENT_ERROR",
        metadata: Optional[Dict[str, Any]] = None,
        stack: Optional[str] = None,
        event_id: Optional[str] = None,
    ) -> str:
        if not self.enabled:
            return ""
        if not self._started:
            self.start()
        session_id = self.start_session()
        event_id = event_id or str(uuid.uuid4())
        if isinstance(error, BaseException):
            error_type = type(error).__name__
            message = str(error)
            if stack is None:
                stack = "".join(
                    traceback.format_exception(type(error), error, error.__traceback__)
                )
        else:
            error_type = "ClientError"
            message = str(error)
        with self._state_lock:
            user_id = self._wire_user_id()
            app_version = self.app_version
        payload = {
            "event_id": event_id,
            "session_id": session_id,
            "client_id": self.client_id,
            "user_id": user_id,
            "app_version": app_version,
            "error_code": sanitize_text(error_code, limit=80),
            "error_type": sanitize_text(error_type, limit=120),
            "message": sanitize_exception_text(message, limit=2000),
            "stack_trace": sanitize_exception_stack(stack or ""),
            "feature": sanitize_text(feature, limit=80),
            "action": sanitize_text(action, limit=120),
            "occurred_at": utc_now(),
            "metadata": sanitize_metadata(metadata or {}),
        }
        self._enqueue("errors", payload, event_id)
        return event_id

    def report_legacy_log(self, content: str, log_type: str = "info") -> None:
        if not self.enabled or not self.legacy_log_upload:
            return
        with self._state_lock:
            user_id = self._wire_user_id()
            app_version = self.app_version
        log_id = str(uuid.uuid4())
        self._enqueue(
            "legacy_logs",
            {
                "event_id": log_id,
                "user_id": user_id,
                "log_type": sanitize_text(log_type, limit=20),
                "content": sanitize_text(content, limit=2000),
                "app_version": app_version,
            },
            log_id,
        )

    def set_current_activity(self, feature: str, action: str) -> None:
        with self._state_lock:
            self._current_feature = sanitize_text(feature, limit=80)
            self._current_action = sanitize_text(action, limit=120)

    def clear_current_activity(self, feature: str = "", action: str = "") -> None:
        with self._state_lock:
            if feature and self._current_feature != feature:
                return
            if action and self._current_action != action:
                return
            self._current_feature = ""
            self._current_action = ""

    def record_pending_update(self, version: str) -> None:
        if not self.enabled:
            return
        marker = os.path.join(self.state_dir, "pending_update.json")
        payload = {"version": sanitize_text(version, limit=80), "created_at": utc_now()}
        temp = f"{marker}.{uuid.uuid4().hex}.tmp"
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, marker)
        except OSError as exc:
            _logger.debug("[Telemetry] Could not write update marker: %s", exc)

    def _report_pending_update_result(self) -> None:
        marker = os.path.join(self.state_dir, "pending_update.json")
        try:
            with open(marker, "r", encoding="utf-8") as handle:
                pending = json.load(handle)
        except (OSError, ValueError):
            return
        target = str(pending.get("version") or "")
        status = "succeeded" if target and target == self.app_version else "failed"
        self._queue_event(
            "update_installed",
            "update",
            "install",
            status,
            metadata={"target_version": target, "installed_version": self.app_version},
        )
        try:
            os.remove(marker)
        except OSError:
            pass

    def _queue_heartbeat(self) -> None:
        with self._state_lock:
            session_id = self._session_id
            if not session_id:
                return
            payload = {
                "session_id": session_id,
                "client_id": self.client_id,
                "user_id": self._wire_user_id(),
                "app_version": self.app_version,
                "occurred_at": utc_now(),
                "current_feature": self._current_feature,
                "current_action": self._current_action,
            }
        self._enqueue("heartbeat", payload, f"heartbeat:{session_id}")

    def _enqueue(self, kind: str, payload: Dict[str, Any], dedupe_key: str) -> None:
        if not self.enabled or not self._storage_ready:
            return
        item = {
            "kind": kind,
            "dedupe_key": dedupe_key,
            "payload": sanitize_metadata(payload),
        }
        try:
            self._memory_queue.put_nowait(item)
            self._wake_event.set()
        except queue.Full:
            _logger.warning(
                "[Telemetry] In-memory queue full; dropped newest %s item", kind
            )

    def _persist_pending_items(self) -> int:
        if not self._storage_ready:
            return 0
        persisted = 0
        while True:
            try:
                item = self._memory_queue.get_nowait()
            except queue.Empty:
                break
            try:
                self._persist_one(item)
                persisted += 1
            except Exception as exc:
                _logger.warning("[Telemetry] Could not persist event: %s", sanitize_text(exc))
            finally:
                self._memory_queue.task_done()
        return persisted

    def _persist_one(self, item: Dict[str, Any]) -> None:
        with self._db_lock, self._db_connection() as conn:
            exists = conn.execute(
                "SELECT 1 FROM outbound WHERE dedupe_key = ?",
                (item["dedupe_key"],),
            ).fetchone()
            if not exists:
                count = conn.execute("SELECT COUNT(*) FROM outbound").fetchone()[0]
                while count >= self.max_pending:
                    victim = conn.execute(
                        "SELECT id FROM outbound "
                        "ORDER BY CASE kind "
                        "WHEN 'heartbeat' THEN 0 WHEN 'legacy_logs' THEN 1 "
                        "WHEN 'events' THEN 2 ELSE 3 END, id LIMIT 1"
                    ).fetchone()
                    if not victim:
                        break
                    conn.execute("DELETE FROM outbound WHERE id = ?", (victim[0],))
                    count -= 1
                    _logger.warning(
                        "[Telemetry] Persistent queue full; dropped oldest low-priority item"
                    )
            conn.execute(
                """
                INSERT INTO outbound(kind, dedupe_key, payload, attempts, next_attempt, created_at)
                VALUES (?, ?, ?, 0, 0, ?)
                ON CONFLICT(dedupe_key) DO UPDATE SET
                    payload = excluded.payload,
                    next_attempt = MIN(outbound.next_attempt, excluded.next_attempt)
                """,
                (
                    item["kind"],
                    item["dedupe_key"],
                    _json_dumps(item["payload"]),
                    time.time(),
                ),
            )

    def _worker_loop(self) -> None:
        while True:
            self._persist_pending_items()
            now = time.monotonic()
            with self._state_lock:
                has_session = bool(self._session_id)
            if has_session and now - self._last_heartbeat >= self.heartbeat_seconds:
                self._last_heartbeat = now
                self._queue_heartbeat()
                self._persist_pending_items()

            can_send = self.enabled and bool(
                self.token or self.enrollment_token
            ) and bool(self.server_url)
            if (
                self.enabled
                and not self.token
                and not self.enrollment_token
                and not self._warned_missing_token
            ):
                _logger.warning(
                    "[Telemetry] No enrollment or installation credential is available; "
                    "events remain in the local outbox"
                )
                self._warned_missing_token = True
            try:
                sent_or_attempted = self._process_once() if can_send else False
            except Exception as exc:
                self.enabled = False
                self.disabled_reason = "runtime_storage_or_queue_failure"
                _logger.warning(
                    "[Telemetry] Sender stopped after a local queue failure: %s",
                    sanitize_exception_text(exc, limit=300),
                )
                break

            if self._stop_event.is_set():
                self._persist_pending_items()
                if not can_send or self.pending_count() == 0:
                    break
                if self._shutdown_deadline and time.monotonic() >= self._shutdown_deadline:
                    break

            if not sent_or_attempted:
                self._wake_event.wait(0.5)
                self._wake_event.clear()

    def _process_once(self) -> bool:
        if not self._storage_ready:
            return False
        now_epoch = time.time()
        with self._db_lock, self._db_connection() as conn:
            first = conn.execute(
                "SELECT id, kind, payload, attempts, next_attempt "
                "FROM outbound ORDER BY id LIMIT 1"
            ).fetchone()
            if not first or first[4] > now_epoch:
                return False
            rows = [first]
            if first[1] in {"events", "errors", "legacy_logs"}:
                candidates = conn.execute(
                    "SELECT id, kind, payload, attempts, next_attempt FROM outbound "
                    "WHERE id > ? ORDER BY id LIMIT ?",
                    (first[0], self.batch_size - 1),
                ).fetchall()
                for candidate in candidates:
                    if candidate[1] != first[1] or candidate[4] > now_epoch:
                        break
                    rows.append(candidate)

        kind = first[1]
        with self._state_lock:
            installation_token = self.installation_token
            send_token = (
                installation_token or self.enrollment_token
                if kind == "register"
                else installation_token
            )
        if not send_token:
            return False
        endpoint = self._ENDPOINTS[kind]
        decoded = [json.loads(row[2]) for row in rows]
        if kind == "events":
            request_payload = {"events": decoded}
        elif kind == "errors":
            request_payload = {"errors": decoded}
        elif kind == "legacy_logs":
            request_payload = {"logs": decoded}
        else:
            request_payload = decoded[0]

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {send_token}",
            "X-Client-ID": self.client_id,
            "User-Agent": f"TB-V3/{self.app_version or 'unknown'}",
        }
        try:
            result = self._transport(endpoint, request_payload, headers)
            if kind == "register":
                data = result.get("data") if isinstance(result, dict) else None
                issued_token = (
                    data.get("installation_token") if isinstance(data, dict) else None
                )
                if issued_token:
                    self._store_installation_token(issued_token)
                elif not installation_token:
                    raise ValueError(
                        "registration response did not include an installation credential"
                    )
        except Exception as exc:
            attempts = max(row[3] for row in rows) + 1
            delay = min(self.max_backoff_seconds, 2 ** min(attempts, 10))
            if self._retry_jitter:
                delay *= random.uniform(0.8, 1.2)
            error_text = sanitize_exception_text(exc, limit=500)
            ids = [row[0] for row in rows]
            placeholders = ",".join("?" for _ in ids)
            with self._db_lock, self._db_connection() as conn:
                conn.execute(
                    f"UPDATE outbound SET attempts = attempts + 1, next_attempt = ?, "
                    f"last_error = ? WHERE id IN ({placeholders})",
                    [time.time() + delay, error_text, *ids],
                )
            _logger.debug(
                "[Telemetry] Delivery failed for %s; retry scheduled: %s",
                kind,
                error_text,
            )
            return True

        ids = [row[0] for row in rows]
        placeholders = ",".join("?" for _ in ids)
        with self._db_lock, self._db_connection() as conn:
            conn.execute(f"DELETE FROM outbound WHERE id IN ({placeholders})", ids)
        return True

    def _http_transport(
        self, endpoint: str, payload: Dict[str, Any], headers: Dict[str, str]
    ) -> Dict[str, Any]:
        if not secure_telemetry_url(self.server_url):
            raise ValueError("remote telemetry requires HTTPS")
        request = urllib.request.Request(
            f"{self.server_url}{endpoint}",
            data=_json_dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
            body = response.read()
            if not body:
                return {}
            return json.loads(body.decode("utf-8"))

    def pending_count(self) -> int:
        if not self._storage_ready:
            return self._memory_queue.qsize()
        with self._db_lock, self._db_connection() as conn:
            stored = conn.execute("SELECT COUNT(*) FROM outbound").fetchone()[0]
        return stored + self._memory_queue.qsize()

    def flush_once(self) -> bool:
        """Persist the memory queue and make at most one delivery attempt.

        This is primarily useful for deterministic tests and diagnostics; GUI
        code should rely on the background worker.
        """
        self._persist_pending_items()
        if self.enabled and (self.token or self.enrollment_token) and self.server_url:
            return self._process_once()
        return False

    def shutdown(self, reason: str = "normal_exit", timeout: float = 3.0) -> None:
        with self._state_lock:
            if self._shutdown_started:
                return
            self._shutdown_started = True
        if self._started:
            self._queue_event("app_exited", "app", "exit", "succeeded")
        self.end_session(reason)
        self._shutdown_deadline = time.monotonic() + max(0.0, timeout)
        self._stop_event.set()
        self._wake_event.set()
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=max(0.0, timeout))
        else:
            self._persist_pending_items()


def format_unhandled_exception(
    exc_type: type, exc_value: BaseException, exc_tb: Any
) -> str:
    return "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
