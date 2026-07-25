import logging

from PySide6.QtCore import QCoreApplication, QDate, QEvent, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeyEvent, QKeySequence, QShortcut, QTextCharFormat
from PySide6.QtWidgets import (
    QDateEdit,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from config.settings import settings


logger = logging.getLogger("TB_Auto")


class ClickableDateEdit(QDateEdit):
    """Date editor whose text area also opens the calendar popup."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lineEdit().installEventFilter(self)
        self.installEventFilter(self)
        self.setCursor(Qt.PointingHandCursor)
        self.lineEdit().setCursor(Qt.PointingHandCursor)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel:
            return True
        if obj == self.lineEdit() and event.type() == QEvent.MouseButtonRelease:
            if not self.calendarWidget().isVisible():
                key_event = QKeyEvent(QEvent.KeyPress, Qt.Key_F4, Qt.NoModifier)
                QCoreApplication.postEvent(self, key_event)
        return super().eventFilter(obj, event)


class DownloadWidget(QWidget):
    """Self-contained download form; MainWindow only schedules the worker."""

    start_signal = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        control_layout = QGridLayout()
        control_layout.setHorizontalSpacing(12)
        control_layout.setVerticalSpacing(8)
        control_layout.setColumnStretch(0, 1)
        control_layout.setColumnStretch(1, 3)

        control_layout.addWidget(QLabel("选择任务日期:"), 0, 0)
        control_layout.addWidget(QLabel("下载保存路径:"), 0, 1, 1, 2)

        self.date_picker = ClickableDateEdit()
        self.date_picker.setCalendarPopup(True)
        current_date = QDate.currentDate()
        self.date_picker.setDate(current_date)
        self.date_picker.setDateRange(
            QDate(current_date.year(), 1, 1), QDate(current_date.year(), 12, 31)
        )
        self.date_picker.setDisplayFormat("yyyy-MM-dd")
        self.date_picker.setFixedHeight(35)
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
            QDateEdit:hover { border-color: #80bdff; }
            QDateEdit::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 24px;
                border-left: 1px solid #e9ecef;
                background-color: #f8f9fa;
            }
            QDateEdit::drop-down:hover { background-color: #e2e6ea; }
            QDateEdit::down-arrow {
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #6c757d;
                margin-top: 2px;
            }
        """)
        self._setup_calendar()
        control_layout.addWidget(self.date_picker, 1, 0)

        self.path_input = QLineEdit()
        self.path_input.setPlaceholderText("请选择或输入保存路径...")
        self.path_input.setFixedHeight(35)
        default_path = settings.get("paths.download_dir", "")
        if default_path:
            self.path_input.setText(default_path)
        control_layout.addWidget(self.path_input, 1, 1)

        self.btn_select_path = QPushButton("浏览...")
        self.btn_select_path.setFixedHeight(35)
        self.btn_select_path.clicked.connect(self.select_download_path)
        control_layout.addWidget(self.btn_select_path, 1, 2)

        layout.addLayout(control_layout)

        action_layout = QHBoxLayout()
        action_layout.setContentsMargins(0, 4, 0, 0)
        action_layout.addStretch(1)
        self.btn_start = QPushButton("▶ 开始自动化下载任务")
        self.btn_start.setFixedHeight(38)
        self.btn_start.setMinimumWidth(210)
        self.btn_start.setStyleSheet("""
            QPushButton {
                background-color: #28a745;
                color: white;
                font-family: 'Microsoft YaHei';
                font-weight: bold;
                font-size: 14px;
                border: none;
                border-radius: 6px;
                padding: 0 16px;
            }
            QPushButton:hover { background-color: #218838; }
            QPushButton:pressed { background-color: #1e7e34; }
            QPushButton:disabled { background-color: #6c757d; }
        """)
        self.btn_start.clicked.connect(self.start_signal.emit)
        action_layout.addWidget(self.btn_start)
        layout.addLayout(action_layout)

    def _setup_calendar(self):
        calendar = self.date_picker.calendarWidget()
        calendar.setGridVisible(True)
        calendar.setStyleSheet("""
            QCalendarWidget { background: #ffffff; border: 1px solid #d1d5db; }
            QCalendarWidget QWidget { background: #ffffff; }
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
            QCalendarWidget QToolButton:hover { background: #f3f4f6; }
            QCalendarWidget QSpinBox, QCalendarWidget QComboBox {
                background: #ffffff;
                border: 1px solid #d1d5db;
                border-radius: 4px;
                color: #374151;
                padding: 2px 6px;
                min-height: 26px;
            }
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
                background: #ffffff;
                color: #374151;
            }
            QCalendarWidget QTableView::item:selected {
                background: #6b7280;
                color: #ffffff;
            }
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

        weekday_labels = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        font_metrics = QFontMetrics(calendar.font())
        cell = max(44, max(font_metrics.horizontalAdvance(s) for s in weekday_labels) + 18)
        calendar.setMinimumSize(cell * 7 + 24, cell * 7 + 96)

        today = QDate.currentDate()
        today_format = QTextCharFormat()
        today_format.setBackground(QColor("#FFF7D6"))
        today_format.setForeground(QColor("#374151"))
        today_format.setFontWeight(QFont.Normal)
        calendar.setDateTextFormat(today, today_format)
        calendar.setAccessibleDescription(
            f"aria-current=date; today={today.toString('yyyy-MM-dd')}"
        )

        nav_bar = calendar.findChild(QWidget, "qt_calendar_navigationbar")
        if nav_bar is None or nav_bar.layout() is None:
            return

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
            QToolButton:hover { background: #e5e7eb; }
            QToolButton:disabled { color: #9ca3af; border-color: #e5e7eb; }
        """)
        nav_bar.layout().addWidget(btn_today)

        def go_today():
            calendar.setCurrentPage(today.year(), today.month())
            calendar.setSelectedDate(today)
            calendar.update()
            calendar.setFocus()

        def update_today_button_enabled(*_):
            btn_today.setEnabled(
                calendar.yearShown() != today.year()
                or calendar.monthShown() != today.month()
            )

        btn_today.clicked.connect(go_today)
        calendar.currentPageChanged.connect(update_today_button_enabled)
        QShortcut(QKeySequence("Ctrl+T"), calendar, activated=go_today)
        update_today_button_enabled()

    def select_download_path(self):
        path = QFileDialog.getExistingDirectory(
            self, "选择下载保存路径", self.path_input.text() or ""
        )
        if path:
            self.path_input.setText(path)
            self.save_path_to_config(path)

    def save_path_to_config(self, path):
        try:
            settings.set("paths.download_dir", path)
            logger.info(f"✅ 配置已更新 (路径: {path})")
        except Exception as exc:
            logger.error(f"❌ 配置保存失败: {exc}")

    def automation_started(self):
        self.btn_start.setEnabled(False)
        self.date_picker.setEnabled(False)
        self.path_input.setEnabled(False)
        self.btn_select_path.setEnabled(False)

    def automation_finished(self):
        self.btn_start.setEnabled(True)
        self.date_picker.setEnabled(True)
        self.path_input.setEnabled(True)
        self.btn_select_path.setEnabled(True)

    def sizeHint(self):
        return QSize(760, 126)

    def minimumSizeHint(self):
        return QSize(520, 118)
