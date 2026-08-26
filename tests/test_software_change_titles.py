import unittest
from unittest.mock import ANY, Mock

from gui.software_change_worker import SoftwareChangeWorker


class SoftwareChangeTitleTests(unittest.TestCase):
    def make_worker(self, **overrides):
        values = {
            "task_title": "编码变更任务",
            "assignee_name": "current-user",
            "project_number": "61673",
            "iteration_text": "61673-1.2",
            "project_engineer_name": "engineer",
            "firmware_compiler_name": "compiler",
            "work_hours": "1.25",
        }
        values.update(overrides)
        worker = SoftwareChangeWorker(**values)
        worker._log = Mock()
        return worker

    def test_software_task_uses_software_development_suffix(self):
        worker = self.make_worker()
        worker._fill_first_visible = Mock(return_value=True)
        page = Mock()

        worker._fill_task_title(page)

        self.assertEqual(worker.software_task_title, "编码变更任务-软件开发")
        self.assertEqual(
            worker._fill_first_visible.call_args.args[2],
            "编码变更任务-软件开发",
        )

    def test_firmware_task_uses_compilation_release_suffix(self):
        worker = self.make_worker()
        title_input = Mock()
        title_input.input_value.return_value = ""
        worker._first_visible_locator = Mock(return_value=title_input)

        worker._fill_compilation_task_title(Mock())

        self.assertEqual(
            worker.firmware_task_title,
            "编码变更任务-固件编译发行",
        )
        title_input.fill.assert_called_once_with(
            "编码变更任务-固件编译发行",
            timeout=worker.ELEMENT_TIMEOUT_MS,
        )

    def test_change_reason_removes_prefix_and_generated_suffix(self):
        worker = self.make_worker()
        worker.task_title = "变更1-STOP2模式横展问题-软件开发"
        self.assertEqual(worker.change_reason, "STOP2模式横展问题")

        worker.task_title = "变更27-实际客户问题-固件编译发行"
        self.assertEqual(worker.change_reason, "实际客户问题")

    def test_software_hours_come_from_user_parameters(self):
        worker = self.make_worker()
        self.assertEqual(worker.work_hours, "1.25")

    def test_composed_title_reason_keeps_only_title_content(self):
        worker = self.make_worker()
        worker.task_title = "变更1-51434-1.6 STOP2模式横展问题"
        self.assertEqual(worker.change_reason, "STOP2模式横展问题")

    def test_explicit_ui_title_content_is_used_as_change_reason(self):
        worker = self.make_worker(
            task_title="变更1-51080-1.3 STOP2功耗问题纠正",
            change_reason_text="STOP2功耗问题纠正",
        )
        self.assertEqual(worker.change_reason, "STOP2功耗问题纠正")

    def test_task_type_field_accepts_renamed_change_type_label(self):
        worker = self.make_worker()
        sentinel = object()
        worker._first_visible_locator = Mock(return_value=sentinel)

        result = worker._custom_field_locator(
            Mock(), ("拓展任务种类", "变更类型")
        )

        self.assertIs(result, sentinel)
        selectors = worker._first_visible_locator.call_args.args[1]
        self.assertTrue(any("变更类型" in item for item in selectors))
        self.assertTrue(
            any("creator-micro-app-container" in item for item in selectors)
        )

    def test_software_task_type_prefers_new_change_name_with_legacy_fallback(self):
        self.assertEqual(
            SoftwareChangeWorker._extended_task_type_candidates("软件编码&调试"),
            ("软件任务变更", "软件编码&调试"),
        )

    def test_firmware_task_type_prefers_new_change_name_with_legacy_fallback(self):
        self.assertEqual(
            SoftwareChangeWorker._extended_task_type_candidates("固件编译发行"),
            ("固件编译任务变更", "固件编译发行"),
        )

    def test_location_type_reads_only_value_and_verifies_change(self):
        worker = self.make_worker()
        type_row = Mock()
        type_row.inner_text.return_value = "类型\n变更"
        worker._location_type_row = Mock(return_value=type_row)
        worker._verify_location_task_type = Mock(return_value=True)

        self.assertEqual(
            worker._location_item_value("类型\n变更", "类型"),
            "变更",
        )
        self.assertEqual(
            worker._location_item_value("类型\n| 变更", "类型"),
            "变更",
        )
        self.assertTrue(worker._ensure_change_task_type(Mock()))
        worker._verify_location_task_type.assert_called_once_with(
            ANY, expected="变更"
        )

        type_row.inner_text.return_value = "类型\n| TZ变更"
        worker._verify_location_task_type.reset_mock()
        self.assertTrue(worker._ensure_change_task_type(Mock()))
        worker._verify_location_task_type.assert_called_once_with(
            ANY, expected="TZ变更"
        )

    def test_project_result_matching_accepts_number_at_start_or_end(self):
        rank = SoftwareChangeWorker._project_item_match_rank

        self.assertEqual(rank("41945-P16S200A-低压户储", "41945"), 0)
        self.assertEqual(rank("低压户储-P16S200A-41945", "41945"), 1)
        self.assertIsNone(rank("低压户储-P16S200A-141945", "41945"))
        self.assertIsNone(rank("低压户储-P16S200A-419456", "41945"))

    def test_project_result_matching_skips_disabled_or_hidden_items(self):
        candidate = Mock()
        candidate.is_enabled.return_value = True
        candidate.get_attribute.side_effect = lambda name: {
            "aria-disabled": "true",
            "aria-hidden": "true",
            "class": "next-menu-item next-disabled",
        }.get(name)

        self.assertTrue(
            SoftwareChangeWorker._project_candidate_is_disabled(candidate)
        )

        candidate.get_attribute.side_effect = lambda name: {
            "aria-disabled": None,
            "aria-hidden": None,
            "class": "next-menu-item",
        }.get(name)
        self.assertFalse(
            SoftwareChangeWorker._project_candidate_is_disabled(candidate)
        )


if __name__ == "__main__":
    unittest.main()
