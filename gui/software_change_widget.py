import os
import re

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QDoubleValidator, QPalette
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from config.settings import settings
from gui.upload_widget import DragDropArea


class SoftwareChangeWidget(QWidget):
    start_signal = Signal(str, str, str, str, str, str, str)
    upload_change_signal = Signal(list, str)

    PROJECT_ENGINEERS = ("刘虹谊", "顾坤梅", "杨晓菲", "钟覃燕")
    FIRMWARE_COMPILERS = ("何佳薇", "邱小娟")

    _PROJECT_ITERATION_PATTERN = re.compile(
        r"^(?P<project_number>\d{5})-(?P<iteration>.+)$"
    )
    SOFTWARE_TITLE_SUFFIX = "-软件开发"
    FIRMWARE_TITLE_SUFFIX = "-固件编译发行"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.change_file_paths = []
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        form = QGridLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(9)
        form.setColumnMinimumWidth(0, 84)
        form.setColumnMinimumWidth(2, 104)
        form.setColumnStretch(1, 1)
        form.setColumnStretch(3, 1)

        title_parts = QHBoxLayout()
        title_parts.setContentsMargins(0, 0, 0, 0)
        title_parts.setSpacing(12)

        self.change_type_input = QComboBox()
        self.change_type_input.addItems(("变更1", "变更2"))
        self.change_type_input.setFixedHeight(34)
        self.change_type_input.setStyleSheet(self._combo_style())

        self.project_input = self._create_history_combo(
            settings.get("software_change.project_history", []),
            "51434-1.6",
        )
        self.project_input.setToolTip(
            "请填写“5 位数字项目号-版本号”；可展开选择历史记录，"
            "系统使用前 5 位选择项目，完整内容匹配迭代"
        )

        self.title_input = self._create_history_combo(
            settings.get("software_change.title_content_history", []),
            "请输入标题内容",
        )
        self.title_input.setToolTip(
            "可展开选择以前填写过的任务标题内容；"
            "系统会自动组合变更类型、项目号和标题内容"
        )

        title_parts.addWidget(self.change_type_input, 1)
        title_parts.addWidget(self.project_input, 1)
        title_parts.addWidget(self.title_input, 1)
        form.addWidget(self._label("任务标题", required=True), 0, 0)
        form.addLayout(title_parts, 0, 1, 1, 3)

        preview_layout = QVBoxLayout()
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(1)
        preview_caption = QLabel("最终写入标题")
        preview_caption.setStyleSheet(
            "font-size: 12px; font-weight: bold; color: #212529;"
        )
        preview_layout.addWidget(preview_caption)

        self.software_title_preview = QLabel()
        self.software_title_preview.setWordWrap(True)
        self.software_title_preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.software_title_preview.setStyleSheet("font-size: 12px; color: #0d6efd;")
        preview_layout.addWidget(self.software_title_preview)

        self.firmware_title_preview = QLabel()
        self.firmware_title_preview.setWordWrap(True)
        self.firmware_title_preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.firmware_title_preview.setStyleSheet("font-size: 12px; color: #198754;")
        preview_layout.addWidget(self.firmware_title_preview)
        form.addLayout(preview_layout, 1, 1, 1, 3)

        self.project_engineer_input = self._create_editable_combo(
            str(settings.get("software_change.project_engineer", "刘虹谊") or ""),
            self.PROJECT_ENGINEERS,
        )
        self.project_engineer_input.setToolTip("成功启动流程时记忆到本机配置")
        form.addWidget(self._label("项目工程师", required=True), 2, 0)
        form.addWidget(self.project_engineer_input, 2, 1)

        self.firmware_compiler_input = self._create_editable_combo(
            str(settings.get("software_change.firmware_compiler", "何佳薇") or ""),
            self.FIRMWARE_COMPILERS,
        )
        self.firmware_compiler_input.setToolTip("成功启动流程时记忆到本机配置")
        form.addWidget(self._label("固件编译人员", required=True), 2, 2)
        form.addWidget(self.firmware_compiler_input, 2, 3)

        self.work_hours_input = self._create_hours_input("例如：0.5")
        self.work_hours_input.setText("0.5")
        form.addWidget(self._label("工时", required=True), 3, 0)
        form.addWidget(self.work_hours_input, 3, 1)

        self.change_type_input.currentTextChanged.connect(self._update_title_previews)
        self.project_input.currentTextChanged.connect(self._update_title_previews)
        self.title_input.currentTextChanged.connect(self._update_title_previews)
        self._update_title_previews()

        layout.addLayout(form)

        action_layout = QHBoxLayout()
        action_layout.setContentsMargins(0, 2, 0, 0)
        action_layout.addStretch(1)
        self.btn_start = QPushButton("开始软件变更流程")
        self.btn_start.setFixedHeight(38)
        self.btn_start.setMinimumWidth(176)
        self.btn_start.setCursor(Qt.PointingHandCursor)
        self.btn_start.setStyleSheet("""
            QPushButton {
                background-color: #0d6efd;
                color: white;
                font-family: 'Microsoft YaHei';
                font-weight: bold;
                font-size: 14px;
                border: none;
                border-radius: 6px;
                padding: 0 16px;
            }
            QPushButton:hover { background-color: #0b5ed7; }
            QPushButton:pressed { background-color: #0a58ca; }
            QPushButton:disabled { background-color: #6c757d; }
        """)
        self.btn_start.clicked.connect(self.start_automation)
        action_layout.addWidget(self.btn_start)
        layout.addLayout(action_layout)

        divider = QFrame()
        divider.setFrameShape(QFrame.HLine)
        divider.setStyleSheet("color: #dee2e6;")
        layout.addWidget(divider)

        upload_title = QLabel("上传变更文件")
        upload_title.setStyleSheet(
            "font-size: 13px; font-weight: bold; color: #212529;"
        )
        layout.addWidget(upload_title)

        upload_layout = QHBoxLayout()
        upload_layout.setContentsMargins(0, 0, 0, 0)
        upload_layout.setSpacing(12)

        self.change_drop_area = DragDropArea()
        self.change_drop_area.setMinimumHeight(78)
        self.change_drop_area.setMaximumHeight(105)
        self.change_drop_area.set_text(
            "将需要更新的文档逐个拖拽至此\n"
            "至少包含“SVN路径&软件变更说明”"
        )
        self.change_drop_area.files_dropped.connect(
            self._add_change_files
        )
        upload_layout.addWidget(self.change_drop_area, 1)

        upload_controls = QVBoxLayout()
        upload_controls.setContentsMargins(0, 0, 0, 0)
        upload_controls.setSpacing(6)

        reviewer_layout = QHBoxLayout()
        reviewer_layout.setContentsMargins(0, 0, 0, 0)
        reviewer_layout.addWidget(self._label("审核人", required=True))
        self.change_reviewer_input = self._create_input(
            str(
                settings.get(
                    "software_change.upload_reviewer_name", ""
                )
                or ""
            ),
            "例如：张宝",
        )
        self.change_reviewer_input.setFixedWidth(145)
        self.change_reviewer_input.textChanged.connect(
            self._save_change_reviewer
        )
        reviewer_layout.addWidget(self.change_reviewer_input)
        upload_controls.addLayout(reviewer_layout)

        self.btn_clear_change_files = QPushButton("清空已选文档")
        self.btn_clear_change_files.setFixedHeight(28)
        self.btn_clear_change_files.clicked.connect(
            self._reset_change_files
        )
        upload_controls.addWidget(self.btn_clear_change_files)

        self.btn_upload_change = QPushButton("上传变更文件")
        self.btn_upload_change.setFixedHeight(38)
        self.btn_upload_change.setMinimumWidth(220)
        self.btn_upload_change.setCursor(Qt.PointingHandCursor)
        self.btn_upload_change.setStyleSheet("""
            QPushButton {
                background-color: #198754;
                color: white;
                font-family: 'Microsoft YaHei';
                font-weight: bold;
                font-size: 14px;
                border: none;
                border-radius: 6px;
                padding: 0 16px;
            }
            QPushButton:hover { background-color: #157347; }
            QPushButton:pressed { background-color: #146c43; }
            QPushButton:disabled { background-color: #6c757d; }
        """)
        self.btn_upload_change.clicked.connect(self.start_change_upload)
        upload_controls.addWidget(self.btn_upload_change)
        upload_layout.addLayout(upload_controls)
        layout.addLayout(upload_layout)

    def _create_input(self, text, placeholder):
        line_edit = QLineEdit()
        line_edit.setText(text)
        line_edit.setPlaceholderText(placeholder)
        line_edit.setFixedHeight(34)
        palette = line_edit.palette()
        palette.setColor(QPalette.Text, QColor("#212529"))
        palette.setColor(QPalette.PlaceholderText, QColor("#868e96"))
        line_edit.setPalette(palette)
        line_edit.setStyleSheet(self._input_style())
        line_edit.setPalette(palette)
        return line_edit

    def _create_editable_combo(self, text, options):
        combo = QComboBox()
        combo.setEditable(True)
        combo.addItems(options)
        combo.setEditText(text)
        combo.setFixedHeight(34)
        palette = combo.palette()
        palette.setColor(QPalette.Text, QColor("#212529"))
        palette.setColor(QPalette.ButtonText, QColor("#212529"))
        combo.setPalette(palette)
        combo.lineEdit().setPalette(palette)
        combo.setStyleSheet(self._combo_style())
        combo.setPalette(palette)
        combo.lineEdit().setPalette(palette)
        return combo

    @staticmethod
    def _normalize_history(values):
        """清理旧配置中的历史值，并保持原有先后顺序。"""
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, (list, tuple)):
            return []

        normalized = []
        seen = set()
        for raw_value in values:
            value = str(raw_value or "").strip()
            if not value or value in seen:
                continue
            normalized.append(value)
            seen.add(value)
        return normalized

    @classmethod
    def _history_with_latest(cls, values, latest):
        """将最新有效值移到历史首位，重复使用时不产生重复选项。"""
        latest = str(latest or "").strip()
        history = cls._normalize_history(values)
        if not latest:
            return history
        return [latest] + [value for value in history if value != latest]

    def _create_history_combo(self, values, placeholder):
        history = self._normalize_history(values)
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.NoInsert)
        combo.addItems(history)
        combo.setCurrentIndex(0 if history else -1)
        combo.setFixedHeight(34)
        combo.lineEdit().setPlaceholderText(placeholder)

        palette = combo.palette()
        palette.setColor(QPalette.Text, QColor("#212529"))
        palette.setColor(QPalette.ButtonText, QColor("#212529"))
        palette.setColor(QPalette.PlaceholderText, QColor("#868e96"))
        combo.setPalette(palette)
        combo.lineEdit().setPalette(palette)
        combo.setStyleSheet(self._combo_style())
        return combo

    def _save_history_value(self, config_key, combo, value):
        """持久化历史并立即刷新下拉选项，最近使用的记录排在首位。"""
        value = str(value or "").strip()
        if not value:
            return

        existing = [
            combo.itemText(index)
            for index in range(combo.count())
        ]
        history = self._history_with_latest(existing, value)
        settings.set(config_key, history)

        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItems(history)
            combo.setCurrentIndex(0)
            combo.setEditText(value)
        finally:
            combo.blockSignals(False)

    def _create_hours_input(self, placeholder):
        line_edit = self._create_input("", placeholder)
        line_edit.setValidator(QDoubleValidator(0.01, 9999.99, 2, line_edit))
        line_edit.setToolTip("请输入大于 0 的工时数字，最多保留两位小数")
        return line_edit

    @staticmethod
    def _label(text, required=False):
        if required:
            label = QLabel(f"{text} <span style='color:#dc3545;'>*</span>")
            label.setTextFormat(Qt.RichText)
        else:
            label = QLabel(text)
        label.setStyleSheet("font-size: 13px; color: #212529;")
        label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        return label

    @staticmethod
    def _input_style():
        return """
            QLineEdit {
                border: 1px solid #ced4da;
                border-radius: 4px;
                padding: 5px 9px;
                background-color: white;
                selection-background-color: #0d6efd;
                selection-color: white;
                font-size: 13px;
            }
            QLineEdit:focus { border-color: #80bdff; }
            QLineEdit:disabled { background-color: #e9ecef; color: #6c757d; }
        """

    @staticmethod
    def _combo_style():
        return """
            QComboBox {
                border: 1px solid #ced4da;
                border-radius: 4px;
                padding: 3px 7px;
                background-color: white;
                color: #212529;
                font-size: 13px;
            }
            QComboBox:focus { border-color: #80bdff; }
            QComboBox:disabled { background-color: #e9ecef; color: #6c757d; }
            QComboBox QLineEdit { color: #212529; background-color: white; }
            QComboBox QAbstractItemView {
                color: #212529;
                background-color: white;
                selection-color: white;
                selection-background-color: #0d6efd;
            }
        """

    def _compose_task_title(self):
        change_type = self.change_type_input.currentText().strip()
        project_value = self.project_input.currentText().strip()
        title_content = self.title_input.currentText().strip()
        if not change_type or not project_value or not title_content:
            return ""
        return f"{change_type}-{project_value} {title_content}"

    def _update_title_previews(self, _value=None):
        base_title = self._compose_task_title()
        if not base_title:
            self.software_title_preview.setText("软件开发：—")
            self.firmware_title_preview.setText("固件编译：—")
            return
        self.software_title_preview.setText(
            f"软件开发：{base_title}{self.SOFTWARE_TITLE_SUFFIX}"
        )
        self.firmware_title_preview.setText(
            f"固件编译：{base_title}{self.FIRMWARE_TITLE_SUFFIX}"
        )

    def _parse_project_input(self):
        value = self.project_input.currentText().strip()
        match = self._PROJECT_ITERATION_PATTERN.fullmatch(value)
        if match is None:
            return None
        return match.group("project_number"), value

    def start_automation(self):
        task_title = self._compose_task_title()
        project_value = self.project_input.currentText().strip()
        title_content = self.title_input.currentText().strip()
        project_engineer = self.project_engineer_input.currentText().strip()
        firmware_compiler = self.firmware_compiler_input.currentText().strip()
        work_hours = self.work_hours_input.text().strip()

        required_fields = (
            (title_content, self.title_input, "请先填写任务标题内容，再启动软件变更流程。"),
            (project_value, self.project_input, "请先填写项目号，再启动软件变更流程。"),
            (project_engineer, self.project_engineer_input, "请先填写项目工程师，再启动软件变更流程。"),
            (firmware_compiler, self.firmware_compiler_input, "请先填写固件编译人员，再启动软件变更流程。"),
            (work_hours, self.work_hours_input, "请先填写软件编码流程的工时。"),
        )
        for value, field, message in required_fields:
            if value:
                continue
            QMessageBox.warning(self, "数据缺失", message)
            field.setFocus()
            return

        project_values = self._parse_project_input()
        if project_values is None:
            QMessageBox.warning(
                self,
                "格式错误",
                "项目号请按“5 位数字项目号-版本号”填写，例如 61673-1.2。",
            )
            self.project_input.setFocus()
            self.project_input.lineEdit().selectAll()
            return
        project_number, iteration_text = project_values

        try:
            valid_hours = float(work_hours) > 0
        except ValueError:
            valid_hours = False
        if not valid_hours:
            QMessageBox.warning(self, "格式错误", "工时必须是大于 0 的数字。")
            self.work_hours_input.setFocus()
            self.work_hours_input.selectAll()
            return

        settings.set("software_change.project_engineer", project_engineer)
        settings.set("software_change.firmware_compiler", firmware_compiler)
        self._save_history_value(
            "software_change.project_history",
            self.project_input,
            project_value,
        )
        self._save_history_value(
            "software_change.title_content_history",
            self.title_input,
            title_content,
        )

        self.start_signal.emit(
            task_title,
            project_number,
            iteration_text,
            project_engineer,
            firmware_compiler,
            work_hours,
            title_content,
        )

    def _add_change_files(self, paths):
        if not paths:
            return
        rejected = []
        for raw_path in paths:
            path = os.path.normpath(str(raw_path).strip())
            if not os.path.isfile(path):
                rejected.append(os.path.basename(path) or path)
                continue
            if path not in self.change_file_paths:
                self.change_file_paths.append(path)

        if rejected:
            QMessageBox.warning(
                self,
                "已忽略文件夹",
                "这里只接受单个文档，已忽略："
                + "、".join(rejected),
            )

        if not self.change_file_paths:
            return
        display_names = [
            f"{index}. {os.path.basename(path)}"
            for index, path in enumerate(self.change_file_paths, 1)
        ]
        self.change_drop_area.set_text(
            "已选择文档：\n" + "\n".join(display_names)
        )

    def _save_change_reviewer(self, value):
        settings.set(
            "software_change.upload_reviewer_name",
            str(value).strip(),
        )

    def _reset_change_files(self):
        self.change_file_paths.clear()
        self.change_drop_area.set_text(
            "将需要更新的文档逐个拖拽至此\n"
            "至少包含“SVN路径&软件变更说明”"
        )

    def start_change_upload(self):
        reviewer_name = self.change_reviewer_input.text().strip()
        if not self.change_file_paths:
            QMessageBox.warning(
                self,
                "未选择文件",
                "请先拖入需要关联并更新版本的文档。",
            )
            return
        missing_paths = [
            path for path in self.change_file_paths
            if not os.path.isfile(path)
        ]
        if missing_paths:
            QMessageBox.warning(
                self,
                "文件不存在",
                "以下文件已不存在，请重新拖入：\n"
                + "\n".join(missing_paths),
            )
            return
        if not any(
            "SVN路径&软件变更说明" in os.path.basename(path)
            for path in self.change_file_paths
        ):
            QMessageBox.warning(
                self,
                "缺少必需文档",
                "拖入的文档中必须至少包含一个"
                "“SVN路径&软件变更说明”文档。",
            )
            return
        if not reviewer_name:
            QMessageBox.warning(
                self,
                "数据缺失",
                "请先填写审核人，再上传变更文件。",
            )
            self.change_reviewer_input.setFocus()
            return
        self._save_change_reviewer(reviewer_name)
        self.upload_change_signal.emit(
            list(self.change_file_paths), reviewer_name
        )

    def change_upload_started(self):
        self.btn_upload_change.setEnabled(False)
        self.btn_clear_change_files.setEnabled(False)
        self.change_reviewer_input.setEnabled(False)
        self.change_drop_area.setEnabled(False)

    def change_upload_finished(self):
        self.btn_upload_change.setEnabled(True)
        self.btn_clear_change_files.setEnabled(True)
        self.change_reviewer_input.setEnabled(True)
        self.change_drop_area.setEnabled(True)
        self._reset_change_files()

    def automation_started(self):
        self.btn_start.setEnabled(False)
        for field in self._input_fields():
            field.setEnabled(False)

    def automation_finished(self):
        self.btn_start.setEnabled(True)
        for field in self._input_fields():
            field.setEnabled(True)

    def _input_fields(self):
        return (
            self.title_input,
            self.project_input,
            self.change_type_input,
            self.project_engineer_input,
            self.firmware_compiler_input,
            self.work_hours_input,
        )

    def sizeHint(self):
        return QSize(760, 390)

    def minimumSizeHint(self):
        return QSize(620, 365)
