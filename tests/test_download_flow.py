import unittest
from unittest.mock import MagicMock

from gui.worker import AutoWorker
from pages.task_page import TaskPage


class _DownloadEvent:
    def __init__(self, filename):
        self.value = MagicMock(suggested_filename=filename)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class DownloadFlowTests(unittest.TestCase):
    def test_version_folder_accepts_ascii_pcb_parentheses_from_data_title(self):
        page = MagicMock()
        titles = MagicMock()
        titles.count.return_value = 1
        title = MagicMock()
        titles.nth.return_value = title
        page.locator.return_value = titles

        title.get_attribute.return_value = None
        container = MagicMock()
        container.count.return_value = 1
        container.first.get_attribute.side_effect = lambda name: (
            "31765-1.7-C (PCB=21887-1.3)" if name == "data-title" else None
        )
        title.locator.return_value = container

        task_page = TaskPage(page)
        task_page.current_project_version = "31765-1.7-C"
        task_page.find_and_click_version_folder()

        title.click.assert_called_once_with()
        self.assertEqual(
            task_page.current_folder_full_text,
            "31765-1.7-C (PCB=21887-1.3)",
        )

    def test_version_folder_still_accepts_fullwidth_parentheses(self):
        page = MagicMock()
        titles = MagicMock()
        titles.count.return_value = 1
        title = MagicMock()
        titles.nth.return_value = title
        page.locator.return_value = titles
        title.get_attribute.return_value = None
        title.locator.return_value.count.return_value = 0
        title.inner_text.return_value = "（PLM）31765-1.7-C（PCB=21887-1.3）"

        task_page = TaskPage(page)
        task_page.current_project_version = "31765-1.7-C"
        task_page.find_and_click_version_folder()

        title.click.assert_called_once_with()

    def test_missing_customer_name_does_not_block_download_with_save_path(self):
        self.assertTrue(AutoWorker._can_prepare_download(None, r"D:\project\today"))
        self.assertFalse(AutoWorker._can_prepare_download(None, ""))

    def test_customer_extraction_continues_after_first_incompatible_spec(self):
        page = MagicMock()
        elements = MagicMock()
        elements.count.return_value = 2

        incompatible = MagicMock()
        incompatible.get_attribute.return_value = None
        incompatible.inner_text.return_value = (
            "P16S200A-JH61707L20BW-IOB-1.0-规格书.pdf"
        )

        compatible = MagicMock()
        compatible.get_attribute.return_value = None
        compatible.inner_text.return_value = "P16S200A-ABC31734-规格确认书.pdf"
        elements.nth.side_effect = [incompatible, compatible]
        page.locator.return_value = elements

        task_page = TaskPage(page)
        task_page.current_project_version = "31734-1.8-G"

        self.assertEqual(task_page.extract_customer_name(), "ABC")

    def test_downloads_hover_revealed_buttons_and_require_download_events(self):
        page = MagicMock()
        rows = MagicMock()
        rows.count.return_value = 2

        first_row = MagicMock()
        second_row = MagicMock()
        rows.nth.side_effect = lambda index: (first_row, second_row)[index]

        first_buttons = MagicMock()
        second_buttons = MagicMock()
        first_buttons.count.return_value = 1
        second_buttons.count.return_value = 1
        first_button = MagicMock()
        second_button = MagicMock()
        first_buttons.first = first_button
        second_buttons.first = second_button
        first_row.locator.return_value = first_buttons
        second_row.locator.return_value = second_buttons

        page.locator.return_value = rows
        page.expect_download.side_effect = [
            _DownloadEvent("first.pdf"),
            _DownloadEvent("second.xls"),
        ]

        task_page = TaskPage(page)
        task_page._take_screenshot = MagicMock()

        self.assertEqual(task_page.download_all_files(), 2)
        first_row.hover.assert_called_once_with(timeout=5000)
        second_row.hover.assert_called_once_with(timeout=5000)
        first_button.wait_for.assert_called_once_with(state="visible", timeout=5000)
        second_button.wait_for.assert_called_once_with(state="visible", timeout=5000)
        first_button.click.assert_called_once_with(timeout=5000)
        second_button.click.assert_called_once_with(timeout=5000)
        task_page._take_screenshot.assert_not_called()


if __name__ == "__main__":
    unittest.main()
