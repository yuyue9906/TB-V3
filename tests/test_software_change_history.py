import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from gui.software_change_widget import SoftwareChangeWidget


class SoftwareChangeHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def _setting_value(key, default=None):
        values = {
            "software_change.project_history": [
                "61653-1.0",
                "51434-1.6",
                "61653-1.0",
                "",
            ],
            "software_change.title_content_history": [
                "换料问题",
                "低功耗问题",
            ],
            "software_change.project_engineer": "刘虹谊",
            "software_change.firmware_compiler": "何佳薇",
        }
        return values.get(key, default)

    def _make_widget(self):
        get_patcher = patch(
            "gui.software_change_widget.settings.get",
            side_effect=self._setting_value,
        )
        get_patcher.start()
        self.addCleanup(get_patcher.stop)
        widget = SoftwareChangeWidget()
        self.addCleanup(widget.deleteLater)
        return widget

    def test_histories_load_latest_value_and_remove_duplicates(self):
        widget = self._make_widget()

        self.assertEqual(widget.project_input.currentText(), "61653-1.0")
        self.assertEqual(
            [
                widget.project_input.itemText(index)
                for index in range(widget.project_input.count())
            ],
            ["61653-1.0", "51434-1.6"],
        )
        self.assertEqual(widget.title_input.currentText(), "换料问题")

        widget.project_input.setCurrentIndex(1)
        widget.title_input.setCurrentIndex(1)
        self.assertEqual(widget.project_input.currentText(), "51434-1.6")
        self.assertEqual(widget.title_input.currentText(), "低功耗问题")

    def test_valid_start_saves_both_histories_with_latest_first(self):
        widget = self._make_widget()
        widget.project_input.setEditText("72795-2.1")
        widget.title_input.setEditText("新增历史标题")
        widget.work_hours_input.setText("0.5")

        with patch("gui.software_change_widget.settings.set") as set_value:
            widget.start_automation()

        calls = {
            call.args[0]: call.args[1]
            for call in set_value.call_args_list
        }
        self.assertEqual(
            calls["software_change.project_history"],
            ["72795-2.1", "61653-1.0", "51434-1.6"],
        )
        self.assertEqual(
            calls["software_change.title_content_history"],
            ["新增历史标题", "换料问题", "低功耗问题"],
        )
        self.assertEqual(widget.project_input.currentText(), "72795-2.1")
        self.assertEqual(widget.title_input.currentText(), "新增历史标题")


if __name__ == "__main__":
    unittest.main()
