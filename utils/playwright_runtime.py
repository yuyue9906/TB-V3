"""Playwright browser selection and packaged-runtime helpers."""

import os
import sys


def configure_packaged_browsers() -> None:
    """Make a PyInstaller build use the Chromium shipped inside the package."""
    packaged_root = getattr(sys, "_MEIPASS", None)
    if not packaged_root:
        return

    packaged_browsers = os.path.join(
        packaged_root,
        "playwright",
        "driver",
        "package",
        ".local-browsers",
    )
    if os.path.isdir(packaged_browsers):
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = packaged_browsers


def launch_visible_login_browser(playwright, logger):
    """Prefer bundled Chromium, then fall back to Playwright-managed Chrome."""
    try:
        browser = playwright.chromium.launch(headless=False)
        logger.info("登录浏览器使用 Playwright 内置 Chromium")
        return browser
    except Exception as bundled_error:
        original_error = bundled_error
        logger.warning(
            "Playwright 内置 Chromium 启动失败，将尝试使用系统 Chrome；"
            f"原始错误: {bundled_error}"
        )

    try:
        browser = playwright.chromium.launch(
            headless=False,
            channel="chrome",
        )
        logger.warning("登录浏览器已降级为系统 Chrome（仍由 Playwright 控制）")
        return browser
    except Exception:
        logger.error("内置 Chromium 和系统 Chrome 均无法启动", exc_info=True)
        raise original_error
