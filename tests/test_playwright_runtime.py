import unittest
from unittest.mock import Mock, call

from utils.playwright_runtime import launch_visible_login_browser


class PlaywrightRuntimeTests(unittest.TestCase):
    def test_prefers_bundled_chromium(self):
        playwright = Mock()
        browser = object()
        playwright.chromium.launch.return_value = browser
        logger = Mock()

        result = launch_visible_login_browser(playwright, logger)

        self.assertIs(result, browser)
        playwright.chromium.launch.assert_called_once_with(headless=False)

    def test_falls_back_to_system_chrome_when_bundled_browser_fails(self):
        playwright = Mock()
        browser = object()
        playwright.chromium.launch.side_effect = [
            RuntimeError("BrowserType.launch: spawn UNKNOWN"),
            browser,
        ]
        logger = Mock()

        result = launch_visible_login_browser(playwright, logger)

        self.assertIs(result, browser)
        self.assertEqual(
            playwright.chromium.launch.call_args_list,
            [call(headless=False), call(headless=False, channel="chrome")],
        )


if __name__ == "__main__":
    unittest.main()
