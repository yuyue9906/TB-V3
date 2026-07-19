from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget


class SoftwareChangeWidget(QWidget):
    start_signal = Signal(str, str, str, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(15)

        title = QLabel("软件变更流程")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #212529;")
        layout.addWidget(title)

        hint = QLabel("请先填写任务标题、项目号和迭代匹配文本，启动后会自动创建任务并选择对应字段。")
        hint.setStyleSheet("font-size: 14px; color: #6c757d;")
        layout.addWidget(hint)

        title_label = QLabel("任务标题*:")
        title_label.setStyleSheet("font-weight: bold; color: #d9534f; font-size: 13px;")
        layout.addWidget(title_label)

        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("请输入要创建的任务标题")
        self.title_input.setText("编码变更任务")
        self.title_input.setMinimumHeight(40)
        self.title_input.setStyleSheet(self._input_style())
        layout.addWidget(self.title_input)

        project_label = QLabel("项目号*:")
        project_label.setStyleSheet("font-weight: bold; color: #d9534f; font-size: 13px;")
        layout.addWidget(project_label)

        self.project_input = QLineEdit()
        self.project_input.setPlaceholderText("请输入项目号，例如 32076-P8S200A")
        self.project_input.setText("61673")
        self.project_input.setMinimumHeight(40)
        self.project_input.setStyleSheet(self._input_style())
        layout.addWidget(self.project_input)

        iteration_label = QLabel("迭代匹配文本*:")
        iteration_label.setStyleSheet("font-weight: bold; color: #d9534f; font-size: 13px;")
        layout.addWidget(iteration_label)

        self.iteration_input = QLineEdit()
        self.iteration_input.setPlaceholderText("请输入项目号+版本号，例如 61510-2.0")
        self.iteration_input.setText("61673-1.2")
        self.iteration_input.setMinimumHeight(40)
        self.iteration_input.setStyleSheet(self._input_style())
        layout.addWidget(self.iteration_input)

        from config.settings import settings

        project_engineer_label = QLabel("项目工程师*:")
        project_engineer_label.setStyleSheet(
            "font-weight: bold; color: #d9534f; font-size: 13px;"
        )
        layout.addWidget(project_engineer_label)

        self.project_engineer_input = QLineEdit()
        self.project_engineer_input.setPlaceholderText("请输入两个流程共用的项目工程师")
        self.project_engineer_input.setText(
            settings.get("software_change.project_engineer", "刘虹谊")
        )
        self.project_engineer_input.setMinimumHeight(40)
        self.project_engineer_input.setStyleSheet(self._input_style())
        layout.addWidget(self.project_engineer_input)

        firmware_compiler_label = QLabel("固件编译人员*:")
        firmware_compiler_label.setStyleSheet(
            "font-weight: bold; color: #d9534f; font-size: 13px;"
        )
        layout.addWidget(firmware_compiler_label)

        self.firmware_compiler_input = QLineEdit()
        self.firmware_compiler_input.setPlaceholderText("请输入固件编译流程执行人")
        self.firmware_compiler_input.setText(
            settings.get("software_change.firmware_compiler", "何佳薇")
        )
        self.firmware_compiler_input.setMinimumHeight(40)
        self.firmware_compiler_input.setStyleSheet(self._input_style())
        layout.addWidget(self.firmware_compiler_input)

        self.btn_start = QPushButton("▶ 开始软件变更流程")
        self.btn_start.setMinimumHeight(64)
        self.btn_start.setMinimumWidth(320)
        self.btn_start.setMaximumWidth(420)
        self.btn_start.setStyleSheet("""
            QPushButton {
                background-color: #0d6efd;
                color: white;
                font-family: 'Microsoft YaHei';
                font-weight: bold;
                font-size: 20px;
                border: none;
                border-radius: 8px;
                padding: 0px 20px;
            }
            QPushButton:hover {
                background-color: #0b5ed7;
                margin-top: 1px;
                margin-bottom: -1px;
            }
            QPushButton:pressed {
                background-color: #0a58ca;
                margin-top: 2px;
                margin-bottom: -2px;
            }
            QPushButton:disabled {
                background-color: #6c757d;
            }
        """)
        self.btn_start.clicked.connect(self.start_automation)

        layout.addWidget(self.btn_start)
        layout.addStretch(1)

    def _input_style(self):
        return """
            QLineEdit {
                border: 1px solid #ced4da;
                border-radius: 4px;
                padding: 6px 10px;
                background-color: white;
                color: #212529;
                selection-background-color: #0d6efd;
                selection-color: white;
                font-size: 14px;
            }
            QLineEdit::placeholder {
                color: #6c757d;
            }
            QLineEdit:focus {
                border: 1px solid #80bdff;
            }
            QLineEdit:disabled {
                background-color: #e9ecef;
                color: #6c757d;
            }
        """

    def start_automation(self):
        task_title = self.title_input.text().strip()
        project_number = self.project_input.text().strip()
        iteration_text = self.iteration_input.text().strip()
        project_engineer = self.project_engineer_input.text().strip()
        firmware_compiler = self.firmware_compiler_input.text().strip()

        if not task_title:
            QMessageBox.warning(self, "数据缺失", "请先填写任务标题，再启动软件变更流程。")
            self.title_input.setFocus()
            return

        if not project_number:
            QMessageBox.warning(self, "数据缺失", "请先填写项目号，再启动软件变更流程。")
            self.project_input.setFocus()
            return

        if not iteration_text:
            QMessageBox.warning(self, "数据缺失", "请先填写迭代匹配文本，再启动软件变更流程。")
            self.iteration_input.setFocus()
            return

        if not project_engineer:
            QMessageBox.warning(self, "数据缺失", "请先填写项目工程师，再启动软件变更流程。")
            self.project_engineer_input.setFocus()
            return

        if not firmware_compiler:
            QMessageBox.warning(self, "数据缺失", "请先填写固件编译人员，再启动软件变更流程。")
            self.firmware_compiler_input.setFocus()
            return

        from config.settings import settings

        settings.set("software_change.project_engineer", project_engineer)
        settings.set("software_change.firmware_compiler", firmware_compiler)

        self.start_signal.emit(
            task_title,
            project_number,
            iteration_text,
            project_engineer,
            firmware_compiler,
        )

    def automation_started(self):
        self.btn_start.setEnabled(False)
        self.title_input.setEnabled(False)
        self.project_input.setEnabled(False)
        self.iteration_input.setEnabled(False)
        self.project_engineer_input.setEnabled(False)
        self.firmware_compiler_input.setEnabled(False)

    def automation_finished(self):
        self.btn_start.setEnabled(True)
        self.title_input.setEnabled(True)
        self.project_input.setEnabled(True)
        self.iteration_input.setEnabled(True)
        self.project_engineer_input.setEnabled(True)
        self.firmware_compiler_input.setEnabled(True)
