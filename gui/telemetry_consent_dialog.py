"""User-facing opt-in and privacy controls for TB-V3 telemetry."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from config.settings import settings
from utils.privacy_consent import current_decision, record_decision, should_prompt


class TelemetryConsentDialog(QDialog):
    """A neutral, non-blocking choice: consent is never preselected."""

    def __init__(self, parent=None, *, preferences: bool = False):
        super().__init__(parent)
        self.decision: Optional[bool] = None
        self.preferences = preferences
        self.setWindowTitle("TB-V3 数据与隐私")
        self.setModal(True)
        self.resize(650, 560)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)

        title = QLabel("帮助改进 TB-V3，并在后台显示真实运行情况")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #1f2937;")
        title.setWordWrap(True)
        layout.addWidget(title)

        intro = QLabel(
            "遥测是可选的。无论你是否同意，下载、上传和软件变更等核心功能都可以继续使用。"
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #374151;")
        layout.addWidget(intro)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 8, 0)
        details = QLabel(
            "<b>采集目的</b><br>"
            "用于判断在线人数和在线用户、统计功能使用次数与耗时、定位运行异常，并形成按用户查看的真实行为报表。<br><br>"
            "<b>同意后会发送</b><br>"
            "• 登录后可识别的用户姓名；无法识别时使用随机安装编号并显示为“待识别”<br>"
            "• 随机安装编号、软件版本、会话开始/结束时间和在线心跳<br>"
            "• 当前功能和动作、成功/失败/取消状态、使用次数与耗时<br>"
            "• 脱敏后的异常类型、错误摘要、接口方向、状态码、报文大小和耗时<br><br>"
            "<b>不会发送</b><br>"
            "密码、Token、Cookie、登录状态文件、文档正文、完整文件内容、完整本地路径、屏幕内容、键盘鼠标记录或精确位置。普通自然语言日志默认不上报。<br><br>"
            "<b>传输与保留</b><br>"
            "数据通过 HTTPS 发送到 TB-V3 管理服务器（47.102.140.22:8443）。结构化遥测和异常默认最多保留 365 天，管理员可以缩短保留期。<br><br>"
            "<b>你的选择</b><br>"
            "同意后，本机以后启动 TB-V3 时会自动上报，直到你撤回。你可以随时在主界面的“数据与隐私”中撤回；撤回会立即停止上报并清除本机待发队列、安装编号和安装凭据。"
        )
        details.setTextFormat(Qt.RichText)
        details.setWordWrap(True)
        details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        details.setStyleSheet(
            "QLabel { color: #374151; font-size: 13px; line-height: 1.5; "
            "background: #f9fafb; border: 1px solid #e5e7eb; "
            "border-radius: 6px; padding: 14px; }"
        )
        body_layout.addWidget(details)
        body_layout.addStretch()
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)

        current = current_decision(settings)
        if self.preferences:
            state_text = "当前状态：已同意并开启" if current else "当前状态：未开启"
            state = QLabel(state_text)
            state.setStyleSheet("font-weight: bold; color: #374151;")
            layout.addWidget(state)

        buttons = QHBoxLayout()
        buttons.addStretch()
        decline = QPushButton(
            "撤回同意并停止上报" if self.preferences and current else "不同意并继续使用"
        )
        decline.setAutoDefault(False)
        decline.clicked.connect(lambda: self._choose(False))
        agree = QPushButton("同意并开启")
        agree.setAutoDefault(False)
        agree.clicked.connect(lambda: self._choose(True))
        agree.setStyleSheet(
            "QPushButton { background: #0d6efd; color: white; border: none; "
            "border-radius: 4px; padding: 8px 16px; }"
            "QPushButton:hover { background: #0b5ed7; }"
        )
        buttons.addWidget(decline)
        buttons.addWidget(agree)
        layout.addLayout(buttons)

    def _choose(self, accepted: bool) -> None:
        self.decision = accepted
        self.accept()


def prompt_for_first_run(parent=None) -> Optional[bool]:
    """Prompt once per notice version; closing leaves the user undecided."""
    if not should_prompt(settings):
        return current_decision(settings)
    dialog = TelemetryConsentDialog(parent)
    dialog.exec()
    if dialog.decision is not None:
        record_decision(settings, dialog.decision)
    return dialog.decision


def edit_privacy_preferences(parent=None) -> Optional[bool]:
    """Show current privacy controls and persist a changed explicit choice."""
    before = current_decision(settings)
    dialog = TelemetryConsentDialog(parent, preferences=True)
    dialog.exec()
    if dialog.decision is None or dialog.decision == before:
        return None
    record_decision(settings, dialog.decision)
    return dialog.decision
