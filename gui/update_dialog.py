"""
文件功能概述：软件升级检测与更新弹窗
详细简介：
提供后台升级检测线程、下载线程、以及升级提醒弹窗。
升级流程：启动后异步检测 -> 发现新版本弹窗提醒 -> 用户点击更新 -> 显示下载进度
      -> 自动覆盖安装 -> 自动重启到新版本。
作者：余越
开发日期：2026-04-11
"""

import os
import sys
import logging
import shutil
import tempfile
import subprocess
import time
import re

from utils.update_integrity import (
    extract_upgrade_zip,
    safe_upgrade_download_path,
    verify_or_remove_upgrade,
)

from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QProgressBar,
    QSizePolicy,
    QApplication,
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QFont

logger = logging.getLogger("TB_Auto")


class UpdateCheckWorker(QThread):
    """后台检测升级的线程"""

    update_available = Signal(dict)
    no_update = Signal()
    check_failed = Signal(str)

    def run(self):
        try:
            from utils.backend_client import get_backend_client

            result = get_backend_client().check_update()
            if result:
                self.update_available.emit(result)
            else:
                self.no_update.emit()
        except Exception as e:
            self.check_failed.emit(str(e))


class DownloadWorker(QThread):
    """后台下载升级包的线程"""

    progress = Signal(int, int)
    download_finished = Signal(str)
    download_failed = Signal(str)

    def __init__(self, url, save_dir=None, parent=None):
        super().__init__(parent)
        self.url = url
        self.save_dir = save_dir or os.path.join(
            os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.getcwd(),
            "data",
            "update",
        )

    def run(self):
        import urllib.request

        try:
            os.makedirs(self.save_dir, exist_ok=True)
            save_path = safe_upgrade_download_path(self.url, self.save_dir)

            req = urllib.request.Request(self.url)
            with urllib.request.urlopen(req, timeout=180) as resp:
                total = int(resp.headers.get("Content-Length", 0))
                downloaded = 0
                chunk_size = 65536

                with open(save_path, "wb") as f:
                    while True:
                        chunk = resp.read(chunk_size)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        self.progress.emit(downloaded, total)

            self.download_finished.emit(save_path)
        except Exception as e:
            self.download_failed.emit(str(e))


class UpdateDialog(QDialog):
    """升级提醒弹窗：下载、安装、自动重启。"""

    def __init__(self, update_info: dict, parent=None):
        super().__init__(parent)
        self.update_info = update_info
        self.download_worker = None
        self._downloaded_path = None
        self._download_started_at = None
        self._target_exe_name = None

        self.setWindowTitle("发现新版本")
        self.setFixedSize(460, 380)
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.setModal(False)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(25, 20, 25, 20)
        layout.setSpacing(12)

        header = QHBoxLayout()
        icon_label = QLabel("🚀")
        icon_label.setFont(QFont("Segoe UI Emoji", 28))
        header.addWidget(icon_label)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_label = QLabel("发现新版本")
        title_label.setFont(QFont("Microsoft YaHei", 16, QFont.Bold))
        title_col.addWidget(title_label)

        ver = self.update_info.get("version", "")
        created = self.update_info.get("created_at", "")
        sub_text = f"<span style='color:#0d6efd; font-weight:bold;'>{ver}</span>"
        if created:
            sub_text += f"  <span style='color:#999; font-size:12px;'>发布于 {created}</span>"
        sub_label = QLabel(sub_text)
        sub_label.setTextFormat(Qt.RichText)
        title_col.addWidget(sub_label)

        header.addLayout(title_col)
        header.addStretch()
        layout.addLayout(header)

        line = QLabel()
        line.setFixedHeight(1)
        line.setStyleSheet("background-color: #e5e7eb;")
        layout.addWidget(line)

        notes_title = QLabel("📋 更新说明")
        notes_title.setFont(QFont("Microsoft YaHei", 11, QFont.Bold))
        notes_title.setStyleSheet("color: #374151;")
        layout.addWidget(notes_title)

        notes = self.update_info.get("release_notes", "暂无说明")
        notes_label = QLabel(notes)
        notes_label.setWordWrap(True)
        notes_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        notes_label.setStyleSheet(
            """
            QLabel {
                background-color: #f9fafb;
                border: 1px solid #e5e7eb;
                border-radius: 6px;
                padding: 10px 12px;
                color: #4b5563;
                font-size: 13px;
                line-height: 1.6;
            }
            """
        )
        layout.addWidget(notes_label, stretch=1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(18)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%v%")
        self.progress_bar.setStyleSheet(
            """
            QProgressBar {
                border: 1px solid #d1d5db;
                border-radius: 9px;
                background-color: #f3f4f6;
                text-align: center;
                font-size: 11px;
                color: #374151;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #3b82f6, stop:1 #2563eb);
                border-radius: 9px;
            }
            """
        )
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        self.progress_text = QLabel("")
        self.progress_text.setStyleSheet("color: #6b7280; font-size: 12px;")
        self.progress_text.setAlignment(Qt.AlignCenter)
        self.progress_text.hide()
        layout.addWidget(self.progress_text)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(12)

        self.btn_skip = QPushButton("暂不更新")
        self.btn_skip.setFixedSize(110, 36)
        self.btn_skip.setCursor(Qt.PointingHandCursor)
        self.btn_skip.setStyleSheet(
            """
            QPushButton {
                background-color: #f3f4f6;
                border: 1px solid #d1d5db;
                border-radius: 6px;
                color: #4b5563;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #e5e7eb; }
            """
        )
        self.btn_skip.clicked.connect(self._skip_update)

        self.btn_update = QPushButton("⬇️ 立即更新")
        self.btn_update.setFixedSize(140, 36)
        self.btn_update.setCursor(Qt.PointingHandCursor)
        self.btn_update.setStyleSheet(
            """
            QPushButton {
                background-color: #2563eb;
                border: none;
                border-radius: 6px;
                color: white;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #1d4ed8; }
            QPushButton:pressed { background-color: #1e40af; }
            QPushButton:disabled {
                background-color: #93c5fd;
                color: #dbeafe;
            }
            """
        )
        self.btn_update.clicked.connect(self._start_download)

        self.btn_open_folder = QPushButton("📂 打开下载目录")
        self.btn_open_folder.setFixedSize(140, 36)
        self.btn_open_folder.setCursor(Qt.PointingHandCursor)
        self.btn_open_folder.setStyleSheet(
            """
            QPushButton {
                background-color: #059669;
                border: none;
                border-radius: 6px;
                color: white;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #047857; }
            """
        )
        self.btn_open_folder.clicked.connect(self._open_download_folder)
        self.btn_open_folder.hide()

        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_skip)
        btn_layout.addWidget(self.btn_update)
        btn_layout.addWidget(self.btn_open_folder)
        layout.addLayout(btn_layout)

        self.setStyleSheet("UpdateDialog { background-color: #ffffff; }")

    def _start_download(self):
        url = self.update_info.get("download_url", "")
        if not url:
            self._report_error("下载链接为空", "UPDATE_URL_MISSING")
            self.progress_text.setText("❌ 下载链接为空")
            self.progress_text.show()
            return

        if not getattr(sys, "frozen", False):
            self._report_event("update_download_cancelled", "download", "cancelled")
            self.progress_text.setText("⚠️ 开发环境不执行自动更新，请在打包版中测试")
            self.progress_text.show()
            return

        self.btn_update.setEnabled(False)
        self.btn_update.setText("下载中...")
        self.btn_skip.setEnabled(False)
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.progress_text.setText("正在连接服务器...")
        self.progress_text.show()
        self._download_started_at = time.monotonic()
        self._report_event("update_download_started", "download", "started")

        self.download_worker = DownloadWorker(url)
        self.download_worker.progress.connect(self._on_progress)
        self.download_worker.download_finished.connect(self._on_download_finished)
        self.download_worker.download_failed.connect(self._on_download_failed)
        self.download_worker.start()

    def _on_progress(self, downloaded, total):
        if total > 0:
            pct = int(downloaded * 100 / total)
            self.progress_bar.setValue(pct)
            mb_done = downloaded / (1024 * 1024)
            mb_total = total / (1024 * 1024)
            self.progress_text.setText(f"下载中... {mb_done:.1f} MB / {mb_total:.1f} MB")
        else:
            mb_done = downloaded / (1024 * 1024)
            self.progress_text.setText(f"下载中... {mb_done:.1f} MB")

    def _on_download_finished(self, path):
        expected_sha256 = self.update_info.get("sha256", "")
        try:
            integrity = verify_or_remove_upgrade(path, expected_sha256)
        except Exception as exc:
            self._report_event(
                "update_download_failed",
                "download",
                "failed",
                duration_ms=self._download_duration_ms(),
                metadata={"verified": False, "sha256_provided": bool(expected_sha256)},
            )
            self._report_error(exc, "UPDATE_INTEGRITY_CHECK_FAILED", action="download")
            self.progress_text.setText("❌ 升级包完整性校验失败，已取消安装")
            self.btn_update.setEnabled(True)
            self.btn_update.setText("⬇️ 重试下载")
            self.btn_skip.setEnabled(True)
            logger.error("升级包完整性校验失败，已删除临时文件")
            return

        self._downloaded_path = path
        self.progress_bar.setValue(100)
        logger.info("升级包下载完成并已执行完整性检查")
        self._report_event(
            "update_downloaded",
            "download",
            "succeeded",
            duration_ms=self._download_duration_ms(),
            metadata={
                "response_size": os.path.getsize(path) if os.path.exists(path) else 0,
                "verified": integrity.verified,
                "sha256_provided": integrity.provided,
            },
        )

        try:
            self.progress_text.setText("✅ 下载完成，正在准备安装...")
            source_dir = self._prepare_update_source(path)
            self.progress_text.setText("✅ 安装准备完成，正在重启应用...")
            self._launch_updater_and_restart(source_dir)
        except Exception as e:
            self._report_event("update_install_failed", "install", "failed")
            self._report_error(e, "UPDATE_INSTALL_FAILED", action="install")
            self.progress_text.setText(f"❌ 自动安装失败: {e}")
            self.btn_update.setEnabled(True)
            self.btn_update.setText("⬇️ 重试更新")
            self.btn_skip.setEnabled(True)
            self.btn_open_folder.show()
            logger.error(f"自动更新失败: {e}")

    def _on_download_failed(self, err):
        self._report_event(
            "update_download_failed",
            "download",
            "failed",
            duration_ms=self._download_duration_ms(),
        )
        self._report_error(err, "UPDATE_DOWNLOAD_FAILED", action="download")
        self.progress_text.setText(f"❌ 下载失败: {err}")
        self.btn_update.setEnabled(True)
        self.btn_update.setText("⬇️ 重试下载")
        self.btn_skip.setEnabled(True)
        logger.error(f"升级包下载失败: {err}")

    def _open_download_folder(self):
        if self._downloaded_path and os.path.exists(self._downloaded_path):
            folder = os.path.dirname(self._downloaded_path)
            os.startfile(folder)

    def _skip_update(self):
        self._report_event("update_cancelled", "prompt", "cancelled")
        self.reject()

    def _download_duration_ms(self):
        if self._download_started_at is None:
            return None
        return max(0, int((time.monotonic() - self._download_started_at) * 1000))

    def _report_event(self, event_type, action, status, **kwargs):
        try:
            from utils.backend_client import get_backend_client

            metadata = kwargs.pop("metadata", {})
            metadata["target_version"] = self.update_info.get("version", "")
            get_backend_client().report_event(
                event_type,
                "update",
                action,
                status,
                metadata=metadata,
                **kwargs,
            )
        except Exception:
            pass

    def _report_error(self, error, error_code, action="download"):
        try:
            from utils.backend_client import get_backend_client

            get_backend_client().report_error(
                error,
                "update",
                action,
                error_code=error_code,
                metadata={"target_version": self.update_info.get("version", "")},
            )
        except Exception:
            pass

    def _prepare_update_source(self, package_path):
        """解压 zip 并定位包含目标版本 EXE 的可覆盖更新根目录。"""
        if not package_path.lower().endswith(".zip"):
            raise Exception("当前仅支持 zip 升级包，请在后台上传 zip 包")

        if not os.path.exists(package_path):
            raise Exception("升级包文件不存在")

        temp_dir = tempfile.mkdtemp(prefix="tb_auto_update_")
        try:
            extract_upgrade_zip(package_path, temp_dir)
            exe_name = self._expected_update_executable_name()
            self._target_exe_name = exe_name

            direct_candidate = os.path.join(temp_dir, exe_name)
            if os.path.isfile(direct_candidate):
                return temp_dir

            for root, _, files in os.walk(temp_dir):
                if exe_name in files:
                    # Do not interpolate an archive-controlled directory name
                    # into the updater batch file. Copy it to a trusted random
                    # staging path first.
                    trusted_source = tempfile.mkdtemp(prefix="tb_update_source_")
                    try:
                        shutil.copytree(root, trusted_source, dirs_exist_ok=True)
                    except Exception:
                        shutil.rmtree(trusted_source, ignore_errors=True)
                        raise
                    shutil.rmtree(temp_dir, ignore_errors=True)
                    return trusted_source

            raise Exception(
                f"升级包中未找到目标可执行文件 {exe_name}，请确认 zip 内包含完整发布目录"
            )
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise

    def _expected_update_executable_name(self):
        """Derive the target EXE name from the server-issued release version."""
        version = str(self.update_info.get("version") or "").strip()
        if not version:
            raise Exception("新版本号为空，无法识别升级包中的可执行文件")
        if re.fullmatch(r"[A-Za-z0-9._-]+", version) is None:
            raise Exception("新版本号包含非法字符，已取消安装")
        return f"{version}.exe"

    def _launch_updater_and_restart(self, source_dir):
        """生成批处理脚本：应用更新、更新本地版本号、启动新程序、自动退出当前程序。"""
        current_exe = sys.executable
        install_dir = os.path.dirname(current_exe)
        exe_name = self._target_exe_name or os.path.basename(current_exe)
        new_version = self.update_info.get("version", "").strip()

        if not new_version:
            raise Exception("新版本号为空，无法执行自动更新")

        self._report_event("update_install_started", "install", "started")
        try:
            from utils.backend_client import get_backend_client

            get_backend_client().record_pending_update(new_version)
        except Exception:
            pass

        script_dir = tempfile.mkdtemp(prefix="tb_updater_")
        bat_path = os.path.join(script_dir, "apply_update.bat")

        dst_config_path = os.path.join(install_dir, "config", "config.yaml")
        ps_cmd = (
            "$p='{p}'; "
            "if (Test-Path $p) {{ "
            "$c=Get-Content $p -Raw -Encoding UTF8; "
            "$c=[regex]::Replace($c,'(?m)^(\\s*version\\s*:\\s*).*$','$1{ver}'); "
            "Set-Content $p $c -Encoding UTF8 }}"
        ).format(p=dst_config_path.replace("'", "''"), ver=new_version.replace("'", "''"))

        bat_content = f'''@echo off
setlocal
chcp 65001 >nul
set "SRC={source_dir}"
set "DST={install_dir}"
set "EXE={exe_name}"

timeout /t 2 /nobreak >nul

robocopy "%SRC%" "%DST%" /E /R:2 /W:1 /NFL /NDL /NJH /NJS /NP /XD "data" "config" >nul

powershell -NoProfile -ExecutionPolicy Bypass -Command "{ps_cmd}"

start "" "%DST%\\%EXE%"
del "%~f0"
'''

        with open(bat_path, "w", encoding="utf-8") as f:
            f.write(bat_content)

        subprocess.Popen(["cmd", "/c", bat_path], close_fds=True)
        logger.info("已启动更新器，应用即将自动重启")

        app = QApplication.instance()
        if app:
            QTimer.singleShot(300, app.quit)
        self.accept()
