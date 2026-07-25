import unittest
from unittest.mock import MagicMock

from pages.task_page import TaskPage


class TaskStatusStabilityTests(unittest.TestCase):
    def _make_page(self):
        page = MagicMock()
        status_button = MagicMock()
        dropdown_item = MagicMock()

        def locate(selector):
            if "next-menu-item" in selector:
                result = MagicMock()
                result.first = dropdown_item
                return result
            result = MagicMock()
            result.first = status_button
            return result

        page.locator.side_effect = locate
        return page, status_button, dropdown_item

    def test_retries_when_status_rolls_back_after_first_switch(self):
        page, status_button, dropdown_item = self._make_page()
        task_page = TaskPage(page)
        task_page._current_task_status_text = MagicMock(
            side_effect=["待启动", "待启动"]
        )
        task_page._wait_task_status_stable = MagicMock(side_effect=[False, True])

        self.assertTrue(task_page.check_and_switch_task_status(max_attempts=2))
        self.assertEqual(status_button.click.call_count, 2)
        self.assertEqual(dropdown_item.click.call_count, 2)

    def test_raises_when_status_never_stabilizes(self):
        page, _, _ = self._make_page()
        task_page = TaskPage(page)
        task_page._take_screenshot = MagicMock()
        task_page._current_task_status_text = MagicMock(return_value="待启动")
        task_page._wait_task_status_stable = MagicMock(return_value=False)

        with self.assertRaisesRegex(RuntimeError, "仍未稳定切换"):
            task_page.check_and_switch_task_status(max_attempts=2)

        task_page._take_screenshot.assert_called_once_with("error_switch_task_status")

    def test_workflow_locator_does_not_confuse_same_version_tasks(self):
        page = MagicMock()
        coding = MagicMock()
        coding.inner_text.return_value = "61413-1.0-A软件编码&调试\n进行中"
        design = MagicMock()
        design.inner_text.return_value = "61413-1.0-A软件需求分析（概要设计）\n待启动"
        items = MagicMock()
        items.count.return_value = 2
        items.nth.side_effect = [coding, design]
        page.locator.return_value = items

        task_page = TaskPage(page)
        item, text = task_page._find_project_workflow_item(
            "61413-1.0-A", ("概要设计", "软件需求分析")
        )

        self.assertIs(item, design)
        self.assertIn("待启动", text)


if __name__ == "__main__":
    unittest.main()
