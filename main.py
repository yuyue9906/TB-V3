

"""
文件功能概述：项目的主入口与图形用户界面 (GUI) 控制中心
详细简介：
基于 PySide6 构建了带有日志同步、路径选择和任务调度的主窗口，
负责启动异步 Worker 线程并响应各类事件以展示实时自动化进度。
作者：余越
开发日期：2026-03-18
"""


import sys
import os
import time
import threading
import yaml
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, 
                               QHBoxLayout, QPushButton, QTextEdit, QLabel, QProgressBar, QDateEdit, 
                               QFileDialog, QLineEdit, QDialog, QFrame, QScrollArea, QSizePolicy,
                               QStackedWidget, QMessageBox, QToolButton)
from PySide6.QtCore import Qt, QDate, QThread, Signal, QEvent, QTimer
from PySide6.QtGui import QIcon, QFont, QColor, QFontMetrics, QKeySequence, QShortcut, QTextCharFormat
from gui.worker import AutoWorker
from gui.upload_widget import UploadWidget
from gui.upload_worker import UploadWorker
from gui.software_change_widget import SoftwareChangeWidget
from gui.software_change_worker import SoftwareChangeWorker
from playwright.sync_api import sync_playwright
from utils.logger import setup_logger, LogSignal, GuiLogHandler
from gui.update_dialog import UpdateCheckWorker, UpdateDialog
from utils.backend_client import get_backend_client, reset_backend_client
from utils.telemetry import classify_activity_step, safe_project_ref
import logging

# 初始化日志配置
logger = setup_logger()

class TaskResultDialog(QDialog):
    """
    下载完成后的统计结果模态弹窗组件 (紧凑版)
    """
    def __init__(self, parent=None, task_stats=None):
        super().__init__(parent)
        self.task_stats = task_stats or []
        self.setup_ui()

    def get_greeting(self):
        """根据当前时间生成问候语"""
        from datetime import datetime
        hour = datetime.now().hour
        weekday = datetime.now().weekday()
        
        if weekday >= 5:
            return "周末好"
        elif hour < 12:
            return "上午好"
        elif hour < 18:
            return "下午好"
        else:
            return "晚上好"

    def update_login_status(self):
        """更新右上角登录状态按钮的显示文本"""
        from config.settings import settings
        username = settings.get('user.name', None)
        
        if username:
            greeting = self.get_greeting()
            # 保存原本的文本，用于悬停效果恢复
            self._current_greeting_text = f"👤 {greeting}，{username}"
            self.btn_login.setText(self._current_greeting_text)
            self.btn_login.setStyleSheet("""
                QPushButton {
                    background-color: #e8f4f8;
                    border: 1px solid #b6e0fe;
                    border-radius: 4px;
                    padding: 5px 15px;
                    color: #0d6efd;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #dc3545 !important;
                    border: 1px solid #dc3545 !important;
                    color: white !important;
                }
            """)
            
            # 安装事件过滤器以实现文字在悬停时的动态改变
            # 先移除可能存在的旧过滤器，防止重复安装
            self.btn_login.removeEventFilter(self)
            self.btn_login.installEventFilter(self)
            
            # 必须开启鼠标追踪，否则 hover 事件可能不灵敏
            self.btn_login.setAttribute(Qt.WA_Hover, True)
            
        else:
            self.btn_login.setText("🔒 未登录 (点击登录)")
            # 移除可能存在的事件过滤器，防止未登录状态下被错误修改文字
            self.btn_login.removeEventFilter(self)
            self.btn_login.setStyleSheet("""
                QPushButton {
                    background-color: #fff3cd;
                    border: 1px solid #ffeeba;
                    border-radius: 4px;
                    padding: 5px 15px;
                    color: #856404;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #ffe8a1;
                }
            """)

    def setup_ui(self):
        self.setWindowTitle("任务执行结果")
        self.setFixedSize(350, 250)  # 缩小弹窗尺寸
        self.setWindowFlags(self.windowFlags() | Qt.Dialog)
        self.setModal(True)
        
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(15, 15, 15, 15)
        main_layout.setSpacing(10)
        
        # 1. 统计区域
        total = len(self.task_stats)
        success = sum(1 for stat in self.task_stats if stat.get("status") == "成功")
        skipped = sum(1 for stat in self.task_stats if stat.get("status") == "跳过")
        failed = total - success - skipped
        
        title_label = QLabel(f"今日共计匹配到 {total} 个项目")
        title_label.setFont(QFont("Microsoft YaHei", 11, QFont.Bold))
        title_label.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(title_label)
        
        counts_layout = QHBoxLayout()
        success_label = QLabel(f"✅ 成功: {success}")
        success_label.setStyleSheet("color: #28a745; font-weight: bold;")
        success_label.setAlignment(Qt.AlignCenter)
        
        skipped_label = QLabel(f"⏭️ 跳过: {skipped}")
        skipped_label.setStyleSheet("color: #6c757d; font-weight: bold;")
        skipped_label.setAlignment(Qt.AlignCenter)
        
        failed_label = QLabel(f"❌ 失败: {failed}")
        failed_label.setStyleSheet("color: #dc3545; font-weight: bold;")
        failed_label.setAlignment(Qt.AlignCenter)
        
        counts_layout.addWidget(success_label)
        counts_layout.addWidget(skipped_label)
        counts_layout.addWidget(failed_label)
        main_layout.addLayout(counts_layout)
        
        # 分割线
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        main_layout.addWidget(line)
        
        # 2. 详情列表区域 (紧凑文本列表)
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setStyleSheet("""
            QScrollArea {
                border: 1px solid #dee2e6;
                border-radius: 4px;
                background-color: #f8f9fa;
            }
            QWidget#listWidget {
                background-color: #f8f9fa;
            }
        """)
        
        list_widget = QWidget()
        list_widget.setObjectName("listWidget")
        list_layout = QVBoxLayout(list_widget)
        list_layout.setSpacing(5)
        list_layout.setContentsMargins(5, 5, 5, 5)
        
        for stat in self.task_stats:
            status = stat.get("status")
            folder_name = stat.get("folder", "未创建")
            
            if status == "成功":
                icon = "✅"
                item_label = QLabel(f"{icon} {folder_name}")
                item_label.setStyleSheet("color: #333333; font-size: 13px; font-family: 'Microsoft YaHei';")
            elif status == "跳过":
                icon = "⏭️"
                reason = stat.get("error", "未知原因")
                time_info = stat.get("time", "")
                time_str = f" [{time_info}]" if time_info else ""
                item_label = QLabel(f"{icon} {folder_name}{time_str} (跳过: {reason})")
                item_label.setStyleSheet("color: #6c757d; font-size: 13px; font-family: 'Microsoft YaHei';")
            else:
                icon = "❌"
                error_msg = stat.get("error", "未知错误")
                item_label = QLabel(f"{icon} {folder_name} ({error_msg})")
                item_label.setStyleSheet("color: #dc3545; font-size: 13px; font-family: 'Microsoft YaHei';")
                
            list_layout.addWidget(item_label)
            
        list_layout.addStretch()
        scroll_area.setWidget(list_widget)
        main_layout.addWidget(scroll_area)
        
        # 3. 底部按钮
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        self.ok_btn = QPushButton("确认")
        self.ok_btn.setFixedSize(80, 30)
        self.ok_btn.setStyleSheet("""
            QPushButton {
                background-color: #0d6efd;
                color: white;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #0b5ed7;
            }
        """)
        self.ok_btn.clicked.connect(self.accept)
        btn_layout.addWidget(self.ok_btn)
        btn_layout.addStretch()
        main_layout.addLayout(btn_layout)

    def keyPressEvent(self, event):
        """支持 ESC 键关闭"""
        if event.key() == Qt.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(event)

class ClickableDateEdit(QDateEdit):
    """
    自定义的日期选择组件，支持点击输入框任意位置弹出日历，
    同时保留原有的键盘输入和事件处理功能。
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        # 允许通过事件过滤器拦截文本框的点击事件
        self.lineEdit().installEventFilter(self)
        self.installEventFilter(self)
        
        # 设置鼠标指针为手型，提升可点击区域的感知性
        self.setCursor(Qt.PointingHandCursor)
        self.lineEdit().setCursor(Qt.PointingHandCursor)

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        
        # 屏蔽滚轮事件，防止用户滚动鼠标改变日期
        if event.type() == QEvent.Wheel:
            return True
            
        # 如果拦截到的是输入框的鼠标释放事件 (使用 MouseButtonRelease 比 Press 更可靠，因为 Press 可能会被组件内部消费用于获取焦点)
        if obj == self.lineEdit() and event.type() == QEvent.MouseButtonRelease:
            # 只有当日历没有弹出时才弹出，避免重复触发或焦点冲突
            if not self.calendarWidget().isVisible():
                from PySide6.QtGui import QKeyEvent
                from PySide6.QtCore import QCoreApplication
                key_event = QKeyEvent(QEvent.KeyPress, Qt.Key_F4, Qt.NoModifier)
                QCoreApplication.postEvent(self, key_event)
        return super().eventFilter(obj, event)

class LoginWorker(QThread):
    """专门处理登录流程的后台线程，避免阻塞主界面"""
    login_success_signal = Signal(str) # 抓取到用户名时立刻发送信号
    status_signal = Signal(str)
    error_signal = Signal(str)
    finished_signal = Signal()

    def run(self):
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=False) # 登录必须有头
                context = browser.new_context()
                page = context.new_page()
                
                self.status_signal.emit("请在弹出的浏览器中完成登录...")
                page.goto("https://www.teambition.com/login")
                
                username = None
                
                try:
                    self.status_signal.emit("等待用户扫码登录...")
                    task_url = "https://www.teambition.com/organization/6332aedbf2f7a37b02722d7c/task/my"
                    ok_without_name = "__LOGGED_IN__"

                    def _try_get_username_from_dom():
                        try:
                            candidates = [
                                page.locator(".nav_bar_detail-avatar-username").first,
                                page.locator(".name__avPt").first,
                            ]
                            for user_elem in candidates:
                                try:
                                    if user_elem.count() <= 0:
                                        continue
                                    raw_text = user_elem.inner_text() or ""
                                    val = raw_text.strip()
                                    if val:
                                        return val
                                except Exception:
                                    continue
                            return None
                        except Exception:
                            return None

                    def _login_ui_present():
                        checks = [
                            page.locator(".module-qrcode-login-desc").filter(has_text="继续使用"),
                            page.locator(".subtitle__2z6P").filter(has_text="登录钉钉项目"),
                            page.locator(".registry__2YR4.footer__25lD").filter(has_text="注册账号"),
                        ]
                        for loc in checks:
                            try:
                                if loc.count() > 0 and loc.first.is_visible():
                                    return True
                            except Exception:
                                continue
                        return False

                    def _my_tasks_present():
                        try:
                            loc = page.get_by_text("我的任务").first
                            return loc.count() > 0 and loc.is_visible()
                        except Exception:
                            return False

                    def _try_get_username_from_api():
                        candidates = [
                            "https://www.teambition.com/api/users/me",
                            "https://www.teambition.com/api/v2/users/me",
                        ]
                        for url in candidates:
                            try:
                                resp = context.request.get(url, timeout=8000)
                                if not resp.ok:
                                    continue
                                data = resp.json()
                                if isinstance(data, dict):
                                    for k in ("name", "username", "displayName", "nickname"):
                                        v = data.get(k)
                                        if isinstance(v, str) and v.strip():
                                            return v.strip()
                                    profile = data.get("profile")
                                    if isinstance(profile, dict):
                                        v = profile.get("name")
                                        if isinstance(v, str) and v.strip():
                                            return v.strip()
                            except Exception:
                                continue
                        return None

                    logged_in = False
                    saw_login_ui = False
                    for _ in range(600):
                        try:
                            if not browser.is_connected():
                                raise Exception("浏览器已关闭，登录已取消")
                        except Exception:
                            raise
                        username = _try_get_username_from_dom()
                        if username:
                            logged_in = True
                            break
                        username = _try_get_username_from_api()
                        if username:
                            logged_in = True
                            break

                        try:
                            if "login" not in (page.url or ""):
                                logged_in = True
                                break
                        except Exception:
                            pass

                        if _my_tasks_present():
                            logged_in = True
                            break

                        cur_login_ui = _login_ui_present()
                        if cur_login_ui:
                            saw_login_ui = True
                        elif saw_login_ui:
                            logged_in = True
                            break

                        page.wait_for_timeout(1000)

                    if not logged_in:
                        raise Exception("登录超时，请重新尝试")

                    if not username:
                        start = time.time()
                        while time.time() - start < 3:
                            username = _try_get_username_from_dom() or _try_get_username_from_api()
                            if username:
                                break
                            page.wait_for_timeout(300)
                        if not username:
                            try:
                                page.goto(task_url)
                                page.wait_for_timeout(1200)
                            except Exception:
                                pass
                            start = time.time()
                            while time.time() - start < 3 and not username:
                                username = _try_get_username_from_dom() or _try_get_username_from_api()
                                if username:
                                    break
                                page.wait_for_timeout(300)
                        if not username:
                            username = ok_without_name
                            
                except Exception as e:
                    self.error_signal.emit(str(e))
                    return
                
                from config.settings import settings
                auth_path = settings.get('paths.storage_state', None) or "data/auth.json"
                if not os.path.isabs(auth_path):
                    base_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.getcwd()
                    auth_path = os.path.join(base_dir, auth_path)
                os.makedirs(os.path.dirname(auth_path), exist_ok=True)
                self.status_signal.emit("检测到登录成功，正在保存登录态...")
                context.storage_state(path=auth_path)

                if username and username != ok_without_name:
                    logger.info(f"✅ 成功提取并清洗用户名: {username}")
                    self.login_success_signal.emit(username)
                else:
                    self.login_success_signal.emit(ok_without_name)
                
                # 尝试自动关闭浏览器
                try:
                    browser.close()
                except:
                    pass
                    
        except Exception as e:
            self.error_signal.emit(str(e))
        finally:
            self.finished_signal.emit()

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Teambition 自动化助手")
        self.resize(900, 600)
        
        # --- 全局日志同步设置 ---
        self.log_signal = LogSignal()
        self.log_signal.message_received.connect(self.log)
        
        # 将日志处理器添加到 logger 中
        gui_handler = GuiLogHandler(self.log_signal)
        # 格式化器最好与控制台保持一致，或者根据 GUI 需求简化
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s', datefmt='%H:%M:%S')
        gui_handler.setFormatter(formatter)
        logger.addHandler(gui_handler)
        
        # 核心：持有 Worker 的引用
        self.worker = None
        self.upload_workers = []
        self.software_change_worker = None
        self.login_worker = None
        self._telemetry = get_backend_client()
        self._telemetry_operations = {}
        self._login_terminal = False
        
        self.setup_ui()
        self._sync_login_state_with_auth()
        self.update_login_status()

        # 延迟 3 秒检测升级（不阻塞启动）
        self._update_checker = None
        QTimer.singleShot(3000, self._check_for_update)

    def _report_event(self, event_type, feature, action, status="succeeded", **kwargs):
        """Best-effort structured telemetry; it must never affect GUI behavior."""
        try:
            return self._telemetry.report_event(
                event_type, feature, action, status, **kwargs
            )
        except Exception:
            return None

    def _report_error(self, error, feature, action, error_code, **kwargs):
        try:
            return self._telemetry.report_error(
                error, feature, action, error_code=error_code, **kwargs
            )
        except Exception:
            return None

    def _operation_started(self, key, event_type, feature, action, **kwargs):
        self._telemetry_operations[key] = time.monotonic()
        self._report_event(event_type, feature, action, "started", **kwargs)

    def _operation_finished(self, key, event_type, feature, action, status, **kwargs):
        started = self._telemetry_operations.pop(key, None)
        if started is not None:
            kwargs["duration_ms"] = max(0, int((time.monotonic() - started) * 1000))
        self._report_event(event_type, feature, action, status, **kwargs)

    def record_pending_operations_cancelled(self):
        """Close any operation left active when the application exits."""
        event_map = {
            "download": ("download_cancelled", "download", "automatic_download"),
            "software_change": (
                "software_change_cancelled",
                "software_change",
                "create_change_tasks",
            ),
            "login": ("login_cancelled", "authentication", "login"),
        }
        for key in list(self._telemetry_operations):
            if key.startswith("upload:"):
                mapping = ("upload_cancelled", "upload", "automatic_upload")
            else:
                mapping = event_map.get(key)
            if mapping:
                self._operation_finished(key, *mapping, "cancelled")

    def _get_storage_state_path(self):
        from config.settings import settings
        auth_path = settings.get('paths.storage_state', None) or "data/auth.json"
        if os.path.isabs(auth_path):
            return auth_path
        base_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.getcwd()
        return os.path.join(base_dir, auth_path)

    def _has_valid_login_state(self):
        auth_path = self._get_storage_state_path()
        try:
            if not os.path.exists(auth_path):
                return False
            if os.path.getsize(auth_path) <= 2:
                return False
            import json
            with open(auth_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and (data.get("cookies") or data.get("origins")):
                return True
            return False
        except Exception:
            return False

    def _sync_login_state_with_auth(self):
        from config.settings import settings
        username = settings.get('user.name', None)
        if username and not self._has_valid_login_state():
            settings.set('user.name', None)
            try:
                self.btn_login.removeEventFilter(self)
            except Exception:
                pass

    # ======================== 升级检测 ========================

    def _check_for_update(self):
        """后台线程检测升级"""
        self._update_checker = UpdateCheckWorker()
        self._update_checker.update_available.connect(self._on_update_available)
        self._update_checker.start()

    def _on_update_available(self, info):
        """收到新版本通知，弹出升级弹窗"""
        new_ver = info.get('version', '未知')
        logger.info(f"🔔 发现新版本: {new_ver}")
        dlg = UpdateDialog(info, parent=self)
        dlg.show()

    def get_greeting(self):
        """根据当前时间生成问候语"""
        from datetime import datetime
        hour = datetime.now().hour
        weekday = datetime.now().weekday()
        
        if weekday >= 5:
            return "周末好"
        elif hour < 12:
            return "上午好"
        elif hour < 18:
            return "下午好"
        else:
            return "晚上好"

    def update_login_status(self):
        """更新右上角登录状态按钮的显示文本"""
        from config.settings import settings
        username = settings.get('user.name', None)

        if username and self._has_valid_login_state():
            greeting = self.get_greeting()
            if username == "已登录":
                self.btn_login.setText(f"👤 {greeting}")
            else:
                self.btn_login.setText(f"👤 {greeting}，{username}")
            self.btn_login.setStyleSheet("""
                QPushButton {
                    background-color: #e8f4f8;
                    border: 1px solid #b6e0fe;
                    border-radius: 4px;
                    padding: 5px 15px;
                    color: #0d6efd;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #d1ecf1;
                }
            """)
        else:
            if username and not self._has_valid_login_state():
                settings.set('user.name', None)
            self.btn_login.setText("🔒 未登录 (点击登录)")
            self.btn_login.setStyleSheet("""
                QPushButton {
                    background-color: #fff3cd;
                    border: 1px solid #ffeeba;
                    border-radius: 4px;
                    padding: 5px 15px;
                    color: #856404;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #ffe8a1;
                }
            """)

    def get_app_version(self):
        from config.settings import settings
        return settings.get('app.version', '')

    def setup_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(10)

        # 0. 顶部导航栏 (切换下载/上传模式)
        nav_layout = QHBoxLayout()
        self.btn_nav_download = QPushButton("⬇️ 下载模式")
        self.btn_nav_upload = QPushButton("⬆️ 上传模式")
        self.btn_nav_software_change = QPushButton("🔁 软件变更流程")
        
        nav_style = """
            QPushButton {
                font-size: 14px;
                font-weight: bold;
                padding: 8px 16px;
                border: none;
                border-bottom: 3px solid transparent;
                background-color: transparent;
                color: #6c757d;
            }
            QPushButton:hover {
                color: #0d6efd;
            }
            QPushButton:checked {
                color: #0d6efd;
                border-bottom: 3px solid #0d6efd;
            }
        """
        self.btn_nav_download.setStyleSheet(nav_style)
        self.btn_nav_upload.setStyleSheet(nav_style)
        self.btn_nav_software_change.setStyleSheet(nav_style)
        self.btn_nav_download.setCheckable(True)
        self.btn_nav_upload.setCheckable(True)
        self.btn_nav_software_change.setCheckable(True)
        
        # 调试测试模式：默认进入软件变更流程。
        self.btn_nav_software_change.setChecked(True)
        
        nav_layout.addWidget(self.btn_nav_download)
        nav_layout.addWidget(self.btn_nav_upload)
        nav_layout.addWidget(self.btn_nav_software_change)
        nav_layout.addStretch()
        
        # 将无头模式和登录按钮放到全局导航栏右侧
        self.version_label = QLabel(self.get_app_version())
        self.version_label.setStyleSheet("""
            QLabel {
                color: #6b7280;
                background-color: #f3f4f6;
                border: 1px solid #e5e7eb;
                border-radius: 4px;
                padding: 4px 8px;
                font-family: 'Microsoft YaHei';
                font-size: 12px;
                font-weight: bold;
            }
        """)
        self.version_label.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.btn_login = QPushButton("� 未登录 (点击登录)")
        self.btn_login.clicked.connect(self.run_login_mode)

        self.btn_privacy = QPushButton("数据与隐私")
        self.btn_privacy.setToolTip("查看、开启或撤回可选的使用情况上报")
        self.btn_privacy.clicked.connect(self.open_privacy_preferences)
        
        nav_layout.addWidget(self.btn_privacy)
        nav_layout.addWidget(self.btn_login)
        
        main_layout.addLayout(nav_layout)

        # 分割线
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        line.setStyleSheet("background-color: #dee2e6;")
        main_layout.addWidget(line)

        # 1. 堆叠视图区 (Stacked Widget)
        self.stacked_widget = QStackedWidget()
        # 这里的 stretch 设置为 0，让上方控制区保持自己的最小高度，不强行抢占空间
        main_layout.addWidget(self.stacked_widget, stretch=0)
        
        # --- 视图 1: 下载助手 ---
        self.download_widget = QWidget()
        self.setup_download_ui(self.download_widget)
        self.stacked_widget.addWidget(self.download_widget)
        
        # --- 视图 2: 上传助手 ---
        self.upload_widget = UploadWidget()
        self.upload_widget.start_upload_signal.connect(self.run_upload_automation)
        # self.upload_widget.files_dropped.connect(self.run_upload_automation) # 移除自动触发
        self.stacked_widget.addWidget(self.upload_widget)

        # --- 视图 3: 软件变更流程 ---
        self.software_change_widget = SoftwareChangeWidget()
        self.software_change_widget.start_signal.connect(self.run_software_change_flow)
        self.stacked_widget.addWidget(self.software_change_widget)
        self.stacked_widget.setCurrentIndex(2)
        
        # 绑定导航按钮点击事件
        self.btn_nav_download.clicked.connect(lambda: self.switch_mode(0))
        self.btn_nav_upload.clicked.connect(lambda: self.switch_mode(1))
        self.btn_nav_software_change.clicked.connect(lambda: self.switch_mode(2))

        # 2. 全局底部区 (日志与状态栏)
        bottom_layout = QVBoxLayout()
        bottom_layout.addWidget(QLabel("运行日志:"))
        self.log_viewer = QTextEdit()
        self.log_viewer.setReadOnly(True)
        # 将日志框的尺寸策略设置为 Expanding，让它自动填满窗口下方所有的多余空白空间
        self.log_viewer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.log_viewer.setStyleSheet("""
            QTextEdit {
                background-color: #f8f9fa;
                color: #212529;
                border: 1px solid #dee2e6;
                border-radius: 4px;
                font-family: Consolas, "Microsoft YaHei";
                font-size: 13px;
                padding: 8px;
            }
        """)
        bottom_layout.addWidget(self.log_viewer)

        self.status_label = QLabel("就绪")
        self.status_label.setStyleSheet("color: #666; padding: 5px;")

        self.version_label.setStyleSheet("""
            QLabel {
                color: #666;
                background-color: transparent;
                border: none;
                border-radius: 4px;
                padding: 0px 5px;
                font-family: 'Microsoft YaHei';
                font-size: 13px;
                font-weight: normal;
            }
        """)

        status_bar_layout = QHBoxLayout()
        status_bar_layout.setContentsMargins(0, 0, 0, 0)
        status_bar_layout.addWidget(self.status_label)
        status_bar_layout.addStretch()
        status_bar_layout.addWidget(self.version_label)
        bottom_layout.addLayout(status_bar_layout)
        
        # bottom_layout 的 stretch 设置为 1，这意味着当窗口被拉大时，所有的额外空间都分配给日志区域
        main_layout.addLayout(bottom_layout, stretch=1)

    def open_privacy_preferences(self):
        """Let the user change telemetry consent and apply it immediately."""
        from gui.telemetry_consent_dialog import edit_privacy_preferences

        decision = edit_privacy_preferences(self)
        if decision is None:
            return
        self._telemetry = reset_backend_client()
        self._telemetry.start()
        if decision:
            QMessageBox.information(
                self,
                "数据与隐私",
                "已开启使用情况上报。之后每次启动都会自动上报，直到你撤回同意。",
            )
        else:
            QMessageBox.information(
                self,
                "数据与隐私",
                "已停止使用情况上报，并清除了本机待发数据和遥测安装凭据。",
            )

    def switch_mode(self, index):
        """切换视图模式"""
        self.stacked_widget.setCurrentIndex(index)
        self.btn_nav_download.setChecked(index == 0)
        self.btn_nav_upload.setChecked(index == 1)
        self.btn_nav_software_change.setChecked(index == 2)
        mode_names = ["下载模式", "上传模式", "软件变更流程"]
        feature_names = ["download", "upload", "software_change"]
        mode_name = mode_names[index] if 0 <= index < len(mode_names) else "未知模式"
        logger.info(f"🔄 已切换至 {mode_name}")
        feature_name = feature_names[index] if 0 <= index < len(feature_names) else "unknown"
        self._report_event(
            "feature_opened", feature_name, "open_view", "succeeded"
        )

    def setup_download_ui(self, parent_widget):
        layout = QVBoxLayout(parent_widget)
        layout.setContentsMargins(0, 0, 0, 0)

        # 1. 顶部控制区
        # 使用 QGridLayout 让元素排列更整齐，解决因为之前直接往 QHBoxLayout 里塞导致的高低错位问题
        from PySide6.QtWidgets import QGridLayout
        control_layout = QGridLayout()
        control_layout.setSpacing(15) # 设置网格间距
        
        # 第一行：日期选择 和 路径选择 的 Label
        control_layout.addWidget(QLabel("选择任务日期:"), 0, 0)
        control_layout.addWidget(QLabel("下载保存路径:"), 0, 1, 1, 2) # 跨两列
        
        # 第二行：日期输入框，路径输入框，浏览按钮
        self.date_picker = ClickableDateEdit()
        self.date_picker.setCalendarPopup(True)
        
        # 获取当前日期并设置
        current_date = QDate.currentDate()
        self.date_picker.setDate(current_date)
        
        # 1. 锁定年份：限制可选择的日期范围为当前年份的 1月1日 到 12月31日
        current_year = current_date.year()
        self.date_picker.setDateRange(QDate(current_year, 1, 1), QDate(current_year, 12, 31))
        
        # 自定义日期显示格式，淡化年份或只显示月日
        self.date_picker.setDisplayFormat("yyyy-MM-dd")
        
        self.date_picker.setMinimumHeight(35)
        
        # 2. UI 美化：通过 QSS 深度定制 QDateEdit 和弹出的 QCalendarWidget
        self.date_picker.setStyleSheet("""
            QDateEdit {
                border: 1px solid #ced4da;
                border-radius: 4px;
                padding: 4px 8px;
                background-color: #ffffff;
                color: #495057;
                font-family: 'Microsoft YaHei';
                font-size: 13px;
            }
            QDateEdit:hover {
                border: 1px solid #80bdff;
            }
            QDateEdit::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 24px;
                border-left-width: 1px;
                border-left-color: #e9ecef;
                border-left-style: solid;
                border-top-right-radius: 3px;
                border-bottom-right-radius: 3px;
                background-color: #f8f9fa;
            }
            QDateEdit::drop-down:hover {
                background-color: #e2e6ea;
            }
            QDateEdit::down-arrow {
                image: none; /* 移除默认箭头 */
                /* 使用纯 CSS 画一个向下的箭头 */
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #6c757d;
                margin-top: 2px;
            }
        """)
        
        # 美化日历弹出框
        calendar = self.date_picker.calendarWidget()
        calendar.setGridVisible(True)
        calendar.setStyleSheet("""
            /* 整体背景与边框（去掉蓝色背景，保持极简） */
            QCalendarWidget {
                background: #ffffff;
                border: 1px solid #d1d5db;
                border-radius: 6px;
            }
            QCalendarWidget QWidget {
                background: #ffffff;
            }

            /* 顶部导航条 */
            QCalendarWidget QWidget#qt_calendar_navigationbar {
                background: #ffffff;
                border-bottom: 1px solid #e5e7eb;
                min-height: 42px;
            }
            QCalendarWidget QToolButton {
                color: #4b5563;
                background: transparent;
                border: none;
                padding: 6px 8px;
                font-weight: bold;
                border-radius: 4px;
            }
            QCalendarWidget QToolButton:hover {
                background: #f3f4f6;
            }

            /* 月份/年份控件 */
            QCalendarWidget QSpinBox,
            QCalendarWidget QComboBox {
                background: #ffffff;
                border: 1px solid #d1d5db;
                border-radius: 4px;
                color: #374151;
                padding: 2px 6px;
                min-height: 26px;
            }

            /* 日历表格与单元格尺寸/字体（放大显示，周几不再被裁切） */
            QCalendarWidget QTableView {
                background: #ffffff;
                font-family: 'Microsoft YaHei';
                font-size: 15px;
                outline: 0;
                gridline-color: #e5e7eb;
            }
            QCalendarWidget QTableView::item {
                min-width: 42px;
                min-height: 42px;
                padding: 0px;
                border: 1px solid rgba(0,0,0,0); /* 去掉默认格子边框 */
                background: #ffffff;
                color: #374151;
            }
            /* 选中日期（仅单格高亮，去掉大面积蓝色） */
            QCalendarWidget QTableView::item:selected {
                background: #6b7280;
                color: #ffffff;
                border-radius: 4px;
            }

            /* 星期表头（显示“周一…周日”，扩大高度与字体） */
            QCalendarWidget QHeaderView::section {
                background: #ffffff;
                color: #6b7280;
                font-weight: bold;
                font-size: 14px;
                border: none;
                border-bottom: 1px solid #e5e7eb;
                padding: 8px 0;
                min-height: 30px;
            }
        """)
        try:
            weekday_labels = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
            fm = QFontMetrics(calendar.font())
            col_w = max(fm.horizontalAdvance(s) for s in weekday_labels) + 18
            cell = max(44, col_w)
            min_w = cell * 7 + 24
            min_h = cell * 7 + 96
            calendar.setMinimumWidth(min_w)
            calendar.setMinimumHeight(min_h)
        except Exception:
            pass

        try:
            today = QDate.currentDate()
            fmt = QTextCharFormat()
            fmt.setBackground(QColor("#FFF7D6"))  # 柔和高亮色（米黄）
            fmt.setForeground(QColor("#374151"))
            fmt.setFontWeight(QFont.Normal)
            calendar.setDateTextFormat(today, fmt)
            calendar.setAccessibleDescription(f"aria-current=date; today={today.toString('yyyy-MM-dd')}")
        except Exception:
            pass

        try:
            nav_bar = calendar.findChild(QWidget, "qt_calendar_navigationbar")
            if nav_bar is not None:
                btn_today = QToolButton(nav_bar)
                btn_today.setText("今天")
                btn_today.setToolTip("返回今天")
                btn_today.setAccessibleName("返回今天")
                btn_today.setCursor(Qt.PointingHandCursor)
                btn_today.setStyleSheet("""
                    QToolButton {
                        background: #f3f4f6;
                        border: 1px solid #d1d5db;
                        border-radius: 4px;
                        padding: 4px 8px;
                        color: #374151;
                        font-weight: bold;
                    }
                    QToolButton:hover {
                        background: #e5e7eb;
                    }
                    QToolButton:disabled {
                        background: #f9fafb;
                        color: #9ca3af;
                        border-color: #e5e7eb;
                    }
                """)
                # 将按钮加入导航条布局的最右侧
                try:
                    nav_layout = nav_bar.layout()
                    if nav_layout is not None:
                        nav_layout.addWidget(btn_today)
                except Exception:
                    pass

                def go_today():
                    y = today.year()
                    m = today.month()
                    calendar.setCurrentPage(y, m)
                    calendar.setSelectedDate(today)
                    # 触发 change 事件等
                    calendar.update()
                    calendar.setFocus()

                btn_today.clicked.connect(go_today)
                QShortcut(QKeySequence("Ctrl+T"), calendar, activated=go_today)

                def update_today_button_enabled(y=None, m=None):
                    try:
                        y_shown = calendar.yearShown()
                        m_shown = calendar.monthShown()
                        btn_today.setEnabled(not (y_shown == today.year() and m_shown == today.month()))
                    except Exception:
                        btn_today.setEnabled(True)

                update_today_button_enabled()
                try:
                    calendar.currentPageChanged.connect(lambda y, m: update_today_button_enabled(y, m))
                except Exception:
                    pass
        except Exception:
            pass
        
        control_layout.addWidget(self.date_picker, 1, 0)
        
        self.path_input = QLineEdit()
        self.path_input.setPlaceholderText("请选择或输入保存路径...")
        self.path_input.setMinimumHeight(35)
        # 尝试从配置加载默认路径
        from config.settings import settings
        default_path = settings.get('paths.download_dir', '')
        if default_path:
            self.path_input.setText(default_path)
        control_layout.addWidget(self.path_input, 1, 1)
        
        self.btn_select_path = QPushButton("浏览...")
        self.btn_select_path.setMinimumHeight(35)
        self.btn_select_path.clicked.connect(self.select_download_path)
        control_layout.addWidget(self.btn_select_path, 1, 2)

        # 第三行：开始任务按钮 (居中显示)
        btn_container = QHBoxLayout()
        btn_container.setContentsMargins(0, 15, 0, 10) # 增加与其他元素的上下间距
        
        self.btn_start = QPushButton("▶ 开始自动化下载任务")
        self.btn_start.setMinimumHeight(64) # 再次增加高度，使其纵向更饱满
        self.btn_start.setMinimumWidth(320) # 对应增加一点宽度以保持比例
        self.btn_start.setMaximumWidth(400) # 适当放宽最大限制
        self.btn_start.setStyleSheet("""
            QPushButton {
                background-color: #28a745;
                color: white;
                font-family: 'Microsoft YaHei';
                font-weight: bold;
                font-size: 20px; /* 字体随高度等比例放大 */
                border: none;
                border-radius: 8px;
                padding: 0px 20px;
            }
            QPushButton:hover {
                background-color: #218838;
                /* Qt 不支持纯 CSS 的 transform: scale，但可以通过修改 margin 或简单变色来暗示点击 */
                margin-top: 1px;
                margin-bottom: -1px;
            }
            QPushButton:pressed {
                background-color: #1e7e34;
                margin-top: 2px;
                margin-bottom: -2px;
            }
            QPushButton:disabled {
                background-color: #6c757d;
            }
        """)
        self.btn_start.clicked.connect(self.run_automation)
        
        # 利用弹簧实现完美居中
        btn_container.addStretch()
        btn_container.addWidget(self.btn_start)
        btn_container.addStretch()
        
        # 将居中的按钮容器添加到网格布局的第三行，跨越所有列
        control_layout.addLayout(btn_container, 2, 0, 1, 3)

        layout.addLayout(control_layout)
        
        # 不再需要局部的 addStretch，因为上层 QStackedWidget 已经取消了垂直霸占
        # layout.addStretch(1)
        
        # 修正：虽然 QStackedWidget 取消了 stretch=1，但 QGridLayout 自身默认会垂直居中或分散对齐。
        # 我们需要在布局最下方加一个弹簧，把所有控件“顶”上去，消除上方的留白。
        layout.addStretch(1)

    def log(self, message):
        """将日志追加到 GUI"""
        self.log_viewer.append(message)
        # 自动滚动到底部
        sb = self.log_viewer.verticalScrollBar()
        sb.setValue(sb.maximum())

    def eventFilter(self, obj, event):
        """全局事件过滤器，用于处理特定的交互效果，如登录按钮的悬停文字变化"""
        if obj == getattr(self, 'btn_login', None):
            # 仅当处于已登录状态（配置中有用户名）时才处理悬停文字
            from config.settings import settings
            if settings.get('user.name'):
                if event.type() == QEvent.Enter:
                    self.btn_login.setText("退出登录")
                elif event.type() == QEvent.Leave:
                    if hasattr(self, '_current_greeting_text'):
                        self.btn_login.setText(self._current_greeting_text)
        return super().eventFilter(obj, event)

    def select_download_path(self):
        """打开文件夹选择对话框"""
        dir_path = QFileDialog.getExistingDirectory(self, "选择下载保存路径", self.path_input.text() or "")
        if dir_path:
            self.path_input.setText(dir_path)
            self._save_path_to_config(dir_path)

    def _save_path_to_config(self, path):
        """将选择的路径保存到配置文件中"""
        try:
            from config.settings import settings

            settings.set('paths.download_dir', path)
            logger.info(f"✅ 配置已更新 (路径: {path})")
        except Exception as e:
            logger.error(f"❌ 配置保存失败: {e}")

    def run_automation(self):
        """启动【自动化下载】的工作线程"""
        from config.settings import settings
        username = settings.get('user.name', None)
        if not username or not self._has_valid_login_state():
            QMessageBox.warning(self, "未登录", "请先点击右上角进行账号登录！")
            self._sync_login_state_with_auth()
            self.update_login_status()
            return
            
        if self.worker and self.worker.isRunning():
            logger.warning("⚠️ 任务正在运行中，请勿重复点击")
            return

        save_path = self.path_input.text().strip()
        if not save_path:
            logger.warning("⚠️ 请先选择或输入下载保存路径！")
            return
            
        # 每次运行前保存当前路径到配置
        self._save_path_to_config(save_path)

        logger.info(f"--- 开始执行自动化任务 (日期: {self.date_picker.date().toString('yyyy-MM-dd')}) ---")
        logger.info(f"📁 下载保存基准路径: {save_path}")
        self.btn_start.setEnabled(False)
        self.btn_login.setEnabled(False)
        
        target_date = self.date_picker.date().toPython()
        self.worker = AutoWorker(target_date=target_date, save_path=save_path)
        self._operation_started(
            "download",
            "download_started",
            "download",
            "automatic_download",
            metadata={"target_date": target_date.isoformat()},
        )
        
        # 连接信号槽 (去掉了 log_signal，因为已经通过全局 logger 同步)
        self.worker.status_signal.connect(self.status_label.setText)
        self.worker.status_signal.connect(
            lambda message, w=self.worker: self.on_worker_step(
                w, "download", message
            )
        )
        # 注意：这里需要指明连接到接受参数的槽函数
        self.worker.finished_signal.connect(self.on_task_finished)
        self.worker.error_signal.connect(self.on_task_error)
        
        # 启动线程
        self.worker.start()

    def update_status(self, msg):
        self.status_label.setText(msg)

    def run_upload_automation(self, items, actual_hours, reviewer_name):
        """启动【自动化提交】的工作线程"""
        from config.settings import settings
        username = settings.get('user.name', None)
        if not username or not self._has_valid_login_state():
            QMessageBox.warning(self, "未登录", "请先点击右上角进行账号登录！")
            self.upload_widget.btn_upload.setEnabled(True)
            self._sync_login_state_with_auth()
            self.update_login_status()
            return
            
        for w in list(self.upload_workers):
            try:
                if w and w.isRunning() and not getattr(w, "ui_released", False):
                    logger.warning("⚠️ 上传任务正在运行中，请勿重复点击")
                    self.upload_widget.btn_upload.setEnabled(True)
                    return
            except Exception:
                continue

        worker = None
        try:
            logger.info(f"🚀 初始化上传自动化任务... (工时: {actual_hours}, 审核人: {reviewer_name})")

            worker = UploadWorker(
                items=items,
                actual_hours=actual_hours,
                reviewer_name=reviewer_name,
            )
            worker._telemetry_key = f"upload:{id(worker)}"
            worker._telemetry_terminal = False
            worker._telemetry_item_count = len(items)
            self._operation_started(
                worker._telemetry_key,
                "upload_started",
                "upload",
                "automatic_upload",
                metadata={"item_count": len(items)},
            )
            self.upload_workers.append(worker)
            worker.status_signal.connect(self.update_status)
            worker.status_signal.connect(
                lambda message, w=worker: self.on_worker_step(w, "upload", message)
            )
            worker.progress_signal.connect(self.upload_widget.update_progress)
            worker.progress_signal.connect(
                lambda current, total, w=worker: self.on_upload_progress(
                    w, current, total
                )
            )
            worker.item_status_signal.connect(self.upload_widget.update_item_status)
            worker.item_status_signal.connect(
                lambda path, status, error, w=worker: self.on_upload_item_status(
                    w, path, status, error
                )
            )
            worker.ui_release_signal.connect(lambda w=worker: self.on_upload_ui_released(w))
            worker.finished_signal.connect(lambda w=worker: self.on_upload_worker_finished(w))
            worker.error_signal.connect(lambda msg, w=worker: self.on_upload_worker_error(w, msg))
            
            worker.start()
        except Exception as e:
            logger.error(f"❌ 上传任务初始化失败: {e}")
            if worker is not None and getattr(worker, "_telemetry_key", None):
                worker._telemetry_terminal = True
                self._operation_finished(
                    worker._telemetry_key,
                    "upload_failed",
                    "upload",
                    "automatic_upload",
                    "failed",
                    metadata={"item_count": getattr(worker, "_telemetry_item_count", 0)},
                )
                try:
                    if worker in self.upload_workers:
                        self.upload_workers.remove(worker)
                except Exception:
                    pass
            else:
                self._report_event(
                    "upload_failed", "upload", "automatic_upload", "failed"
                )
            self._report_error(
                e, "upload", "initialize", "UPLOAD_INITIALIZATION_FAILED"
            )
            self.update_status("发生错误，已停止")
            self.upload_widget.btn_upload.setEnabled(True)

    def on_upload_ui_released(self, worker):
        try:
            worker.ui_released = True
        except Exception:
            pass
        self._report_event(
            "upload_manual_review_started",
            "upload",
            "manual_review",
            "in_progress",
            metadata={"item_count": getattr(worker, "_telemetry_item_count", 0)},
        )
        self.upload_widget.upload_finished()
        self.update_status("等待人工校验（可继续上传）")

    def on_upload_worker_finished(self, worker):
        if not getattr(worker, "_telemetry_terminal", False):
            worker._telemetry_terminal = True
            self._operation_finished(
                getattr(worker, "_telemetry_key", f"upload:{id(worker)}"),
                "upload_succeeded",
                "upload",
                "automatic_upload",
                "succeeded",
                metadata={"item_count": getattr(worker, "_telemetry_item_count", 0)},
            )
        try:
            if worker in self.upload_workers:
                self.upload_workers.remove(worker)
        except Exception:
            pass

        try:
            if not getattr(worker, "ui_released", False):
                self.upload_widget.upload_finished()
        except Exception:
            self.upload_widget.btn_upload.setEnabled(True)

        if not any((w and w.isRunning()) for w in self.upload_workers):
            self.update_status("就绪")

    def on_upload_worker_error(self, worker, err_msg):
        logger.error(f"❌ 上传过程发生错误: {err_msg}")
        if not getattr(worker, "_telemetry_terminal", False):
            worker._telemetry_terminal = True
            self._operation_finished(
                getattr(worker, "_telemetry_key", f"upload:{id(worker)}"),
                "upload_failed",
                "upload",
                "automatic_upload",
                "failed",
                metadata={"item_count": getattr(worker, "_telemetry_item_count", 0)},
            )
        self._report_error(
            err_msg, "upload", "automatic_upload", "UPLOAD_FAILED"
        )

        try:
            if worker in self.upload_workers:
                self.upload_workers.remove(worker)
        except Exception:
            pass

        try:
            if not getattr(worker, "ui_released", False):
                self.upload_widget.upload_finished()
        except Exception:
            self.upload_widget.btn_upload.setEnabled(True)

        if not any((w and w.isRunning()) for w in self.upload_workers):
            self.update_status("发生错误，已停止")

    def on_upload_item_status(self, worker, item_path, status, error_msg=""):
        status_map = {
            "uploading": ("upload_item_started", "started"),
            "success": ("upload_item_succeeded", "succeeded"),
            "failed": ("upload_item_failed", "failed"),
        }
        event_type, normalized = status_map.get(
            status, ("upload_item_status_changed", "in_progress")
        )
        self._report_event(
            event_type,
            "upload",
            "process_item",
            normalized,
            project_ref=item_path,
        )
        if error_msg:
            self._report_error(
                error_msg,
                "upload",
                "process_item",
                "UPLOAD_ITEM_FAILED",
                metadata={"project_ref": safe_project_ref(item_path)},
            )

    def on_upload_progress(self, worker, current, total):
        # Progress is numeric only; UI/log text and file content are not uploaded.
        previous = getattr(worker, "_telemetry_last_progress", None)
        marker = (int(current), int(total))
        if previous == marker:
            return
        worker._telemetry_last_progress = marker
        self._report_event(
            "upload_progress",
            "upload",
            "automatic_upload",
            "in_progress",
            metadata={"current_step": marker[0], "total_steps": marker[1]},
        )

    def on_worker_step(self, worker, feature, message):
        step = classify_activity_step(feature, message)
        if getattr(worker, "_telemetry_last_step", None) == step:
            return
        worker._telemetry_last_step = step
        self._report_event(
            f"{feature}_step",
            feature,
            step,
            "in_progress",
            metadata={"step": step},
        )

    def run_software_change_flow(
        self,
        task_title,
        project_number,
        iteration_text,
        project_engineer,
        firmware_compiler,
    ):
        """启动【软件变更流程】工作线程"""
        from config.settings import settings
        username = settings.get('user.name', None)
        if not username or not self._has_valid_login_state():
            QMessageBox.warning(self, "未登录", "请先点击右上角进行账号登录！")
            self._sync_login_state_with_auth()
            self.update_login_status()
            return

        if username == "已登录":
            QMessageBox.warning(self, "缺少用户名", "当前登录态未获取到具体用户名，请退出后重新登录以抓取用户名。")
            return

        if self.software_change_worker and self.software_change_worker.isRunning():
            logger.warning("⚠️ 软件变更流程正在运行中，请勿重复点击")
            return

        logger.info(
            f"🚀 初始化软件变更流程... (任务标题: {task_title}, 项目号: {project_number}, "
            f"迭代: {iteration_text}, 执行人: {username}, 项目工程师: {project_engineer}, "
            f"固件编译人员: {firmware_compiler})"
        )
        self.software_change_widget.automation_started()
        self.btn_login.setEnabled(False)

        self.software_change_worker = SoftwareChangeWorker(
            task_title=task_title,
            assignee_name=username,
            project_number=project_number,
            iteration_text=iteration_text,
            project_engineer_name=project_engineer,
            firmware_compiler_name=firmware_compiler,
        )
        self._operation_started(
            "software_change",
            "software_change_started",
            "software_change",
            "create_change_tasks",
            project_ref=project_number,
        )
        self.software_change_worker._telemetry_project_ref = project_number
        self.software_change_worker.status_signal.connect(self.update_status)
        self.software_change_worker.status_signal.connect(
            lambda message, w=self.software_change_worker: self.on_worker_step(
                w, "software_change", message
            )
        )
        self.software_change_worker.finished_signal.connect(self.on_software_change_finished)
        self.software_change_worker.error_signal.connect(self.on_software_change_error)
        self.software_change_worker.start()

    def on_software_change_finished(self):
        project_ref = getattr(
            self.software_change_worker, "_telemetry_project_ref", ""
        )
        self._operation_finished(
            "software_change",
            "software_change_succeeded",
            "software_change",
            "create_change_tasks",
            "succeeded",
            project_ref=project_ref,
        )
        self.software_change_widget.automation_finished()
        self.btn_login.setEnabled(True)
        self.update_status("就绪")
        logger.info("✅ 软件变更流程结束")

    def on_software_change_error(self, err_msg):
        project_ref = getattr(
            self.software_change_worker, "_telemetry_project_ref", ""
        )
        self._operation_finished(
            "software_change",
            "software_change_failed",
            "software_change",
            "create_change_tasks",
            "failed",
            project_ref=project_ref,
        )
        self._report_error(
            err_msg,
            "software_change",
            "create_change_tasks",
            "SOFTWARE_CHANGE_FAILED",
            metadata={"project_ref": safe_project_ref(project_ref)},
        )
        self.software_change_widget.automation_finished()
        self.btn_login.setEnabled(True)
        self.update_status("软件变更流程出错")
        logger.error(f"❌ 软件变更流程发生错误: {err_msg}")

    def on_task_finished(self, task_stats=None):
        stats = task_stats or []
        counts = {"succeeded": 0, "failed": 0, "skipped": 0, "cancelled": 0}
        for stat in stats:
            raw_status = str(stat.get("status", "")).strip()
            if raw_status in {"成功", "success", "succeeded"}:
                normalized = "succeeded"
            elif raw_status in {"跳过", "skipped"}:
                normalized = "skipped"
            elif raw_status in {"取消", "cancelled", "canceled"}:
                normalized = "cancelled"
            else:
                normalized = "failed"
            counts[normalized] += 1
            project_value = stat.get("version") or stat.get("folder") or ""
            self._report_event(
                f"download_item_{normalized}",
                "download",
                "process_project",
                normalized,
                project_ref=project_value,
            )
            if normalized == "failed" and stat.get("error"):
                self._report_error(
                    stat.get("error"),
                    "download",
                    "process_project",
                    "DOWNLOAD_ITEM_FAILED",
                    metadata={"project_ref": safe_project_ref(project_value)},
                )
        if counts["failed"] == 0:
            completion_status = "succeeded"
        elif counts["succeeded"] or counts["skipped"]:
            completion_status = "partial"
        else:
            completion_status = "failed"
        self._operation_finished(
            "download",
            "download_completed",
            "download",
            "automatic_download",
            completion_status,
            metadata={"total": len(stats), **counts},
        )
        self.btn_start.setEnabled(True)
        self.btn_login.setEnabled(True)
        self.status_label.setText("任务完成")
        logger.info("✨ 任务圆满结束")
        
        # 弹出统计结果对话框
        if task_stats is not None:
            dialog = TaskResultDialog(self, task_stats)
            dialog.exec()

    def on_task_error(self, err_msg):
        self._operation_finished(
            "download",
            "download_failed",
            "download",
            "automatic_download",
            "failed",
        )
        self._report_error(
            err_msg, "download", "automatic_download", "DOWNLOAD_FAILED"
        )
        self.btn_start.setEnabled(True)
        self.btn_login.setEnabled(True)
        self.status_label.setText("任务出错")
        logger.error(f"错误详情: {err_msg}")

    def run_login_mode(self):
        """打开浏览器让用户手动登录，保存 Cookie 和提取用户名；或处理注销逻辑"""
        from config.settings import settings
        
        # 如果当前已经登录，点击按钮则触发“注销”流程
        if settings.get('user.name'):
            # 弹窗确认是否注销
            reply = QMessageBox.question(
                self, '确认注销', 
                '确定要退出当前账号并清除登录状态吗？',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
            
            if reply == QMessageBox.Yes:
                self._report_event(
                    "logout", "authentication", "logout", "succeeded"
                )
                # 清空配置中的用户名
                settings.set('user.name', None)
                try:
                    self._telemetry.switch_user("unknown", restart_session=False)
                except Exception:
                    pass
                
                # 删除本地的 cookie 文件
                auth_path = self._get_storage_state_path()
                if os.path.exists(auth_path):
                    try:
                        os.remove(auth_path)
                        logger.info("🗑️ 已清除本地登录凭证 (auth.json)")
                    except Exception as e:
                        logger.warning(f"清除凭证失败: {e}")
                
                # 立刻更新 UI 状态为未登录
                self.update_login_status()
                self.update_status("已注销账号")
                logger.info("✅ 账号已注销")
            return # 注销流程结束，不再往下走启动浏览器的逻辑

        # 如果未登录，则走正常登录流程
        if self.login_worker and self.login_worker.isRunning():
            logger.warning("⚠️ 正在登录中，请勿重复点击")
            return
            
        logger.info("🚀 正在启动登录模式...")
        self._login_terminal = False
        self._operation_started(
            "login", "login_started", "authentication", "login"
        )
        self.update_status("正在启动登录模式...")
        self.btn_login.setEnabled(False)
        
        self.login_worker = LoginWorker()
        
        # 绑定信号
        self.login_worker.login_success_signal.connect(self.on_login_success)
        self.login_worker.status_signal.connect(self.update_status)
        self.login_worker.error_signal.connect(self.on_login_error)
        self.login_worker.finished_signal.connect(self.on_login_finished)
        
        self.login_worker.start()

    def on_login_success(self, username):
        """抓取到用户名后立即更新UI，不等浏览器关闭"""
        from config.settings import settings
        if username == "__LOGGED_IN__":
            settings.set('user.name', "已登录")
        else:
            settings.set('user.name', username)
        resolved_username = settings.get('user.name', "unknown") or "unknown"
        try:
            self._telemetry.switch_user(resolved_username, restart_session=True)
        except Exception:
            pass
        if username == "__LOGGED_IN__":
            logger.info("✅ 登录成功（未获取到用户名）")
        else:
            logger.info(f"✅ 成功抓取到用户名: {username}")
        self._login_terminal = True
        self._operation_finished(
            "login",
            "login_succeeded",
            "authentication",
            "login",
            "succeeded",
        )
        self.update_login_status()

    def on_login_error(self, err_msg):
        self._login_terminal = True
        self._operation_finished(
            "login", "login_failed", "authentication", "login", "failed"
        )
        self._report_error(
            err_msg, "authentication", "login", "LOGIN_FAILED"
        )
        logger.error(f"❌ 登录模式发生错误: {err_msg}")
        self.update_status("登录模式发生错误")

    def on_login_finished(self):
        if not self._login_terminal and "login" in self._telemetry_operations:
            self._operation_finished(
                "login",
                "login_cancelled",
                "authentication",
                "login",
                "cancelled",
            )
        self.btn_login.setEnabled(True)
        self.update_status("就绪")
        logger.info("✅ 登录流程结束")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    from gui.telemetry_consent_dialog import prompt_for_first_run

    prompt_for_first_run()
    window = MainWindow()
    window.show()

    # Start the persistent telemetry session after login state reconciliation.
    _backend = get_backend_client()
    _backend.start()

    _original_excepthook = sys.excepthook

    def _report_unhandled_exception(exc_type, exc_value, exc_tb):
        if not issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
            try:
                _backend.report_error(
                    exc_value,
                    "app",
                    "unhandled_exception",
                    error_code="UNHANDLED_EXCEPTION",
                )
            except Exception:
                pass
        _original_excepthook(exc_type, exc_value, exc_tb)

    sys.excepthook = _report_unhandled_exception

    if hasattr(threading, "excepthook"):
        _original_threading_excepthook = threading.excepthook

        def _report_unhandled_thread_exception(args):
            if not issubclass(args.exc_type, (KeyboardInterrupt, SystemExit)):
                try:
                    _backend.report_error(
                        args.exc_value,
                        "app",
                        "background_thread",
                        error_code="UNHANDLED_THREAD_EXCEPTION",
                        metadata={"thread_name": getattr(args.thread, "name", "")},
                    )
                except Exception:
                    pass
            _original_threading_excepthook(args)

        threading.excepthook = _report_unhandled_thread_exception

    logger.info("应用启动完成")

    exit_code = app.exec()
    window.record_pending_operations_cancelled()
    _backend.shutdown(reason="normal_exit")
    sys.exit(exit_code)
