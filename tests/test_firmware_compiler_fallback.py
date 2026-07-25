import unittest
from unittest.mock import Mock

from gui.software_change_worker import SoftwareChangeWorker


class FirmwareCompilerFallbackTests(unittest.TestCase):
    def make_worker(self, compiler):
        worker = SoftwareChangeWorker(
            task_title="test",
            assignee_name="current-user",
            project_number="001-test",
            iteration_text="iteration",
            project_engineer_name="engineer",
            firmware_compiler_name=compiler,
            work_hours="0.5",
        )
        worker._log = Mock()
        return worker

    def test_keeps_he_jiawei_when_primary_result_exists(self):
        worker = self.make_worker("何佳薇")
        worker._select_assignee = Mock()

        selected = worker._select_firmware_compiler_with_fallback(Mock())

        self.assertEqual(selected, "何佳薇")
        self.assertEqual(worker.firmware_compiler_name, "何佳薇")
        worker._select_assignee.assert_called_once_with(unittest.mock.ANY, "何佳薇")

    def test_falls_back_from_he_jiawei_to_qiu_xiaojuan(self):
        worker = self.make_worker("何佳薇")
        worker._select_assignee = Mock(side_effect=TimeoutError("not found"))
        worker._fill_open_assignee_search = Mock()
        worker._click_assignee_result = Mock()
        page = Mock()

        selected = worker._select_firmware_compiler_with_fallback(page)

        self.assertEqual(selected, "邱小娟")
        self.assertEqual(worker.firmware_compiler_name, "邱小娟")
        worker._fill_open_assignee_search.assert_called_once_with(page, "邱小娟")
        worker._click_assignee_result.assert_called_once_with(page, "邱小娟")

    def test_falls_back_from_qiu_xiaojuan_to_he_jiawei(self):
        worker = self.make_worker("邱小娟")
        worker._select_assignee = Mock(side_effect=TimeoutError("not found"))
        worker._fill_open_assignee_search = Mock()
        worker._click_assignee_result = Mock()

        selected = worker._select_firmware_compiler_with_fallback(Mock())

        self.assertEqual(selected, "何佳薇")
        self.assertEqual(worker.firmware_compiler_name, "何佳薇")

    def test_reports_both_names_when_neither_result_exists(self):
        worker = self.make_worker("何佳薇")
        worker._select_assignee = Mock(side_effect=TimeoutError("primary missing"))
        worker._fill_open_assignee_search = Mock()
        worker._click_assignee_result = Mock(side_effect=TimeoutError("alternate missing"))

        with self.assertRaisesRegex(Exception, "何佳薇.*邱小娟"):
            worker._select_firmware_compiler_with_fallback(Mock())


if __name__ == "__main__":
    unittest.main()
