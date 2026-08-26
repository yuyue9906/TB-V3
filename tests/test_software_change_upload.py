import os
import tempfile
import unittest
from datetime import datetime, timedelta

from gui.software_change_upload_worker import SoftwareChangeUploadWorker


class SoftwareChangeUploadMatchingTests(unittest.TestCase):
    def test_formal_version_does_not_match_temporary_package(self):
        match = SoftwareChangeUploadWorker.task_title_matches
        self.assertTrue(
            match(
                "变更1-51080-1.3 STOP2功耗问题纠正-软件开发",
                "51080",
                "51080-1.3",
            )
        )
        self.assertFalse(
            match(
                "变更1-51080-1.3-A STOP2功耗问题纠正-软件开发",
                "51080",
                "51080-1.3",
            )
        )

    def test_temporary_version_requires_exact_single_uppercase_suffix(self):
        match = SoftwareChangeUploadWorker.task_title_matches
        self.assertTrue(
            match(
                "变更1-51080-1.1-A STOP2功耗问题纠正-软件开发",
                "51080",
                "51080-1.1-A",
            )
        )
        self.assertFalse(
            match(
                "变更1-51080-1.1-B STOP2功耗问题纠正-软件开发",
                "51080",
                "51080-1.1-A",
            )
        )
        self.assertIsNone(
            SoftwareChangeUploadWorker.VERSION_PATTERN.search("51080-1.1-AB")
        )

    def test_project_folder_match_uses_exact_version_token(self):
        match = SoftwareChangeUploadWorker.project_folder_matches
        self.assertTrue(match("51080-1.3 (PCB=SST22-1887-1.3)", "51080-1.3"))
        self.assertFalse(match("51080-1.3-A (PCB=21887-1.3)", "51080-1.3"))
        self.assertTrue(match("51080-1.1-A (PCB=21887-1.3)", "51080-1.1-A"))

    def test_extracts_version_from_output_folder_parent(self):
        with tempfile.TemporaryDirectory() as root:
            version_dir = os.path.join(root, "项目2-锂户LH42018-1.3-B")
            output_dir = os.path.join(version_dir, "输出文件")
            os.makedirs(output_dir)
            file_path = os.path.join(
                output_dir, "42018-1.3-B-SVN路径&软件变更说明.xlsx"
            )
            with open(file_path, "wb"):
                pass
            self.assertEqual(
                SoftwareChangeUploadWorker.extract_project_info(file_path),
                ("42018", "42018-1.3-B"),
            )

    def test_extracts_temporary_version_before_debug_report_revision(self):
        file_path = os.path.join(
            "输出文件",
            "42018-1.3-D-000-软件调试报告.docx",
        )
        self.assertEqual(
            SoftwareChangeUploadWorker._extract_project_info_from_file_name(
                file_path
            ),
            ("42018", "42018-1.3-D"),
        )

    def test_selected_file_version_overrides_different_parent_version(self):
        with tempfile.TemporaryDirectory() as root:
            version_dir = os.path.join(root, "项目31-52425-1.10")
            output_dir = os.path.join(version_dir, "输出文件")
            os.makedirs(output_dir)
            file_path = os.path.join(
                output_dir, "52425-1.1-SVN路径&软件变更说明.xlsx"
            )
            with open(file_path, "wb"):
                pass
            self.assertEqual(
                SoftwareChangeUploadWorker.resolve_project_info([file_path]),
                ("52425", "52425-1.1"),
            )

    def test_filename_version_wins_over_optional_file_parent_fallback(self):
        with tempfile.TemporaryDirectory() as root:
            version_dir = os.path.join(root, "项目31-52425-1.10")
            output_dir = os.path.join(version_dir, "输出文件")
            os.makedirs(output_dir)
            svn_path = os.path.join(
                output_dir, "52425-1.1-SVN路径&软件变更说明.xlsx"
            )
            review_path = os.path.join(
                output_dir, "P16S300A-52425-1.10-000_审查报告.pdf"
            )
            for path in (svn_path, review_path):
                with open(path, "wb"):
                    pass
            self.assertEqual(
                SoftwareChangeUploadWorker.resolve_project_info(
                    [svn_path, review_path]
                ),
                ("52425", "52425-1.1"),
            )

    def test_formal_version_candidates_append_and_remove_one_zero(self):
        candidates = SoftwareChangeUploadWorker.version_candidates
        self.assertEqual(
            candidates("52425-1.1"),
            ("52425-1.1", "52425-1.10"),
        )
        self.assertEqual(
            candidates("52425-1.10"),
            ("52425-1.10", "52425-1.1"),
        )
        self.assertEqual(
            candidates("52425-1.1-A"),
            ("52425-1.1-A",),
        )

    def test_collects_only_the_documents_explicitly_selected_by_user(self):
        with tempfile.TemporaryDirectory() as root:
            output_dir = os.path.join(root, "输出文件")
            os.makedirs(output_dir)
            expected = (
                "51080-1.3-SVN路径&软件变更说明.xlsx",
                "51080-1.3-软件调试报告.docx",
                "51080-1.3-审查报告.pdf",
            )
            paths = []
            for file_name in expected:
                path = os.path.join(output_dir, file_name)
                with open(path, "wb"):
                    pass
                paths.append(path)
            found = SoftwareChangeUploadWorker.collect_change_files(paths[:2])
            self.assertEqual(
                {os.path.basename(path) for path in found},
                set(expected[:2]),
            )

    def test_only_svn_document_is_enough(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(
                root, "51080-1.3-SVN路径&软件变更说明.xlsx"
            )
            with open(path, "wb"):
                pass
            self.assertEqual(
                SoftwareChangeUploadWorker.collect_change_files([path]),
                [path],
            )

    def test_svn_document_is_required(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "51080-1.3-软件调试报告.docx")
            with open(path, "wb"):
                pass
            with self.assertRaisesRegex(ValueError, "缺少必需文档"):
                SoftwareChangeUploadWorker.collect_change_files([path])

    def test_document_type_and_project_version_drive_matching(self):
        local_path = os.path.join(
            "输出文件", "51080-1.3-SVN路径&软件变更说明.xlsx"
        )
        rank = SoftwareChangeUploadWorker._candidate_matches_local_file
        self.assertEqual(
            rank(
                "51080-1.3-SVN路径&软件变更说明.xlsx",
                local_path,
                "51080-1.3",
            ),
            2,
        )
        self.assertEqual(
            rank(
                "51080-1.3-A-SVN路径&软件变更说明.xlsx",
                local_path,
                "51080-1.3",
            ),
            0,
        )
        self.assertEqual(
            rank(
                "42018-1.3-D-000-软件调试报告.docx",
                os.path.join(
                    "输出文件",
                    "42018-1.3-D-000-软件调试报告.docx",
                ),
                "42018-1.3-D",
            ),
            2,
        )

    def test_picker_uses_full_title_when_visible_pdf_name_is_truncated(self):
        full_name = "SST25-1080-1.30-001_审查报告.pdf"

        class FakeNode:
            def __init__(self, attributes=None, text=""):
                self.attributes = attributes or {}
                self.text = text
                self.first = self

            def count(self):
                return 1

            def get_attribute(self, name):
                return self.attributes.get(name)

            def inner_text(self):
                return self.text

            def text_content(self):
                return self.text

        class FakeItem(FakeNode):
            def __init__(self):
                super().__init__(text="SST25-1080-1.30-001...")
                self.name_node = FakeNode(
                    attributes={"title": full_name},
                    text="SST25-1080-1.30-001...",
                )

            def locator(self, _selector):
                return self.name_node

        self.assertEqual(
            SoftwareChangeUploadWorker._picker_item_display_name(
                FakeItem()
            ),
            full_name,
        )

    def test_review_report_accepts_document_style_trailing_zero_version(self):
        self.assertTrue(
            SoftwareChangeUploadWorker.document_version_matches(
                "P16S200A-51080-1.30-000_审查报告.pdf",
                "51080-1.3",
            )
        )
        self.assertFalse(
            SoftwareChangeUploadWorker.document_version_matches(
                "P16S200A-51080-1.40-000_审查报告.pdf",
                "51080-1.3",
            )
        )

    def test_review_report_accepts_alternate_product_number(self):
        self.assertTrue(
            SoftwareChangeUploadWorker.document_version_matches(
                "SST25-1080-1.30-001_审查报告.pdf",
                "51080-1.3",
            )
        )
        self.assertFalse(
            SoftwareChangeUploadWorker.document_version_matches(
                "SST25-1081-1.30-001_审查报告.pdf",
                "51080-1.3",
            )
        )
        self.assertFalse(
            SoftwareChangeUploadWorker.document_version_matches(
                "SST25-1080-1.40-001_审查报告.pdf",
                "51080-1.3",
            )
        )

    def test_review_report_falls_back_to_unique_document_type(self):
        local_path = os.path.join(
            "输出文件",
            "SST25-1080-1.30-002_审查报告.pdf",
        )
        rank = SoftwareChangeUploadWorker._candidate_matches_local_file
        self.assertEqual(
            rank(
                "历史编号无法推导_审查报告.pdf",
                local_path,
                "51080-1.3",
            ),
            1,
        )

    def test_review_report_type_fallback_rejects_multiple_candidates(self):
        worker = SoftwareChangeUploadWorker([], "余越")
        local_path = os.path.join(
            "输出文件",
            "SST25-1080-1.30-002_审查报告.pdf",
        )
        visible_items = [
            (0, object(), "旧编号A_审查报告.pdf"),
            (1, object(), "旧编号B_审查报告.pdf"),
        ]

        with self.assertRaisesRegex(LookupError, "多个同等匹配候选"):
            worker._match_picker_item(
                visible_items,
                local_path,
                "51080-1.3",
                set(),
            )

    def test_update_event_time_must_belong_to_current_operation(self):
        started = datetime(2026, 7, 23, 14, 39, 20)
        now = datetime(2026, 7, 23, 14, 39, 50)
        check = SoftwareChangeUploadWorker._event_time_is_current
        self.assertTrue(check("余越 更新了文件版本 今天 14:39", started, now))
        self.assertFalse(check("余越 更新了文件版本 今天 14:06", started, now))
        self.assertFalse(
            check(
                "余越 更新了文件版本 昨天 14:39",
                started,
                now + timedelta(seconds=10),
            )
        )

    def test_file_viewer_close_uses_next_icon_remove_outer_action_button(self):
        class FakeElement:
            def __init__(self, on_click=None):
                self.on_click = on_click
                self.clicked = False

            def is_visible(self):
                return True

            def scroll_into_view_if_needed(self):
                pass

            def click(self, **_kwargs):
                self.clicked = True
                if self.on_click:
                    self.on_click()

        class FakeCollection:
            def __init__(self, elements):
                self.elements = elements

            def count(self):
                return len(self.elements)

            def nth(self, index):
                return self.elements[index]

        class FakeViewer:
            def __init__(self):
                self.hidden = False
                self.close_button = FakeElement(
                    on_click=lambda: setattr(self, "hidden", True)
                )
                self.seen_selector = ""

            def locator(self, selector):
                self.seen_selector = selector
                if "next-icon-remove" in selector:
                    return FakeCollection([self.close_button])
                return FakeCollection([])

            def wait_for(self, state, timeout):
                self.assert_timeout = timeout
                if state != "hidden" or not self.hidden:
                    raise RuntimeError("viewer is still open")

        class FakeTaskModal:
            @property
            def last(self):
                return self

            def wait_for(self, state, timeout):
                if state != "visible":
                    raise RuntimeError("task modal is not visible")

        class FakeKeyboard:
            def __init__(self):
                self.pressed = []

            def press(self, key):
                self.pressed.append(key)

        class FakePage:
            def __init__(self):
                self.keyboard = FakeKeyboard()

            def locator(self, _selector):
                return FakeTaskModal()

        viewer = FakeViewer()
        page = FakePage()
        worker = SoftwareChangeUploadWorker.__new__(SoftwareChangeUploadWorker)
        worker._log = lambda _message: None

        worker._close_file_viewer(page, viewer)

        self.assertTrue(viewer.close_button.clicked)
        self.assertIn("next-icon-remove", viewer.seen_selector)
        self.assertEqual(page.keyboard.pressed, [])

    def test_rich_text_replacement_uses_cangjie_editor_keyboard_input(self):
        class FakeEditable:
            def __init__(self):
                self.clicked = False

            def count(self):
                return 1

            def is_visible(self):
                return True

            def click(self, **_kwargs):
                self.clicked = True

        class FakeLocated:
            def __init__(self, editable):
                self.first = editable

        class FakeEditor:
            def __init__(self, editable):
                self.editable = editable
                self.selector = ""

            def locator(self, selector):
                self.selector = selector
                return FakeLocated(self.editable)

        class FakeKeyboard:
            def __init__(self):
                self.actions = []

            def press(self, key):
                self.actions.append(("press", key))

            def insert_text(self, text):
                self.actions.append(("insert_text", text))

        class FakePage:
            def __init__(self):
                self.keyboard = FakeKeyboard()

        editable = FakeEditable()
        editor = FakeEditor(editable)
        page = FakePage()
        hash_text = "文档.xlsx\n哈希值(MD5)： ABC"

        SoftwareChangeUploadWorker._replace_rich_text(
            page, editor, hash_text
        )

        self.assertTrue(editable.clicked)
        self.assertIn("data-cangjie-editable", editor.selector)
        self.assertEqual(
            page.keyboard.actions,
            [
                ("press", "Control+A"),
                ("press", "Backspace"),
                ("insert_text", hash_text),
            ],
        )


if __name__ == "__main__":
    unittest.main()
