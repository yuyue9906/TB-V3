import os
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                               QPushButton, QListWidget, QListWidgetItem, QFileDialog, QProgressBar,
                               QFrame, QLineEdit, QSizePolicy)
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QColor, QDoubleValidator, QPalette
from config.settings import settings

class DragDropArea(QFrame):
    files_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setStyleSheet("""
            QFrame {
                border: 2px dashed #adb5bd;
                border-radius: 8px;
                background-color: #f8f9fa;
            }
            QFrame:hover {
                border-color: #0d6efd;
                background-color: #e9ecef;
            }
        """)
        layout = QVBoxLayout(self)
        self.label = QLabel("将文件夹或文件拖拽至此\n或点击下方按钮选择")
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setStyleSheet("color: #6c757d; font-size: 14px; border: none; background: transparent;")
        layout.addWidget(self.label)
        self.setMinimumHeight(120)

    def set_text(self, text):
        self.label.setText(text)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.accept()
            self.setStyleSheet("""
                QFrame {
                    border: 2px dashed #0d6efd;
                    border-radius: 8px;
                    background-color: #e2e3e5;
                }
            """)
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.setStyleSheet("""
            QFrame {
                border: 2px dashed #adb5bd;
                border-radius: 8px;
                background-color: #f8f9fa;
            }
        """)

    def dropEvent(self, event):
        self.setStyleSheet("""
            QFrame {
                border: 2px dashed #198754;
                border-radius: 8px;
                background-color: #f8f9fa;
            }
        """)
        urls = event.mimeData().urls()
        paths = [url.toLocalFile() for url in urls]
        self.files_dropped.emit(paths)

class UploadWidget(QWidget):
    start_upload_signal = Signal(list, str, str) # 待上传项目/文件列表, 实际工时, 审核人

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pending_items = []
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(15)

        # 拖拽区 (占满大部分空间)
        self.drop_area = DragDropArea()
        self.drop_area.files_dropped.connect(self.add_items)
        layout.addWidget(self.drop_area, stretch=1)

        # 底部：进度与操作区
        bottom_layout = QHBoxLayout()
        bottom_layout.setAlignment(Qt.AlignBottom)

        # 左侧：进度条
        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setMinimumHeight(48)  # 和右侧按钮区域高度匹配
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                border: 1px solid #ced4da;
                border-radius: 6px;
                text-align: center;
                background-color: #f8f9fa;
                font-size: 14px;
                font-weight: bold;
            }
            QProgressBar::chunk {
                background-color: #0d6efd;
                border-radius: 5px;
            }
        """)
        bottom_layout.addWidget(self.progress_bar, stretch=1)

        # 右侧：审核人、工时输入与上传按钮 (垂直排列)
        right_panel_layout = QVBoxLayout()
        right_panel_layout.setSpacing(5)

        # 审核人输入区。内容发生变化时立即落盘，下次启动自动恢复。
        reviewer_layout = QHBoxLayout()
        reviewer_label = QLabel("审核人*:")
        reviewer_label.setFixedWidth(70)
        reviewer_label.setStyleSheet("font-weight: bold; color: #d9534f; font-size: 13px;")
        self.reviewer_input = QLineEdit()
        self.reviewer_input.setPlaceholderText("必填, 如: 杜强")
        self.reviewer_input.setFixedWidth(120)
        self.reviewer_input.setMaxLength(50)
        self.reviewer_input.setText(str(settings.get("upload.reviewer_name", "") or ""))
        reviewer_palette = self.reviewer_input.palette()
        reviewer_palette.setColor(QPalette.Text, QColor("#212529"))
        reviewer_palette.setColor(QPalette.PlaceholderText, QColor("#868e96"))
        self.reviewer_input.setPalette(reviewer_palette)
        self.reviewer_input.setStyleSheet("""
            QLineEdit {
                border: 1px solid #ced4da;
                border-radius: 4px;
                padding: 4px;
                background-color: white;
            }
            QLineEdit:focus {
                border: 1px solid #80bdff;
            }
        """)
        # Qt 样式表会重建控件 palette，必须在样式设置后重新应用占位色。
        self.reviewer_input.setPalette(reviewer_palette)
        self.reviewer_input.textChanged.connect(self._save_reviewer_name)
        reviewer_layout.addWidget(reviewer_label)
        reviewer_layout.addWidget(self.reviewer_input)
        right_panel_layout.addLayout(reviewer_layout)

        # 实际工时输入区
        hours_layout = QHBoxLayout()
        hours_label = QLabel("实际工时*:")
        hours_label.setFixedWidth(70)
        hours_label.setStyleSheet("font-weight: bold; color: #d9534f; font-size: 13px;") # 红色标识必填
        self.hours_input = QLineEdit()
        self.hours_input.setPlaceholderText("必填, 如: 2.5")
        self.hours_input.setFixedWidth(100)
        self.hours_input.setValidator(QDoubleValidator(0, 999.9, 1, self))
        hours_palette = self.hours_input.palette()
        hours_palette.setColor(QPalette.Text, QColor("#212529"))
        hours_palette.setColor(QPalette.PlaceholderText, QColor("#868e96"))
        self.hours_input.setPalette(hours_palette)
        self.hours_input.setStyleSheet("""
            QLineEdit {
                border: 1px solid #ced4da;
                border-radius: 4px;
                padding: 4px;
                background-color: white;
            }
            QLineEdit:focus {
                border: 1px solid #80bdff;
            }
        """)
        self.hours_input.setPalette(hours_palette)
        hours_layout.addWidget(hours_label)
        hours_layout.addWidget(self.hours_input)
        
        right_panel_layout.addLayout(hours_layout)

        # 开始上传按钮
        self.btn_upload = QPushButton("🚀 开始上传")
        self.btn_upload.setMinimumHeight(48)
        self.btn_upload.setMinimumWidth(200)
        self.btn_upload.setStyleSheet("""
            QPushButton {
                background-color: #198754;
                color: white;
                font-weight: bold;
                font-size: 16px;
                border-radius: 6px;
                padding: 5px 15px;
            }
            QPushButton:hover {
                background-color: #157347;
            }
            QPushButton:pressed {
                background-color: #146c43;
                padding-top: 7px;
                padding-left: 17px;
            }
            QPushButton:disabled {
                background-color: #6c757d;
            }
        """)
        self.btn_upload.clicked.connect(self.start_upload)
        
        right_panel_layout.addWidget(self.btn_upload)
        
        bottom_layout.addLayout(right_panel_layout)
        layout.addLayout(bottom_layout)

    def add_items(self, paths):
        for path in paths:
            if path not in self.pending_items:
                self.pending_items.append(path)
        
        # 拖拽完成后更新 UI 提示
        if self.pending_items:
            # 拼接显示所有路径 (如果是多个，只显示最后 3 个避免撑满界面)
            display_paths = self.pending_items[-3:]
            paths_str = "\n".join([f"📂 {os.path.basename(p)}" for p in display_paths])
            if len(self.pending_items) > 3:
                paths_str = f"...等 {len(self.pending_items)} 个文件夹\n" + paths_str
            
            self.drop_area.set_text(f"已就绪:\n{paths_str}\n\n请确认审核人和工时后点击“开始上传”")
            # 移除自动触发 start_upload，改为仅提示
            # self.start_upload()

    def start_upload(self):
        if not self.pending_items:
            return
        
        # 获取审核人和实际工时
        reviewer_name = self.reviewer_input.text().strip()
        actual_hours = self.hours_input.text().strip()

        if not reviewer_name:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "数据缺失", "“审核人”为必填项，请输入后再开始上传！")
            self.reviewer_input.setFocus()
            return
        
        # 必填校验：实际工时
        if not actual_hours:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "数据缺失", "“实际工时”为必填项，请输入后再开始上传！")
            self.hours_input.setFocus()
            return
        
        self.btn_upload.setEnabled(False)
        self.progress_bar.setValue(0)
        self._save_reviewer_name(reviewer_name)
        self.start_upload_signal.emit(list(self.pending_items), actual_hours, reviewer_name)

    def _save_reviewer_name(self, reviewer_name):
        """即时保存审核人，确保程序重新打开后仍能恢复。"""
        settings.set("upload.reviewer_name", str(reviewer_name).strip())

    def update_progress(self, current, total):
        if total > 0:
            val = int((current / total) * 100)
            self.progress_bar.setValue(val)

    def update_item_status(self, path, status, error_msg=""):
        # 简化版不再维护列表 UI，状态可直接反映在主窗口的运行日志中
        pass

    def upload_finished(self):
        self.btn_upload.setEnabled(True)
        self.pending_items.clear() # 清空缓存以便下次拖拽
        self.drop_area.set_text("将文件夹或文件拖拽至此\n或点击下方按钮选择")

    def sizeHint(self):
        return QSize(760, 250)

    def minimumSizeHint(self):
        return QSize(560, 230)
