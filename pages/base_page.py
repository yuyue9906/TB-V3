

"""
文件功能概述：封装 Playwright 页面操作的基类
详细简介：
提供了页面导航、元素点击、文本获取和异常截图等通用的智能等待操作，
作为所有具体业务页面对象 (POM) 的底层支撑。
作者：余越
开发日期：2026-03-18
"""


from playwright.sync_api import Page, Locator, expect
import logging
import os
import time

class BasePage:
    def __init__(self, page: Page):
        self.page = page
        self.logger = logging.getLogger("TB_Auto")

    def _dismiss_notification_modal(self, timeout: int = 2000):
        """检测并关闭 TB 系统弹出的「桌面通知」弹窗，防止遮挡后续操作。"""
        try:
            modal = self.page.locator('.notification-modal')
            if modal.count() > 0:
                modal.wait_for(state='visible', timeout=timeout)
                close_btn = modal.locator('button.cancel-setup-btn')
                if close_btn.count() > 0:
                    close_btn.first.click()
                    self.logger.info("已关闭「桌面通知」弹窗")
                    self.page.wait_for_timeout(500)
        except Exception:
            pass  # 弹窗不存在或已关闭，静默忽略

    def install_notification_modal_blocker(self):
        """
        注入 JS 脚本，通过 MutationObserver 自动拦截并关闭「桌面通知」弹窗。
        无论弹窗何时出现，都会被立即关闭，不会阻塞自动化流程。
        应在页面首次加载后调用一次即可。
        """
        js_code = """
        (() => {
            if (window.__notifBlockerInstalled) return;
            window.__notifBlockerInstalled = true;

            function dismissModal() {
                const modal = document.querySelector('.notification-modal');
                if (!modal) return false;
                const style = window.getComputedStyle(modal);
                if (style.display === 'none' || style.visibility === 'hidden') return false;

                // 优先点击"关闭桌面通知"按钮
                const cancelBtn = modal.querySelector('button.cancel-setup-btn');
                if (cancelBtn) {
                    cancelBtn.click();
                    console.log('[NotifBlocker] 已自动关闭桌面通知弹窗');
                    return true;
                }
                // 备选：点击关闭(X)按钮
                const closeBtn = modal.querySelector('.close, [aria-label="Close"]');
                if (closeBtn) {
                    closeBtn.click();
                    console.log('[NotifBlocker] 已通过X按钮关闭桌面通知弹窗');
                    return true;
                }
                // 最后手段：直接隐藏弹窗和遮罩
                modal.style.display = 'none';
                const backdrop = document.querySelector('.notification-modal-backdrop');
                if (backdrop) backdrop.style.display = 'none';
                console.log('[NotifBlocker] 已强制隐藏桌面通知弹窗');
                return true;
            }

            // 立即尝试一次
            dismissModal();

            // 监听 DOM 变化，自动关闭后续弹出的弹窗
            const observer = new MutationObserver(() => { dismissModal(); });
            observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['style', 'class'] });
        })();
        """
        try:
            self.page.evaluate(js_code)
            self.logger.info("已注入桌面通知弹窗自动拦截脚本")
        except Exception as e:
            self.logger.warning(f"注入通知拦截脚本失败: {e}")

    def navigate(self, url: str):
        """智能导航，等待网络空闲"""
        self.logger.info(f"Navigating to {url}")
        self.page.goto(url, wait_until="domcontentloaded")
        # 关键：SPA 应用等待网络请求基本结束，确保页面渲染完成
        try:
            self.page.wait_for_load_state("networkidle", timeout=30000)
        except Exception:
            self.logger.warning("Network idle timeout, but continuing...")
            self._take_screenshot("navigate_networkidle_timeout")
        # 每次导航后注入自动拦截脚本（幂等，重复调用无害）
        self.install_notification_modal_blocker()
        # 再主动关闭一次当前可能已经弹出的弹窗
        self._dismiss_notification_modal()

    def click_element(self, selector: str, description: str):
        """封装点击操作，包含显式等待"""
        self.logger.info(f"Clicking: {description}")
        try:
            # 点击前先关闭可能存在的系统通知弹窗
            self._dismiss_notification_modal()
            # 自动等待元素出现在 DOM 中且可见、可点击
            self.page.wait_for_selector(selector, state="visible", timeout=10000)
            self.page.click(selector)
        except Exception as e:
            self.logger.error(f"Failed to click {description}: {str(e)}")
            # 截图留证
            self._take_screenshot(f"error_click_{description}")
            raise

    def get_text(self, selector: str) -> str:
        try:
            self.page.wait_for_selector(selector, state="visible")
            return self.page.inner_text(selector)
        except Exception as e:
            self.logger.error(f"Failed to get text from {selector}: {str(e)}")
            self._take_screenshot("error_get_text")
            raise

    def _take_screenshot(self, name: str):
        """截取当前网页状态，文件名带时间戳防重名"""
        try:
            screenshot_dir = os.path.join("data", "logs", "error_screenshots")
            os.makedirs(screenshot_dir, exist_ok=True)
            # 用时间戳保证文件名唯一
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            # 清理文件名中的非法字符
            safe_name = "".join(c if c.isalnum() or c in ('_', '-') else '_' for c in name)
            path = os.path.join(screenshot_dir, f"{safe_name}_{timestamp}.png")
            self.page.screenshot(path=path, full_page=True)
            self.logger.info(f"📸 错误截图已保存: {path}")
        except Exception as e:
            self.logger.error(f"截图失败: {e}")
