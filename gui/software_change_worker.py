import logging
import os
import re
import time
import yaml
from datetime import datetime

from PySide6.QtCore import QThread, Signal
from playwright.sync_api import sync_playwright


class SoftwareChangeWorker(QThread):
    status_signal = Signal(str)
    finished_signal = Signal()
    error_signal = Signal(str)

    TARGET_URL = "https://www.teambition.com/organization/6332aedbf2f7a37b02722d7c/my"
    # 软件变更流程中所有元素加载和操作共用的等待上限。
    ELEMENT_TIMEOUT_MS = 7000
    # 项目位置弹层会异步请求项目数据，网络较慢时需要更长等待时间。
    PROJECT_PICKER_TIMEOUT_MS = 15000
    # 页面首次显示目标值后持续轮询的最终稳定窗口。期间只要值回退，
    # 计时就会清零；1.5 秒约可完成 15 次连续状态检查。
    FINAL_STABILITY_SECONDS = 1.5
    FIRMWARE_COMPILER_ALTERNATES = {
        "何佳薇": "邱小娟",
        "邱小娟": "何佳薇",
    }
    SOFTWARE_TITLE_SUFFIX = "-软件开发"
    FIRMWARE_TITLE_SUFFIX = "-固件编译发行"
    LOCATION_CHANGE_TYPES = ("变更", "TZ变更")

    def __init__(
        self,
        task_title,
        assignee_name,
        project_number,
        iteration_text,
        project_engineer_name,
        firmware_compiler_name,
        work_hours,
        change_reason_text=None,
    ):
        super().__init__()
        self.task_title = task_title
        self.assignee_name = assignee_name
        self.project_number = project_number
        self.iteration_text = iteration_text
        self.project_engineer_name = project_engineer_name
        self.firmware_compiler_name = firmware_compiler_name
        self.work_hours = work_hours
        self.change_reason_text = (change_reason_text or "").strip()
        self.logger = logging.getLogger("TB_Auto")
        self.config = self._load_config()

    @property
    def software_task_title(self):
        return f"{self.task_title}{self.SOFTWARE_TITLE_SUFFIX}"

    @property
    def firmware_task_title(self):
        return f"{self.task_title}{self.FIRMWARE_TITLE_SUFFIX}"

    @property
    def change_reason(self):
        """从基础标题提取两个流程共用的纯变更原因。"""
        if self.change_reason_text:
            return self.change_reason_text
        reason = self.task_title.strip()
        for suffix in (self.SOFTWARE_TITLE_SUFFIX, self.FIRMWARE_TITLE_SUFFIX):
            if reason.endswith(suffix):
                reason = reason[:-len(suffix)].rstrip()
                break
        composed_match = re.match(r"^变更[^-]*-\S+\s+(.+)$", reason)
        if composed_match:
            return composed_match.group(1).strip()
        if "-" in reason:
            prefix, remainder = reason.split("-", 1)
            if prefix.strip():
                reason = remainder.strip()
        return reason

    def _load_config(self):
        from config.settings import settings

        return settings.config or {}

    def _log(self, message):
        self.logger.info(message)
        self.status_signal.emit(message)

    def _first_visible_locator(self, page, selectors, timeout):
        """
        在一个共享的超时时间内轮询所有备用选择器。

        不能对每个选择器分别 wait_for(timeout)，否则前几个旧版 DOM
        选择器失效时，总耗时会变成“选择器数量 × 超时时间”。
        """
        deadline = time.monotonic() + timeout / 1000
        last_error = None

        while time.monotonic() < deadline:
            for selector in selectors:
                try:
                    candidates = page.locator(selector)
                    for index in range(candidates.count()):
                        locator = candidates.nth(index)
                        if locator.is_visible():
                            return locator
                except Exception as exc:
                    last_error = exc
            page.wait_for_timeout(50)

        selector_summary = " | ".join(selectors)
        detail = f"; 最后错误: {last_error}" if last_error else ""
        raise TimeoutError(f"超时未找到可见元素: {selector_summary}{detail}")

    def _click_first_visible(self, page, selectors, timeout=None):
        timeout = timeout or self.ELEMENT_TIMEOUT_MS
        locator = self._first_visible_locator(page, selectors, timeout)
        locator.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
        return True

    def _fill_first_visible(self, page, selectors, value, timeout=None):
        timeout = timeout or self.ELEMENT_TIMEOUT_MS
        locator = self._first_visible_locator(page, selectors, timeout)
        locator.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
        locator.fill(value, timeout=self.ELEMENT_TIMEOUT_MS)
        return True

    def _click_create_entry(self, page):
        # 顶部“新建项目”和左侧“创建”入口使用了相同的加号图标。
        # 顶部按钮通常先渲染，所以这里不能使用普通的 first，而应
        # 只接受位于左侧导航栏范围内的候选元素。
        selectors = [
            "li.nav_bar_detail-tool-create-entry",
            ".nav_bar_detail-tool-create-entry-wrapper",
            "svg:has(use[xlink\\:href='#at-plus-o-fill'])",
            "svg:has(use[href='#at-plus-o-fill'])",
            ".next-icon-plus-o-fill",
        ]
        deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        viewport_width = (page.viewport_size or {}).get("width", 1366)
        sidebar_right = min(120, viewport_width * 0.12)

        while time.monotonic() < deadline:
            for selector in selectors:
                try:
                    candidates = page.locator(selector)
                    for index in range(candidates.count()):
                        candidate = candidates.nth(index)
                        if not candidate.is_visible():
                            continue
                        box = candidate.bounding_box()
                        if not box:
                            continue
                        center_x = box["x"] + box["width"] / 2
                        if center_x >= sidebar_right:
                            continue
                        candidate.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
                        return True
                except Exception:
                    continue
            page.wait_for_timeout(50)

        raise Exception("超时未找到左侧导航栏内的蓝色加号")

    def _click_task_menu_item(self, page):
        selectors = [
            "i.next-icon-task-board",
            "li[role='menuitem']:has-text('任务')",
            ".menu-item:has-text('任务')",
            "span.menu-item-content__lJ93:has-text('任务')",
        ]
        try:
            return self._click_first_visible(page, selectors)
        except Exception as exc:
            raise Exception(f"未能定位或点击“任务”菜单: {exc}")

    def _fill_task_title(self, page):
        selectors = [
            "textarea[placeholder*='输入标题']",
            "textarea.title-text-area__GR9m__detail",
            ".next-input textarea",
            "textarea",
        ]
        try:
            result = self._fill_first_visible(
                page, selectors, self.software_task_title
            )
            self._log(f"已填写软件开发任务标题: {self.software_task_title}")
            return result
        except Exception as exc:
            raise Exception(f"未能定位或填写任务标题输入框: {exc}")

    def _click_assignee_picker(self, page):
        unassigned_selectors = [
            "text=待认领",
            "button:has-text('待认领')",
            "[class*='executor']:has-text('待认领')",
            "[class*='assignee']:has-text('待认领')",
            "[class*='member']:has-text('待认领')",
        ]
        remove_selectors = [
            "[class*='executor-field'] button[name='remove-s']",
            "[class*='executor'] [class*='user-chip'] button[name='remove-s']",
            "[class*='executor'] button[class*='user-chip-close']",
            "[class*='executor'] button:has(use[href='#at-remove-s'])",
            "[class*='executor'] button:has(use[xlink\\:href='#at-remove-s'])",
        ]

        # 等待执行人字段进入两种可操作状态之一。每轮先检查移除
        # 按钮，保证已有默认执行人时不会跳过清理步骤。
        deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        while time.monotonic() < deadline:
            try:
                for selector in remove_selectors:
                    remove_button = page.locator(selector).first
                    if not remove_button.is_visible():
                        continue

                    self._log("检测到已选执行人，正在移除...")
                    remove_button.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)

                    # 移除后等待执行人字段回到“待认领”状态。
                    unassigned = self._first_visible_locator(
                        page, unassigned_selectors, self.ELEMENT_TIMEOUT_MS
                    )
                    unassigned.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
                    return True

                for selector in unassigned_selectors:
                    unassigned = page.locator(selector).first
                    if unassigned.is_visible():
                        unassigned.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
                        return True
            except Exception as exc:
                raise Exception(f"处理已选执行人时失败: {exc}")

            page.wait_for_timeout(50)

        raise Exception(
            "7秒内既未找到已选执行人的移除按钮，也未找到“待认领”入口"
        )

    def _fill_open_assignee_search(self, page, assignee_name):
        selectors = [
            ".next-overlay-wrapper.opened input[placeholder='搜索']",
            ".next-overlay-wrapper.opened input[placeholder*='搜索']",
            "input[placeholder='搜索']",
            "input[placeholder*='搜索']",
            ".next-overlay-wrapper.opened input",
        ]
        try:
            return self._fill_first_visible(page, selectors, assignee_name)
        except Exception as exc:
            raise Exception(f"未能定位或填写人员搜索框: {exc}")

    def _fill_assignee_search(self, page, assignee_name=None):
        assignee_name = assignee_name or self.assignee_name
        self._click_assignee_picker(page)
        return self._fill_open_assignee_search(page, assignee_name)

    def _click_assignee_result(self, page, assignee_name=None):
        assignee_name = assignee_name or self.assignee_name
        selectors = [
            f".next-overlay-wrapper.opened .content-title_nj28m_44:text-is('{assignee_name}')",
            f".next-overlay-wrapper.opened [class*='content-title']:text-is('{assignee_name}')",
            f".next-overlay-wrapper.opened .user-item_nj28m_1:has-text('{assignee_name}')",
            f".next-overlay-wrapper.opened [class*='user-item']:has-text('{assignee_name}')",
            f".next-overlay-wrapper.opened [role='option']:has-text('{assignee_name}')",
            f".next-overlay-wrapper.opened :text-is('{assignee_name}')",
        ]
        try:
            return self._click_first_visible(page, selectors)
        except Exception as exc:
            raise Exception(f"未能定位或点击人员搜索结果“{assignee_name}”: {exc}")

    def _select_assignee(self, page, assignee_name):
        self._fill_assignee_search(page, assignee_name)
        self._click_assignee_result(page, assignee_name)

    def _select_current_user_as_assignee(self, page):
        self._select_assignee(page, self.assignee_name)

    def _select_firmware_compiler_with_fallback(self, page):
        """Select the configured compiler, swapping the two known users on miss."""
        preferred = self.firmware_compiler_name
        alternate = self.FIRMWARE_COMPILER_ALTERNATES.get(preferred)
        try:
            self._select_assignee(page, preferred)
            return preferred
        except Exception as preferred_error:
            if not alternate:
                raise
            preferred_error_text = str(preferred_error)
            self._log(
                f"未找到固件编译人员“{preferred}”，正在改为尝试“{alternate}”..."
            )

        try:
            # The failed result lookup normally leaves the picker open, so
            # replace its search text directly. If the picker was closed by a
            # UI refresh, reopen it once and retry the alternate name.
            try:
                self._fill_open_assignee_search(page, alternate)
            except Exception:
                try:
                    page.keyboard.press("Escape")
                except Exception:
                    pass
                self._fill_assignee_search(page, alternate)
            self._click_assignee_result(page, alternate)
        except Exception as alternate_error:
            raise Exception(
                f"固件编译人员“{preferred}”和备用人员“{alternate}”均未找到: "
                f"首选错误={preferred_error_text}; 备用错误={alternate_error}"
            ) from alternate_error

        self.firmware_compiler_name = alternate
        self._log(f"已改用备用固件编译人员: {alternate}")
        return alternate

    def _click_due_date_picker(self, page):
        empty_date_selectors = [
            "text=设置截止时间",
            "button:has-text('设置截止时间')",
            "span.contchip__content__irje__detail:has-text('设置截止时间')",
            "[class*='contchip__content']:has-text('设置截止时间')",
            "[class*='due-date-wrap']:has-text('设置截止时间')",
            "[class*='task_time']:has-text('设置截止时间')",
            "i.next-icon-end-date",
        ]
        remove_date_selectors = [
            "[class*='task-time'] [class*='due-date-wrap'] button[name='remove-s']",
            "[class*='due-date-wrap'] button[name='remove-s']",
            "[class*='task-time'] button[class*='icon-chip-close']",
            "[class*='due-date-wrap'] button:has(use[href='#at-remove-s'])",
            "[class*='due-date-wrap'] button:has(use[xlink\\:href='#at-remove-s'])",
        ]

        # 截止时间可能由模板或上一次操作预先填入。与执行人字段
        # 一样，每轮先检查旧值的移除按钮，再检查空状态入口。
        deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        while time.monotonic() < deadline:
            try:
                for selector in remove_date_selectors:
                    remove_button = page.locator(selector).first
                    if not remove_button.is_visible():
                        continue

                    self._log("检测到已设置截止时间，正在清除...")
                    remove_button.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)

                    empty_date = self._first_visible_locator(
                        page, empty_date_selectors, self.ELEMENT_TIMEOUT_MS
                    )
                    empty_date.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
                    return True

                for selector in empty_date_selectors:
                    empty_date = page.locator(selector).first
                    if empty_date.is_visible():
                        empty_date.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
                        return True
            except Exception as exc:
                raise Exception(f"处理已设置截止时间时失败: {exc}")

            page.wait_for_timeout(50)

        raise Exception(
            "7秒内既未找到已设置截止时间的清除按钮，也未找到“设置截止时间”入口"
        )

    def _click_start_date_picker(self, page):
        """清除已有开始时间后打开设置弹层；空状态则直接打开。"""
        empty_date_selectors = [
            "button:has-text('设置开始时间')",
            "span[class*='icon-chip__content']:text-is('设置开始时间')",
            "[class*='start-date-wrap'] :text-is('设置开始时间')",
            "[class*='start-date-wrap']:has-text('设置开始时间')",
            "text=设置开始时间",
        ]
        remove_date_selectors = [
            "[class*='start-date-wrap'] button[name='remove-s']",
            "[class*='start-date-wrap'] button:has(use[href='#at-remove-s'])",
            "[class*='start-date-wrap'] button:has(use[xlink\\:href='#at-remove-s'])",
            "[class*='start-date-wrap'] button[class*='icon-chip-close']",
        ]

        deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        while time.monotonic() < deadline:
            try:
                for selector in remove_date_selectors:
                    remove_button = page.locator(selector).first
                    if not remove_button.is_visible():
                        continue
                    self._log("检测到已设置开始时间，正在清除...")
                    remove_button.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
                    empty_date = self._first_visible_locator(
                        page, empty_date_selectors, self.ELEMENT_TIMEOUT_MS
                    )
                    empty_date.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
                    return True

                for selector in empty_date_selectors:
                    empty_date = page.locator(selector).first
                    if empty_date.is_visible():
                        empty_date.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
                        return True
            except Exception as exc:
                raise Exception(f"处理开始时间时失败: {exc}")
            page.wait_for_timeout(50)

        raise Exception(
            "7秒内既未找到已设置开始时间的清除按钮，也未找到“设置开始时间”入口"
        )

    def _confirm_due_date_picker(self, page, field_name="截止时间"):
        popup_selectors = [
            "[data-role='popup']:has([class*='date-picker-footer'])",
            "[data-role='popup']:has([class*='date-picker-calendar'])",
            "[class*='dropdown-container']:has([class*='date-picker-footer'])",
        ]
        selectors = [
            "[data-role='popup'] [class*='date-picker-footer'] button[class*='btn-type-primary']:has-text('确定')",
            "[data-role='popup'] [class*='date-picker-footer'] button:has-text('确定')",
            "[data-role='popup'] button[class*='btn-type-primary']:has-text('确定')",
            ".date-picker-footer button.next-btn-primary:has-text('确定')",
            "[class*='date-picker-footer'] button:has-text('确定')",
        ]

        def is_popup_visible():
            for popup_selector in popup_selectors:
                try:
                    popup_candidates = page.locator(popup_selector)
                    for index in range(popup_candidates.count()):
                        if popup_candidates.nth(index).is_visible():
                            return True
                except Exception:
                    continue
            return False

        def wait_popup_closed(wait_ms):
            deadline = time.monotonic() + wait_ms / 1000
            while time.monotonic() < deadline:
                if not is_popup_visible():
                    return True
                page.wait_for_timeout(50)
            return not is_popup_visible()

        try:
            confirm_button = self._first_visible_locator(
                page, selectors, self.ELEMENT_TIMEOUT_MS
            )
            button_info = confirm_button.evaluate(
                """element => ({
                    disabled: !!element.disabled,
                    className: element.className,
                    text: element.innerText,
                    outerHTML: element.outerHTML.slice(0, 500)
                })"""
            )
            self._log(
                f"已定位日期确认按钮: text='{button_info.get('text', '').strip()}', "
                f"disabled={button_info.get('disabled')}, class='{button_info.get('className', '')}'"
            )
            if button_info.get("disabled"):
                # Teambition 在清除旧截止时间后，虽然弹层会显示默认
                # 日期和时间，但 React 表单尚未记录“值已变更”，因此确定
                # 按钮仍带 disabled 属性。点击当天日期一次可激活默认值。
                today_text = str(datetime.now().day)
                today_selectors = [
                    "[data-role='popup'] [class*='date-picker-calendar'] [aria-selected='true']",
                    "[data-role='popup'] [class*='date-picker-calendar'] [class*='selected']",
                    "[data-role='popup'] [class*='date-picker-calendar'] [class*='today']",
                    f"[data-role='popup'] [class*='date-picker-calendar'] :text-is('{today_text}')",
                    f"[data-role='popup'] [class*='react-datepicker'] :text-is('{today_text}')",
                ]
                self._log(f"日期确认按钮尚未启用，正在选择当天日期 {today_text} 以激活默认时间...")
                today_cell = self._first_visible_locator(
                    page, today_selectors, self.ELEMENT_TIMEOUT_MS
                )
                today_cell.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)

                enable_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
                while time.monotonic() < enable_deadline:
                    confirm_button = self._first_visible_locator(page, selectors, 500)
                    disabled = confirm_button.evaluate("element => !!element.disabled")
                    if not disabled:
                        self._log("已选择当天日期，日期“确定”按钮已启用")
                        break
                    page.wait_for_timeout(50)
                else:
                    raise Exception(
                        f"已点击当天日期 {today_text}，但“确定”按钮在 7 秒内仍处于禁用状态"
                    )

            # 策略1：使用正常 Playwright 鼠标点击，保留完整的指针事件链。
            try:
                confirm_button.click(timeout=self.ELEMENT_TIMEOUT_MS)
            except Exception as click_exc:
                self._log(f"普通点击日期“确定”未成功，将尝试其他方式: {click_exc}")
            if wait_popup_closed(600):
                self._log("已点击日期“确定”并关闭弹层")
                return True

            # 策略2：元素点击未生效时，使用真实页面坐标生成 mouse
            # move/down/up，这对依赖 pointerdown/mousedown 的 React 组件更稳定。
            confirm_button = self._first_visible_locator(
                page, selectors, self.ELEMENT_TIMEOUT_MS
            )
            box = confirm_button.bounding_box()
            if box:
                self._log("普通点击未关闭日期弹层，正在使用鼠标坐标重试...")
                center_x = box["x"] + box["width"] / 2
                center_y = box["y"] + box["height"] / 2
                page.mouse.move(center_x, center_y)
                page.mouse.down()
                page.mouse.up()
                if wait_popup_closed(600):
                    self._log("已通过鼠标坐标点击日期“确定”并关闭弹层")
                    return True

            # 策略3：聚焦主按钮后使用键盘 Enter 提交。
            confirm_button = self._first_visible_locator(
                page, selectors, self.ELEMENT_TIMEOUT_MS
            )
            self._log("鼠标坐标点击未关闭日期弹层，正在使用 Enter 确认...")
            confirm_button.focus()
            page.keyboard.press("Enter")
            if wait_popup_closed(600):
                self._log("已通过 Enter 确认日期并关闭弹层")
                return True

            # 策略4：最后兼容方案，完整派发指针、鼠标和 click 事件。
            confirm_button = self._first_visible_locator(
                page, selectors, self.ELEMENT_TIMEOUT_MS
            )
            self._log("正在使用完整指针事件再次确认日期...")
            confirm_button.evaluate(
                """element => {
                    const options = {bubbles: true, cancelable: true, view: window};
                    element.dispatchEvent(new PointerEvent('pointerdown', options));
                    element.dispatchEvent(new MouseEvent('mousedown', options));
                    element.dispatchEvent(new PointerEvent('pointerup', options));
                    element.dispatchEvent(new MouseEvent('mouseup', options));
                    element.dispatchEvent(new MouseEvent('click', options));
                }"""
            )
            if wait_popup_closed(self.ELEMENT_TIMEOUT_MS):
                self._log("已通过指针事件确认日期并关闭弹层")
                return True

            raise TimeoutError("已尝试鼠标点击、坐标点击、Enter 和指针事件，日期弹层仍未关闭")
        except Exception as exc:
            raise Exception(f"未能确认并关闭{field_name}弹层: {exc}")

    def _click_project_picker(self, page):
        popup_selectors = [
            "[role='dialog']:has-text('不放入项目')",
            "[role='dialog']:has-text('选择位置')",
            ".next-overlay-wrapper.opened:has-text('不放入项目')",
            ".next-overlay-wrapper.opened:has-text('选择位置')",
            "ul[aria-labelledby='locator-projects']",
            ":text-is('选择位置')",
        ]
        selectors = [
            # 空状态：界面直接显示“选择项目”。
            "div.object_R0wj__detail:has-text('选择项目')",
            "[class*='project-wrap'] div[class*='project_'][class*='portion_']:has-text('选择项目')",
            "[class*='project-wrap']:has-text('选择项目')",
            "[class*='object_']:has-text('选择项目')",
            "text=选择项目",
            # 历史项目被自动带入时，“选择项目”文字会消失，但截图中的
            # project/portion、task-path 和 chip 仍是同一个可点击入口。
            "[class*='project-wrap'] [class*='task-path'] div[class*='project_'][class*='portion_']",
            "[class*='project-wrap'] div[class*='project_'][class*='portion_']",
            "[class*='project-wrap'] [class*='task-path']",
            "[class*='project-wrap'] [class*='chip_']",
        ]
        deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        last_error = None

        def picker_is_open():
            for popup_selector in popup_selectors:
                try:
                    popups = page.locator(popup_selector)
                    for index in range(popups.count()):
                        if popups.nth(index).is_visible():
                            return True
                except Exception:
                    continue
            return False

        while time.monotonic() < deadline:
            # 弹层一旦出现便停止点击入口，避免同一触发器被再次点击后
            # 把仍在异步加载的弹层关闭。
            if picker_is_open():
                self._log("“选择位置”弹层已出现，正在等待“项目”栏稳定...")
                self._wait_location_picker_ready(page)
                return True

            for selector in selectors:
                try:
                    candidates = page.locator(selector)
                    for index in range(candidates.count()):
                        candidate = candidates.nth(index)
                        if not candidate.is_visible():
                            continue

                        current_text = (candidate.text_content(timeout=500) or "").strip()
                        if "选择项目" not in current_text:
                            self._log(
                                "未显示“选择项目”文字，正在点击已有项目记录区域..."
                            )
                        candidate.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)

                        # 触发器只点击一次后给前端足够时间挂载弹层；过早
                        # 点击下一个候选定位会再次触发同一区域并关闭弹层。
                        open_deadline = min(deadline, time.monotonic() + 2.0)
                        while time.monotonic() < open_deadline:
                            if picker_is_open():
                                self._log(
                                    "“选择位置”弹层已出现，正在等待“项目”栏稳定..."
                                )
                                self._wait_location_picker_ready(page)
                                self._log("“选择位置”弹层的“项目”栏已可操作")
                                return True
                            page.wait_for_timeout(50)
                except Exception as exc:
                    # 已打开弹层后若内部加载超时，直接报告加载问题，不能
                    # 回到入口重试，否则会再次点击并关闭弹层。
                    if picker_is_open():
                        raise Exception(f"项目选择弹层已打开，但异步内容未就绪: {exc}")
                    last_error = exc
            page.wait_for_timeout(50)

        detail = f"; 最后错误: {last_error}" if last_error else ""
        raise Exception(
            "未能通过“选择项目”文字或已有项目记录区域打开项目选择弹层"
            f"{detail}"
        )

    def _wait_location_picker_ready(self, page, stable_duration_seconds=0.5):
        """等待“选择位置”弹层中的“项目”栏持续稳定可操作。"""
        selectors = [
            "[data-role='popup'] div[data-role='item']:has([class*='title_']:text-is('项目'))",
            ".next-overlay-wrapper.opened div[data-role='item']:has([class*='title_']:text-is('项目'))",
            "div[data-role='item']:has([class*='title_']:text-is('项目'))",
        ]
        deadline = time.monotonic() + self.PROJECT_PICKER_TIMEOUT_MS / 1000
        stable_since = None
        stable_signature = None
        last_error = None

        while time.monotonic() < deadline:
            project_row = None
            current_signature = None
            for selector in selectors:
                try:
                    candidates = page.locator(selector)
                    for index in range(candidates.count()):
                        candidate = candidates.nth(index)
                        if not candidate.is_visible() or not candidate.is_enabled():
                            continue
                        box = candidate.bounding_box()
                        if not box:
                            continue
                        project_row = candidate
                        current_signature = (
                            selector,
                            index,
                            round(box["x"]),
                            round(box["y"]),
                            round(box["width"]),
                            round(box["height"]),
                        )
                        break
                except Exception as exc:
                    last_error = exc
                if project_row is not None:
                    break

            if project_row is None:
                stable_since = None
                stable_signature = None
            elif current_signature != stable_signature:
                stable_signature = current_signature
                stable_since = time.monotonic()
            elif time.monotonic() - stable_since >= stable_duration_seconds:
                return project_row
            page.wait_for_timeout(100)

        detail = f"; 最后错误: {last_error}" if last_error else ""
        raise TimeoutError(
            "15秒内未找到稳定可操作的“项目”栏"
            f"{detail}"
        )

    def _visible_project_search_input(self, page):
        selectors = [
            "[data-role='popup'] ul#locator-projects input[placeholder='搜索']",
            "ul#locator-projects input[placeholder='搜索']",
            "ul[id='locator-projects'] input[placeholder*='搜索']",
            ".next-overlay-wrapper.opened input[placeholder='搜索']",
            ".next-overlay-wrapper.opened input[placeholder*='搜索']",
        ]
        for selector in selectors:
            try:
                candidates = page.locator(selector)
                for index in range(candidates.count()):
                    candidate = candidates.nth(index)
                    if candidate.is_visible() and candidate.is_enabled():
                        return candidate, selector, index
            except Exception:
                continue
        return None, None, None

    def _wait_project_search_input_ready(
        self,
        page,
        timeout_ms=None,
        stable_duration_seconds=0.5,
    ):
        """等待项目搜索框挂载完成，并保持位置稳定。"""
        timeout_ms = timeout_ms or self.PROJECT_PICKER_TIMEOUT_MS
        deadline = time.monotonic() + timeout_ms / 1000
        stable_since = None
        stable_signature = None

        while time.monotonic() < deadline:
            search_input, selector, index = self._visible_project_search_input(page)
            box = search_input.bounding_box() if search_input is not None else None
            ready_signature = None
            if box:
                ready_signature = (
                    selector,
                    index,
                    round(box["x"]),
                    round(box["y"]),
                    round(box["width"]),
                    round(box["height"]),
                )

            if search_input is None or ready_signature is None:
                stable_since = None
                stable_signature = None
            elif ready_signature != stable_signature:
                stable_signature = ready_signature
                stable_since = time.monotonic()
            elif time.monotonic() - stable_since >= stable_duration_seconds:
                return search_input

            page.wait_for_timeout(100)

        raise TimeoutError(
            "项目下拉展开后，搜索输入框仍未完成稳定挂载"
        )

    def _open_project_dropdown(self, page):
        """展开“项目”下拉并等待搜索输入框就绪，不改变当前项目值。"""
        try:
            search_input, _, _ = self._visible_project_search_input(page)
            if search_input is None:
                # 打开外层“选择位置”弹层时已经完成过 0.5 秒稳定性校验。
                # 此处只重新获取当前 DOM 节点，避免对同一个项目栏重复等待。
                project_row = self._wait_location_picker_ready(
                    page,
                    stable_duration_seconds=0.0,
                )
                trigger = None
                try:
                    trigger = self._first_visible_within(
                        page,
                        project_row,
                        ["[aria-haspopup='true']", "[class*='trigger_']"],
                        1000,
                    )
                except Exception:
                    pass

                expanded = False
                if trigger is not None:
                    expanded = trigger.get_attribute("aria-expanded") == "true"
                    if not expanded:
                        trigger.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
                        self._log("已点击“项目”栏下拉触发区域")

                        response_deadline = time.monotonic() + 1.0
                        while time.monotonic() < response_deadline:
                            search_input, _, _ = self._visible_project_search_input(page)
                            expanded = trigger.get_attribute("aria-expanded") == "true"
                            if search_input is not None or expanded:
                                break
                            page.wait_for_timeout(50)

                if search_input is None and not expanded:
                    project_label = self._first_visible_within(
                        page,
                        project_row,
                        [
                            "[class*='title_']:text-is('项目')",
                            ":text-is('项目')",
                        ],
                        self.ELEMENT_TIMEOUT_MS,
                    )
                    project_label.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
                    self._log("项目下拉未响应，已改为点击左侧“项目”文字")

            self._log("正在等待项目搜索输入框异步加载完成...")
            self._wait_project_search_input_ready(page)
            return True
        except Exception as exc:
            raise Exception(f"未能展开项目下拉并等待搜索框就绪: {exc}")

    def _project_search_text(self):
        """
        Teambition 项目名以数字项目号开头。兼容用户从产品编号中
        带入的 H/h 前缀，但不移除其他字母，避免放宽匹配后误选项目。
        """
        value = self.project_number.strip()
        match = re.fullmatch(r"[Hh](\d+(?:-.*)?)", value)
        return match.group(1) if match else value

    def _fill_project_search(self, page):
        search_text = self._project_search_text()
        if search_text != self.project_number:
            self._log(f"项目号 '{self.project_number}' 已规范化为搜索词 '{search_text}'")
        deadline = time.monotonic() + self.PROJECT_PICKER_TIMEOUT_MS / 1000
        last_error = None
        fill_attempt = 0

        while time.monotonic() < deadline:
            try:
                remaining_ms = max(500, int((deadline - time.monotonic()) * 1000))
                # _open_project_dropdown 已确认搜索框稳定；这里重新获取输入框
                # 后立即填写。若 React 随后重建节点，下面的值保持校验仍会
                # 重新定位并再次填写，因此无需重复等待 0.5 秒。
                search_input = self._wait_project_search_input_ready(
                    page,
                    min(3000, remaining_ms),
                    stable_duration_seconds=0.0,
                )
                fill_attempt += 1
                # 不再先 click 再 fill，减少两次动作之间输入框被 React
                # 重建而 detached 的机会；fill 会自行聚焦并派发输入事件。
                search_input.fill(search_text, timeout=self.ELEMENT_TIMEOUT_MS)
                self._log(
                    f"已向项目搜索框填写项目号“{search_text}”"
                    f"（第 {fill_attempt} 次）"
                )

                matched_since = None
                while time.monotonic() < deadline:
                    current_input, _, _ = self._visible_project_search_input(page)
                    if current_input is None:
                        matched_since = None
                        break
                    current_value = current_input.input_value(timeout=500).strip()
                    if current_value == search_text:
                        if matched_since is None:
                            matched_since = time.monotonic()
                        elif time.monotonic() - matched_since >= 1.0:
                            self._log(
                                f"项目号“{search_text}”已在搜索框中稳定保持"
                            )
                            return True
                    else:
                        # 异步重绘产生了新的空输入框，重新获取后再次填写。
                        matched_since = None
                        break
                    page.wait_for_timeout(100)
            except Exception as exc:
                last_error = exc
            page.wait_for_timeout(100)

        detail = f": {last_error}" if last_error else ""
        raise Exception(
            f"项目号“{search_text}”未能在搜索框中稳定保持，可能被异步刷新覆盖"
            f"{detail}"
        )

    @staticmethod
    def _project_item_match_rank(item_text, search_text):
        """
        返回项目候选项的匹配优先级。

        0 表示项目号位于名称开头；1 表示项目号作为独立数字片段出现在
        名称其他位置。使用数字边界可兼容“客户-型号-41945”一类名称，
        同时避免把 41945 误匹配到 141945 或 419456。
        """
        item_text = str(item_text or "").strip()
        search_text = str(search_text or "").strip()
        if not item_text or not search_text:
            return None

        project_number_pattern = re.compile(
            rf"(?<!\d){re.escape(search_text)}(?!\d)"
        )
        match = project_number_pattern.search(item_text)
        if match is None:
            return None
        return 0 if match.start() == 0 else 1

    @staticmethod
    def _project_candidate_is_disabled(candidate):
        """识别 Teambition 中不可点击、隐藏或正在退出的项目候选项。"""
        try:
            if not candidate.is_enabled():
                return True
            if candidate.get_attribute("aria-disabled") == "true":
                return True
            if candidate.get_attribute("aria-hidden") == "true":
                return True
            class_name = candidate.get_attribute("class") or ""
            return "next-disabled" in class_name.split()
        except Exception:
            # 候选项在异步刷新时已失效，按不可点击处理并在下一轮重新定位。
            return True

    def _click_project_search_result(self, page):
        search_text = self._project_search_text()
        selectors = [
            "ul#locator-projects li[role='menuitem']",
            "ul[id='locator-projects'] li[role='menuitem']",
            ".next-overlay-wrapper.opened li[role='menuitem']",
        ]
        deadline = time.monotonic() + self.PROJECT_PICKER_TIMEOUT_MS / 1000
        stable_key = None
        stable_since = None
        last_visible_texts = []
        last_disabled_matches = []
        last_click_error = None

        while time.monotonic() < deadline:
            matched_result = None
            matched_rank = None
            current_key = None
            visible_texts = []
            disabled_matches = []

            for selector in selectors:
                try:
                    candidates = page.locator(selector)
                    for index in range(candidates.count()):
                        candidate = candidates.nth(index)
                        if not candidate.is_visible():
                            continue
                        item_text = (candidate.text_content(timeout=500) or "").strip()
                        if item_text:
                            visible_texts.append(item_text)
                        match_rank = self._project_item_match_rank(
                            item_text, search_text
                        )
                        if match_rank is None:
                            continue
                        if self._project_candidate_is_disabled(candidate):
                            disabled_matches.append(item_text)
                            continue
                        box = candidate.bounding_box()
                        if not box:
                            continue
                        if matched_rank is None or match_rank < matched_rank:
                            matched_result = candidate
                            matched_rank = match_rank
                            current_key = (
                                selector,
                                index,
                                item_text,
                                match_rank,
                                round(box["x"]),
                                round(box["y"]),
                            )
                        if matched_rank == 0:
                            break
                except Exception:
                    continue
                if matched_rank == 0:
                    break

            last_visible_texts = visible_texts or last_visible_texts
            last_disabled_matches = disabled_matches or last_disabled_matches
            if matched_result is None:
                stable_key = None
                stable_since = None
            elif current_key != stable_key:
                stable_key = current_key
                stable_since = time.monotonic()
            elif time.monotonic() - stable_since >= 0.5:
                # 点击前再次确认 actionability，避免稳定等待期间 React 将
                # 原候选项替换成 disabled/aria-hidden 的过渡节点。
                if self._project_candidate_is_disabled(matched_result):
                    stable_key = None
                    stable_since = None
                    page.wait_for_timeout(100)
                    continue
                try:
                    matched_result.click(timeout=self.ELEMENT_TIMEOUT_MS)
                except Exception as exc:
                    # 异步重绘导致节点失效时，在当前下拉框内重新获取候选项，
                    # 不立即关闭外层弹层并从头重试整个流程。
                    last_click_error = exc
                    stable_key = None
                    stable_since = None
                    page.wait_for_timeout(100)
                    continue
                match_mode = (
                    "项目号位于名称开头"
                    if current_key[3] == 0
                    else "项目号为名称中的独立片段"
                )
                self._log(
                    f"已点击稳定的项目搜索结果: {current_key[2]}"
                    f"（{match_mode}）"
                )

                close_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
                closed_since = None
                while time.monotonic() < close_deadline:
                    search_input, _, _ = self._visible_project_search_input(page)
                    if search_input is None:
                        if closed_since is None:
                            closed_since = time.monotonic()
                        elif time.monotonic() - closed_since >= 0.3:
                            self._log("项目选项下拉框已关闭，开始校验项目右侧值")
                            return True
                    else:
                        closed_since = None
                    page.wait_for_timeout(100)
                raise TimeoutError("点击项目搜索结果后，项目选项下拉框未关闭")
            page.wait_for_timeout(100)

        raise Exception(
            f"未找到包含独立项目号“{search_text}”的可点击稳定搜索结果；"
            f"当前可见选项: {last_visible_texts or '无'}；"
            f"已跳过禁用项: {last_disabled_matches or '无'}；"
            f"最后点击错误: {last_click_error or '无'}"
        )

    def _verify_selected_project(self, page, expected_project_number):
        """持续确认“项目”右侧包含目标项目号，防止异步误选。"""
        row_selectors = [
            "[data-role='popup'] div[data-role='item']:has([class*='title_']:text-is('项目'))",
            ".next-overlay-wrapper.opened div[data-role='item']:has([class*='title_']:text-is('项目'))",
            "div[data-role='item']:has([class*='title_']:text-is('项目'))",
        ]
        value_selectors = [
            ":scope > [aria-haspopup='true'] [class*='label_']",
            ":scope > [class*='trigger_'] [class*='label_']",
            "[aria-haspopup='true'] [class*='label_']",
            "[class*='trigger_'] [class*='label_']",
        ]
        deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        matched_since = None
        last_text = ""

        while time.monotonic() < deadline:
            try:
                project_row = self._first_visible_locator(
                    page, row_selectors, min(1000, self.ELEMENT_TIMEOUT_MS)
                )
                current_value = None
                for selector in value_selectors:
                    candidates = project_row.locator(selector)
                    for index in range(candidates.count()):
                        candidate = candidates.nth(index)
                        if candidate.is_visible():
                            current_value = candidate
                            break
                    if current_value is not None:
                        break
                if current_value is None:
                    raise RuntimeError("无法定位“项目”右侧当前值")

                last_text = (current_value.text_content(timeout=500) or "").strip()
                if expected_project_number in last_text:
                    if matched_since is None:
                        matched_since = time.monotonic()
                        self._log(
                            f"项目右侧已显示“{last_text}”，继续观察是否被异步刷新..."
                        )
                    elif (
                        time.monotonic() - matched_since
                        >= self.FINAL_STABILITY_SECONDS
                    ):
                        self._log(
                            f"项目选择已稳定确认，右侧包含项目号“{expected_project_number}”"
                        )
                        return True
                else:
                    matched_since = None
            except Exception:
                matched_since = None
            page.wait_for_timeout(100)

        raise RuntimeError(
            f"项目右侧未稳定包含项目号“{expected_project_number}”，"
            f"当前显示: {last_text or '无法读取'}"
        )

    def _select_project_with_verification(self, page):
        """选择项目并闭环校验；误选或异步回退时最多重试三次。"""
        expected_project_number = self._project_search_text()
        last_error = None

        for attempt in range(1, 4):
            try:
                self._log(f"正在选择项目“{expected_project_number}”（第 {attempt}/3 次）...")
                self._click_project_picker(page)
                self._open_project_dropdown(page)
                self._fill_project_search(page)
                self._click_project_search_result(page)
                self._verify_selected_project(page, expected_project_number)
                return True
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    self._log(
                        f"项目选择校验未通过: {exc}；正在重新打开项目下拉并重选..."
                    )
                    page.wait_for_timeout(500)

        raise Exception(
            f"连续三次选择后，“项目”右侧仍未稳定包含“{expected_project_number}”: "
            f"{last_error}"
        )

    @staticmethod
    def _location_item_value(row_text, field_name):
        lines = [
            line.strip()
            for line in str(row_text or "").splitlines()
            if line.strip()
        ]
        value = " ".join(line for line in lines if line != field_name)
        # 类型图标/分隔线在部分版本中会被 inner_text 读成“| 变更”。
        # 这些只是装饰文本，不属于实际字段值。
        return re.sub(r"^[\s|｜:：·•—-]+", "", value).strip()

    @staticmethod
    def _close_open_type_menu(page):
        """只关闭展开的类型菜单，不得误关外层“选择位置”弹层。"""
        menus = page.locator(
            ".next-overlay-wrapper.opened:has(li[role='menuitem'])"
        )
        for index in range(menus.count()):
            try:
                if menus.nth(index).is_visible():
                    page.keyboard.press("Escape")
                    return True
            except Exception:
                continue
        return False

    def _location_type_row(self, page, timeout=None):
        timeout = timeout or self.ELEMENT_TIMEOUT_MS
        return self._first_visible_locator(
            page,
            [
                "div[data-role='popup']:visible "
                "div[data-role='item']"
                ":has([class*='title_']:text-is('类型'))",
                ".dropdown-container[data-role='popup']:visible "
                "div[data-role='item']"
                ":has([class*='title_']:text-is('类型'))",
                ".next-overlay-wrapper:visible "
                "div[data-role='item']"
                ":has([class*='title_']:text-is('类型'))",
            ],
            timeout,
        )

    def _verify_location_task_type(self, page, expected="变更"):
        deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        matched_since = None
        last_value = ""
        while time.monotonic() < deadline:
            try:
                row = self._location_type_row(page, timeout=500)
                last_value = self._location_item_value(
                    row.inner_text(timeout=500), "类型"
                )
                if last_value == expected:
                    if matched_since is None:
                        matched_since = time.monotonic()
                    elif time.monotonic() - matched_since >= 1.0:
                        self._log(
                            f"选择位置中的“类型”已稳定确认为“{expected}”"
                        )
                        return True
                else:
                    matched_since = None
            except Exception:
                matched_since = None
            page.wait_for_timeout(100)
        raise RuntimeError(
            f"选择位置中的“类型”未稳定保持为“{expected}”，"
            f"当前值: {last_value or '无法读取'}"
        )

    def _ensure_change_task_type(self, page):
        """在选择迭代前，将位置类型设置为“变更”或“TZ变更”。"""
        allowed_types = self.LOCATION_CHANGE_TYPES
        last_error = None
        for attempt in range(1, 4):
            try:
                type_row = self._location_type_row(page)
                current_value = self._location_item_value(
                    type_row.inner_text(timeout=1000), "类型"
                )
                if current_value in allowed_types:
                    self._log(
                        f"选择位置中的“类型”当前已是“{current_value}”"
                    )
                    self._verify_location_task_type(
                        page, expected=current_value
                    )
                    return True

                triggers = type_row.locator("[aria-haspopup='true']")
                trigger = triggers.first if triggers.count() else type_row
                trigger.scroll_into_view_if_needed(
                    timeout=self.ELEMENT_TIMEOUT_MS
                )
                trigger.click(timeout=self.ELEMENT_TIMEOUT_MS)
                self._log(
                    f"已展开选择位置中的“类型”下拉框"
                    f"（第 {attempt}/3 次）"
                )

                option_selectors = []
                for target_type in allowed_types:
                    option_selectors.extend(
                        (
                            ".next-overlay-wrapper.opened "
                            "li[role='menuitem']"
                            f":has([class*='menu-item-text']"
                            f":text-is('{target_type}'))",
                            ".next-overlay-wrapper.opened "
                            "li[role='menuitem']"
                            f":has([class*='menuitem-text']"
                            f":text-is('{target_type}'))",
                            ".next-overlay-wrapper.opened "
                            "li[role='menuitem']"
                            f":has(span:text-is('{target_type}'))",
                        )
                    )
                option = self._first_visible_locator(
                    page, option_selectors, self.ELEMENT_TIMEOUT_MS
                )
                selected_type = self._location_item_value(
                    option.inner_text(timeout=1000), ""
                )
                if selected_type not in allowed_types:
                    raise RuntimeError(
                        f"类型菜单返回了无法识别的选项“{selected_type}”"
                    )
                option.click(timeout=self.ELEMENT_TIMEOUT_MS)
                self._log(
                    f"已在类型下拉框中精确选择“{selected_type}”"
                )
                self._verify_location_task_type(
                    page, expected=selected_type
                )
                return True
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    self._log(
                        f"位置类型选择未稳定生效: {exc}；"
                        "清理残留类型菜单后重新定位"
                    )
                    self._close_open_type_menu(page)
                    page.wait_for_timeout(500)

        raise Exception(
            "未能将选择位置中的“类型”稳定切换为"
            f"“{'”或“'.join(allowed_types)}”: {last_error}"
        )

    def _select_iteration(self, page):
        iteration_row_selectors = [
            "div[data-role='item']:has(.title_mjze__detail:text-is('迭代'))",
            "div[data-role='item']:has([class*='title_']:text-is('迭代'))",
            "div[data-role='item']:has-text('迭代')",
            "[class*='item_']:has-text('迭代')",
        ]
        try:
            iteration_row = self._first_visible_locator(
                page, iteration_row_selectors, self.ELEMENT_TIMEOUT_MS
            )
        except Exception as exc:
            raise Exception(f"未能定位“迭代”字段: {exc}")

        try:
            current_text = iteration_row.inner_text(timeout=self.ELEMENT_TIMEOUT_MS)
        except Exception:
            current_text = ""

        if self._iteration_text_matches(current_text):
            return True

        # 截图中的展开事件绑定在带 aria-haspopup 的 trigger 节点上，
        # 点击外层 data-role=item 在部分 Teambition 版本中不会打开菜单。
        iteration_trigger_selectors = [
            "div[data-role='item']:has(.title_mjze__detail:text-is('迭代')) [aria-haspopup='true']",
            "div[data-role='item']:has([class*='title_']:text-is('迭代')) [aria-haspopup='true']",
            "[aria-haspopup='true']:has(.title_mjze__detail:text-is('迭代'))",
        ]
        iteration_label_selectors = [
            ".title_mjze__detail:text-is('迭代')",
            "[class*='title_']:text-is('迭代')",
            ":text-is('迭代')",
        ]
        max_attempts = 3
        last_error = None
        for attempt in range(1, max_attempts + 1):
            try:
                iteration_trigger = None
                try:
                    iteration_trigger = self._first_visible_locator(
                        page, iteration_trigger_selectors, 1200
                    )
                except Exception:
                    pass

                trigger_responded = False
                if iteration_trigger is not None:
                    is_expanded = (
                        iteration_trigger.get_attribute("aria-expanded") == "true"
                    )
                    if not is_expanded:
                        iteration_trigger.click(
                            force=True, timeout=self.ELEMENT_TIMEOUT_MS
                        )
                        self._log(
                            f"已点击“迭代”下拉按钮（第 {attempt}/{max_attempts} 次）"
                        )
                    else:
                        self._log("迭代下拉框仍处于展开状态，继续查找目标选项...")

                    response_deadline = time.monotonic() + 1.0
                    while time.monotonic() < response_deadline:
                        is_expanded = (
                            iteration_trigger.get_attribute("aria-expanded") == "true"
                        )
                        has_visible_options = (
                            page.locator(".next-menu-item-inner:visible").count() > 0
                        )
                        if is_expanded or has_visible_options:
                            trigger_responded = True
                            break
                        page.wait_for_timeout(50)

                if not trigger_responded:
                    iteration_label = self._first_visible_within(
                        page,
                        iteration_row,
                        iteration_label_selectors,
                        self.ELEMENT_TIMEOUT_MS,
                    )
                    iteration_label.click(
                        force=True, timeout=self.ELEMENT_TIMEOUT_MS
                    )
                    self._log("迭代下拉未响应，已改为点击左侧“迭代”文字")

                self._click_matching_iteration_option(page)
                self._verify_selected_iteration(page, iteration_row_selectors)
                return True
            except Exception as exc:
                last_error = exc
                if attempt < max_attempts:
                    self._log(
                        f"第 {attempt} 次选择后未能稳定保持“{self.iteration_text}”"
                        "，等待页面异步更新完成后重试..."
                    )
                    page.wait_for_timeout(1000)

        raise Exception(
            f"未能稳定选择迭代选项“{self.iteration_text}”"
            f"（目标文本后不能紧跟“-大写字母”）: {last_error}"
        )

    def _iteration_text_matches(self, option_text):
        """匹配完整输入；输入之后若紧跟“-大写字母”则排除该选项。"""
        target = self.iteration_text.strip()
        if not target:
            return False
        return re.search(re.escape(target) + r"(?!-[A-Z])", option_text or "") is not None

    def _click_matching_iteration_option(self, page):
        """等待下拉目标稳定后，逆序匹配并使用 Playwright 普通点击。"""
        target = self.iteration_text.strip()
        if not target:
            raise ValueError("迭代匹配文本不能为空")

        deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        last_error = None
        stable_key = None
        stable_count = 0
        required_stable_checks = 3

        self._log(f"正在等待迭代下拉选项“{target}”加载并稳定...")

        while time.monotonic() < deadline:
            matched_this_round = False
            try:
                menu_items = page.locator(".next-menu-item-inner")
                item_count = menu_items.count()

                # 必须从页面中的最后一个同类元素开始向前查找。
                for index in range(item_count - 1, -1, -1):
                    menu_item = menu_items.nth(index)
                    try:
                        if not menu_item.is_visible():
                            continue

                        # text_content 会合并该元素所有子节点的完整文字，
                        # 不受网页上省略号截断的影响。
                        item_text = menu_item.text_content(timeout=1000) or ""
                        if not self._iteration_text_matches(item_text):
                            continue

                        matched_this_round = True
                        menu_item.scroll_into_view_if_needed(timeout=1000)
                        box = menu_item.bounding_box(timeout=1000)
                        if box is None:
                            stable_key = None
                            stable_count = 0
                            continue

                        # 下拉展开时元素可能已经可见，但位置仍在动画中。
                        # 文本、索引、总数和位置连续三次相同才认为加载完成。
                        current_key = (
                            item_count,
                            index,
                            item_text.strip(),
                            round(box["x"]),
                            round(box["y"]),
                            round(box["width"]),
                            round(box["height"]),
                        )
                        if current_key == stable_key:
                            stable_count += 1
                        else:
                            stable_key = current_key
                            stable_count = 1

                        if stable_count < required_stable_checks:
                            break

                        # 不使用 force，让 Playwright 自己等待元素满足可见、
                        # 稳定、可接收事件等 actionability 条件。
                        menu_item.click(timeout=self.ELEMENT_TIMEOUT_MS)
                        self._log(
                            f"目标选项稳定后，已从 {item_count} 个菜单元素中逆序点击第 "
                            f"{index + 1} 个迭代选项: {item_text.strip()}"
                        )
                        return True
                    except Exception as exc:
                        last_error = exc
                        continue
            except Exception as exc:
                last_error = exc

            if not matched_this_round:
                stable_key = None
                stable_count = 0
            page.wait_for_timeout(100)

        detail = f"; 最后错误: {last_error}" if last_error else ""
        raise TimeoutError(
            f"逆序检查 .next-menu-item-inner 后未找到可见迭代选项“{target}”{detail}"
        )

    def _verify_selected_iteration(self, page, iteration_row_selectors):
        """当前值必须连续稳定一段时间，避免异步渲染把选择恢复为默认值。"""
        deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        last_text = ""
        matched_since = None
        stable_duration_seconds = self.FINAL_STABILITY_SECONDS

        while time.monotonic() < deadline:
            try:
                iteration_row = self._first_visible_locator(
                    page, iteration_row_selectors, min(1000, self.ELEMENT_TIMEOUT_MS)
                )
                current_value_selectors = [
                    ":scope > [aria-haspopup='true'] [class*='label_']",
                    ":scope > [class*='trigger_'] [class*='label_']",
                    "[aria-haspopup='true'] > [class*='label_']",
                ]
                current_value = None
                for selector in current_value_selectors:
                    labels = iteration_row.locator(selector)
                    for index in range(labels.count()):
                        label = labels.nth(index)
                        if label.is_visible():
                            current_value = label
                            break
                    if current_value is not None:
                        break

                if current_value is None:
                    raise RuntimeError("无法定位迭代字段的当前值 label")

                last_text = current_value.text_content(timeout=1000) or ""
                if self._iteration_text_matches(last_text):
                    if matched_since is None:
                        matched_since = time.monotonic()
                        self._log(
                            f"迭代字段已显示目标值，继续观察是否被异步重置: "
                            f"{last_text.strip()}"
                        )
                    elif time.monotonic() - matched_since >= stable_duration_seconds:
                        self._log(f"迭代选择已稳定确认: {last_text.strip()}")
                        return True
                else:
                    matched_since = None
            except Exception:
                matched_since = None
            page.wait_for_timeout(100)

        raise RuntimeError(
            f"点击候选项后迭代字段未稳定保持“{self.iteration_text}”"
            f"，当前显示: {last_text.strip() or '无法读取'}"
        )

    def _confirm_location_dialog(self, page):
        selectors = [
            "[role='dialog']:has-text('选择位置') button:has-text('确定')",
            ".next-overlay-wrapper.opened button:has-text('确定')",
            "button.next-btn-primary:has-text('确定')",
            "button:has-text('确定')",
        ]
        try:
            return self._click_first_visible(page, selectors)
        except Exception as exc:
            raise Exception(f"未能定位或点击选择位置弹层“确定”按钮: {exc}")

    def _keep_privacy_if_prompted(self, page, timeout_ms=0):
        """可选处理“是否设为公开模式”弹窗；未出现时不影响主流程。"""
        selectors = [
            ".next-dialog:has-text('是否设为公开模式') button:has-text('保持隐私')",
            ".next-message:has-text('是否设为公开模式') button:has-text('保持隐私')",
            "[role='dialog']:has-text('是否设为公开模式') button:has-text('保持隐私')",
            "button:has(.next-btn-children:text-is('保持隐私'))",
            "button:has-text('保持隐私')",
        ]
        deadline = time.monotonic() + timeout_ms / 1000

        while True:
            for selector in selectors:
                try:
                    buttons = page.locator(selector)
                    for index in range(buttons.count()):
                        button = buttons.nth(index)
                        if not button.is_visible():
                            continue
                        button.click(timeout=self.ELEMENT_TIMEOUT_MS)
                        self._log("检测到“是否设为公开模式”弹窗，已点击“保持隐私”")
                        return True
                except Exception:
                    continue

            if time.monotonic() >= deadline:
                return False
            page.wait_for_timeout(100)

    @staticmethod
    def _field_name_candidates(field_name):
        if isinstance(field_name, (tuple, list)):
            return tuple(
                str(name).strip() for name in field_name if str(name).strip()
            )
        return (str(field_name).strip(),)

    def _custom_field_locator(self, page, field_name):
        """在当前创建弹窗内按左侧字段名定位，兼容字段改名。"""
        field_names = self._field_name_candidates(field_name)
        scope_prefixes = (
            "div[class*='creator-micro-app-container']:visible ",
            "div[class*='new-creator-view']:visible ",
            "section[class*='creator-body']:visible ",
            "",
        )
        selectors = []
        for scope in scope_prefixes:
            for name in field_names:
                selectors.extend(
                    (
                        f"{scope}div[data-role='object-field']"
                        f":has([class*='object-field-name']:text-is('{name}'))",
                        f"{scope}div[data-role='object-field']"
                        f":has([data-role='object-field-left']:has-text('{name}'))",
                        f"{scope}div[data-role='object-field']"
                        f":has([class*='object-field-left']:has-text('{name}'))",
                    )
                )
        return self._first_visible_locator(page, selectors, self.ELEMENT_TIMEOUT_MS)

    def _first_visible_within(self, page, root, selectors, timeout):
        """在指定字段容器内部轮询可见子元素。"""
        deadline = time.monotonic() + timeout / 1000
        last_error = None
        while time.monotonic() < deadline:
            for selector in selectors:
                try:
                    candidates = root.locator(selector)
                    for index in range(candidates.count()):
                        candidate = candidates.nth(index)
                        if candidate.is_visible():
                            return candidate
                except Exception as exc:
                    last_error = exc
            page.wait_for_timeout(50)
        detail = f"; 最后错误: {last_error}" if last_error else ""
        raise TimeoutError(f"字段内部未找到可见元素: {' | '.join(selectors)}{detail}")

    def _verify_custom_field_value(self, page, field_name, expected_value):
        """字段右侧值持续保持目标内容才算成功，避免异步刷新回默认值。"""
        field_label = "/".join(self._field_name_candidates(field_name))
        deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        matched_since = None
        last_text = ""

        while time.monotonic() < deadline:
            try:
                field = self._custom_field_locator(page, field_name)
                value_areas = field.locator(
                    "[data-role='object-field-right'], [class*='object-field__right']"
                )
                if value_areas.count() == 0:
                    value_area = field
                else:
                    value_area = value_areas.first
                last_text = value_area.text_content(timeout=1000) or ""

                if expected_value in last_text:
                    if matched_since is None:
                        matched_since = time.monotonic()
                    elif (
                        time.monotonic() - matched_since
                        >= self.FINAL_STABILITY_SECONDS
                    ):
                        self._log(
                            f"“{field_label}”已稳定确认为“{expected_value}”"
                        )
                        return True
                else:
                    matched_since = None
            except Exception:
                matched_since = None
            page.wait_for_timeout(100)

        raise RuntimeError(
            f"“{field_label}”未稳定保持为“{expected_value}”，"
            f"当前显示: {last_text.strip() or '无法读取'}"
        )

    def _project_engineer_current_text(self, page):
        """只读取“项目工程师”右侧值，避免字段名干扰人员匹配。"""
        field = self._custom_field_locator(page, "项目工程师")
        value_areas = field.locator(
            "[data-role='object-field-right'], [class*='object-field__right']"
        )
        value_area = value_areas.first if value_areas.count() else field
        return (value_area.text_content(timeout=1000) or "").strip()

    def _open_mismatched_project_engineer_dropdown(self, page, current_text):
        """悬停当前人员项，等待右侧下拉箭头出现并点击。"""
        field = self._custom_field_locator(page, "项目工程师")
        person_title = self._first_visible_within(
            page,
            field,
            [
                "[class*='item-content-title']",
                "[class*='item-content'] [aria-haspopup='true']",
                "[data-role='object-field-right'] [class*='content']",
            ],
            self.ELEMENT_TIMEOUT_MS,
        )
        person_item = person_title.locator(
            "xpath=ancestor::*[contains(@class, 'item-wrapper')][1]"
        )
        if person_item.count() == 0:
            person_item = person_title

        # 姓名和下拉箭头实际位于 item-wrapper-line 下的两个兄弟 item-wrapper。
        # 必须悬停整行，并把箭头搜索范围放大到精确的“项目工程师”字段。
        hover_row = person_title.locator(
            "xpath=ancestor::*[contains(@class, 'item-wrapper-line')][1]"
        )
        hover_target = hover_row if hover_row.count() else person_item
        hover_target.scroll_into_view_if_needed(timeout=self.ELEMENT_TIMEOUT_MS)
        hover_target.hover(timeout=self.ELEMENT_TIMEOUT_MS)
        page.wait_for_timeout(200)

        dropdown_button = self._first_visible_within(
            page,
            field,
            [
                "[class*='single-drop-down']:has(use[href='#at-chevron-down-s'])",
                "[class*='single-drop-down']:has(use[xlink\\:href='#at-chevron-down-s'])",
                "i:has(use[href='#at-chevron-down-s'])",
                "i:has(use[xlink\\:href='#at-chevron-down-s'])",
                "svg:has(use[href='#at-chevron-down-s'])",
                "svg:has(use[xlink\\:href='#at-chevron-down-s'])",
                "i.next-icon-chevron-down-s",
                "[class*='single-drop-down']",
            ],
            self.ELEMENT_TIMEOUT_MS,
        )
        self._log(
            f"当前项目工程师“{current_text}”与预设不一致，"
            "已悬停人员项并显示下拉箭头"
        )
        try:
            dropdown_button.click(timeout=self.ELEMENT_TIMEOUT_MS)
        except Exception:
            dropdown_button.click(force=True, timeout=self.ELEMENT_TIMEOUT_MS)
        self._log("已点击项目工程师右侧下拉箭头，准备重新选择人员")
        return True

    def _select_project_engineer(self, page, engineer_name="刘虹谊"):
        """优先点击待添加；默认人员不同时通过悬停箭头重新选择。"""
        last_error = None
        for attempt in range(1, 4):
            try:
                field = self._custom_field_locator(page, "项目工程师")
                add_button_selectors = [
                    "[data-role='add-button-text']:text-is('待添加')",
                    "[class*='add-button-text']:text-is('待添加')",
                    ":text-is('待添加')",
                ]
                try:
                    add_button = self._first_visible_within(
                        page,
                        field,
                        add_button_selectors,
                        1200,
                    )
                except Exception:
                    add_button = None

                if add_button is not None:
                    add_button.scroll_into_view_if_needed(
                        timeout=self.ELEMENT_TIMEOUT_MS
                    )
                    add_button.click(timeout=self.ELEMENT_TIMEOUT_MS)
                    self._log(
                        f"已优先点击“项目工程师”的“待添加”（第 {attempt}/3 次）"
                    )
                else:
                    current_text = self._project_engineer_current_text(page)
                    if engineer_name in current_text:
                        self._log(
                            f"项目工程师默认值“{current_text}”与预设"
                            f"“{engineer_name}”一致，跳过修改"
                        )
                        self._verify_custom_field_value(
                            page,
                            "项目工程师",
                            engineer_name,
                        )
                        return True
                    if not current_text:
                        raise RuntimeError(
                            "项目工程师既没有“待添加”，也无法读取当前人员"
                        )
                    self._open_mismatched_project_engineer_dropdown(
                        page,
                        current_text,
                    )

                search_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
                last_search_error = None
                while time.monotonic() < search_deadline:
                    try:
                        search_input = self._first_visible_locator(
                            page,
                            [
                                "[data-role='popup'] input[placeholder='搜索']",
                                ".next-overlay-wrapper.opened input[placeholder='搜索']",
                                "[class*='dropdown-container'] input[placeholder='搜索']",
                            ],
                            800,
                        )
                        search_input.fill(engineer_name, timeout=1500)
                        # fill() 已同步触发 input 事件，只做一次短让步后立即校验，
                        # 不再每轮无条件等待 300ms。
                        page.wait_for_timeout(50)
                        if (
                            search_input.input_value(timeout=500).strip()
                            == engineer_name
                        ):
                            break
                    except Exception as exc:
                        last_search_error = exc
                        page.wait_for_timeout(150)
                else:
                    raise TimeoutError(
                        f"未能稳定填写项目工程师搜索框“{engineer_name}”: "
                        f"{last_search_error}"
                    )
                self._log(f"正在搜索项目工程师: {engineer_name}")

                result = self._first_visible_locator(
                    page,
                    [
                        f"[data-role='popup'] [class*='user-item']:has([class*='content-title'] :text-is('{engineer_name}'))",
                        f"[data-role='popup'] [class*='user-item']:has([class*='text_']:text-is('{engineer_name}'))",
                        f".next-overlay-wrapper.opened [class*='user-item']:has-text('{engineer_name}')",
                        f"[class*='search-user-list'] [class*='user-item']:has-text('{engineer_name}')",
                        f"[data-role='popup'] :text-is('{engineer_name}')",
                        f".next-overlay-wrapper.opened :text-is('{engineer_name}')",
                    ],
                    self.ELEMENT_TIMEOUT_MS,
                )
                result.click(timeout=self.ELEMENT_TIMEOUT_MS)
                self._log(f"已点击项目工程师: {engineer_name}")
                self._verify_custom_field_value(page, "项目工程师", engineer_name)
                return True
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    self._log("项目工程师选择未稳定生效，关闭残留弹层后重试...")
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(1000)

        raise Exception(f"未能稳定选择项目工程师“{engineer_name}”: {last_error}")

    @staticmethod
    def _extended_task_type_candidates(task_type):
        """兼容“拓展任务种类”升级为“变更类型”后的选项名称。"""
        compatibility_names = {
            "软件编码&调试": ("软件任务变更", "软件编码&调试"),
            "固件编译发行": ("固件编译任务变更", "固件编译发行"),
        }
        return compatibility_names.get(task_type, (task_type,))

    def _select_extended_task_type(self, page, task_type="软件编码&调试"):
        """优先选择新版变更类型选项，并兼容旧版拓展任务种类。"""
        field_names = ("拓展任务种类", "变更类型")
        task_type_candidates = self._extended_task_type_candidates(task_type)
        last_error = None
        for attempt in range(1, 4):
            try:
                field = self._custom_field_locator(page, field_names)
                value_areas = field.locator(
                    "[data-role='object-field-right'], [class*='object-field__right']"
                )
                value_area = value_areas.first if value_areas.count() else field
                current_text = (value_area.text_content(timeout=1000) or "").strip()
                selected_task_type = next(
                    (
                        candidate
                        for candidate in task_type_candidates
                        if candidate in current_text
                    ),
                    None,
                )
                if selected_task_type:
                    self._log(
                        f"变更类型默认值“{current_text}”与目标“{selected_task_type}”一致，跳过修改"
                    )
                    self._verify_custom_field_value(
                        page, field_names, selected_task_type
                    )
                    return True

                if current_text and "待添加" not in current_text:
                    field_trigger = self._first_visible_within(
                        page,
                        field,
                        [
                            "[class*='choice-value-inner']",
                            "[class*='choice-value']",
                            "[class*='select-value']:not([class*='vacant'])",
                        ],
                        self.ELEMENT_TIMEOUT_MS,
                    )
                    field_trigger.scroll_into_view_if_needed(
                        timeout=self.ELEMENT_TIMEOUT_MS
                    )
                    field_trigger.click(timeout=self.ELEMENT_TIMEOUT_MS)
                    self._log(
                        f"拓展任务种类当前为“{current_text}”，已点击当前值重新选择"
                    )
                else:
                    add_button = self._first_visible_within(
                        page,
                        field,
                        [
                            ".select-value.vacant-value:text-is('待添加')",
                            "[class*='select-value']:text-is('待添加')",
                            "[data-role='add-button-text']:text-is('待添加')",
                            ":text-is('待添加')",
                        ],
                        self.ELEMENT_TIMEOUT_MS,
                    )
                    add_button.scroll_into_view_if_needed(
                        timeout=self.ELEMENT_TIMEOUT_MS
                    )
                    add_button.click(timeout=self.ELEMENT_TIMEOUT_MS)
                    self._log(
                        f"已精准点击“拓展任务种类”的“待添加”（第 {attempt}/3 次）"
                    )

                option_selectors = []
                for candidate in task_type_candidates:
                    option_selectors.extend(
                        (
                            f"[data-role='popup'] [data-title='{candidate}']",
                            f"[data-role='popup'] [class*='item_']:has([class*='choice-renderer-value']:text-is('{candidate}'))",
                            f".next-overlay-wrapper.opened :text-is('{candidate}')",
                        )
                    )
                option = self._first_visible_locator(
                    page, option_selectors, self.ELEMENT_TIMEOUT_MS
                )
                option.click(timeout=self.ELEMENT_TIMEOUT_MS)
                selected_task_type = next(
                    (
                        candidate
                        for candidate in task_type_candidates
                        if option.get_attribute("data-title") == candidate
                        or candidate
                        in (option.text_content(timeout=1000) or "")
                    ),
                    task_type_candidates[0],
                )
                self._log(f"已点击变更类型: {selected_task_type}")
                self._verify_custom_field_value(
                    page, field_names, selected_task_type
                )
                return True
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    self._log("拓展任务种类选择未稳定生效，关闭残留弹层后重试...")
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(1000)

        raise Exception(
            f"未能稳定选择变更类型“{' / '.join(task_type_candidates)}”: {last_error}"
        )

    def _fill_change_reason(self, page, reason):
        """填写用户在上位机界面中提供的“变更说明”。"""
        last_error = None
        for attempt in range(1, 4):
            try:
                field = self._custom_field_locator(page, "变更原因")
                display = self._first_visible_within(
                    page,
                    field,
                    [
                        "p.text-value[data-title='点击即可编辑']",
                        "[class*='field-info-textarea'] [data-title='点击即可编辑']",
                        "p.text-value",
                        "[class*='field-info-textarea']",
                    ],
                    self.ELEMENT_TIMEOUT_MS,
                )
                display.scroll_into_view_if_needed(timeout=self.ELEMENT_TIMEOUT_MS)
                display.click(timeout=self.ELEMENT_TIMEOUT_MS)

                editor = self._first_visible_within(
                    page,
                    field,
                    [
                        "textarea",
                        "input:not([type='hidden'])",
                        "[contenteditable='true']",
                    ],
                    self.ELEMENT_TIMEOUT_MS,
                )
                editor.fill(reason, timeout=self.ELEMENT_TIMEOUT_MS)
                self._log(f"已填写变更原因: {reason}")

                # 该字段在失去焦点时提交，Tab 可保留正常的 change/blur 事件链。
                editor.press("Tab", timeout=self.ELEMENT_TIMEOUT_MS)

                deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
                matched_since = None
                last_text = ""
                while time.monotonic() < deadline:
                    field = self._custom_field_locator(page, "变更原因")
                    last_text = field.text_content(timeout=1000) or ""

                    # 编辑器尚未卸载时，textarea/input 的值不一定包含在 text_content 中。
                    live_values = []
                    editors = field.locator(
                        "textarea, input:not([type='hidden']), [contenteditable='true']"
                    )
                    for index in range(editors.count()):
                        current_editor = editors.nth(index)
                        try:
                            if current_editor.is_visible():
                                if current_editor.get_attribute("contenteditable") == "true":
                                    live_values.append(
                                        current_editor.text_content(timeout=500) or ""
                                    )
                                else:
                                    live_values.append(
                                        current_editor.input_value(timeout=500)
                                    )
                        except Exception:
                            continue

                    value_matches = reason in last_text or reason in live_values
                    if value_matches:
                        if matched_since is None:
                            matched_since = time.monotonic()
                        elif time.monotonic() - matched_since >= 1.0:
                            self._log(f"变更原因已确认保存: {reason}")
                            return True
                    else:
                        matched_since = None
                    page.wait_for_timeout(100)

                raise RuntimeError(
                    f"变更原因未稳定保存为“{reason}”，当前显示: "
                    f"{last_text.strip() or '无法读取'}"
                )
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    self._log("变更原因填写未稳定生效，等待后重试...")
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(1000)

        raise Exception(f"未能填写变更原因“{reason}”: {last_error}")

    def _type_form_value_and_blur(self, locator, value):
        """模拟真实键盘输入并失焦，触发受控表单的 input/change/blur 事件链。"""
        locator.click(timeout=self.ELEMENT_TIMEOUT_MS)
        locator.press("Control+A", timeout=self.ELEMENT_TIMEOUT_MS)
        locator.press("Backspace", timeout=self.ELEMENT_TIMEOUT_MS)
        # 保留逐键输入以触发 React 受控表单事件，但无需人为放慢到
        # 每字符 80 ms；40 ms 仍是完整的 input/change/blur 事件链。
        locator.type(value, delay=40, timeout=self.ELEMENT_TIMEOUT_MS)
        locator.press("Tab", timeout=self.ELEMENT_TIMEOUT_MS)

    def _visible_planned_hours_frame(self, page, timeout=None):
        """只返回当前可见的计划工时 iframe，避免命中已隐藏的旧 Frame。"""
        timeout = timeout or self.ELEMENT_TIMEOUT_MS
        deadline = time.monotonic() + timeout / 1000
        last_error = None

        while time.monotonic() < deadline:
            try:
                iframe_elements = page.locator(
                    "iframe[src*='work-time-client/ts/plan']"
                )
                for index in range(iframe_elements.count()):
                    iframe = iframe_elements.nth(index)
                    if not iframe.is_visible():
                        continue
                    handle = iframe.element_handle(timeout=500)
                    frame = handle.content_frame() if handle else None
                    if frame is not None:
                        return frame
            except Exception as exc:
                last_error = exc
            page.wait_for_timeout(50)

        detail = f": {last_error}" if last_error else ""
        raise TimeoutError(f"未找到可见的计划工时 iframe{detail}")

    def _clear_existing_planned_hours(self, page, current_text=""):
        """进入工时详情 iframe，删除已有计划工时并关闭详情弹窗。"""
        self._log(
            f"检测到“计划工时”已有默认值“{current_text.strip() or '无法读取'}”，"
            "正在打开工时详情并删除..."
        )

        value_selectors = [
            "[data-role='object-field-right'] span[type='label']",
            "[class*='object-field__right'] span[type='label']",
            "[data-role='object-field-right'] [role='row'] span",
            "[data-role='object-field-right']",
            "[class*='object-field__right']",
        ]

        # 外层字段可能也在异步挂载点击事件：只有详情 iframe 真正出现才算点击成功。
        detail_frame = None
        open_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        while time.monotonic() < open_deadline:
            try:
                detail_frame = self._visible_planned_hours_frame(page, 200)
                break
            except Exception:
                field = self._custom_field_locator(page, "计划工时")
                value_element = self._first_visible_within(
                    page,
                    field,
                    value_selectors,
                    600,
                )
                value_element.click(timeout=1000)
                page.wait_for_timeout(250)
        if detail_frame is None:
            raise TimeoutError("点击计划工时已有值后，工时详情 iframe 未显示")

        self._first_visible_locator(
            detail_frame,
            ["h4:text-is('工时详情')", "header:has-text('工时详情')"],
            self.ELEMENT_TIMEOUT_MS,
        )

        more_button = self._first_visible_locator(
            detail_frame,
            [
                "[data-role='icon'][class*='icon-more']",
                ".dls-icon.icon-more",
                "[class*='icon-more']",
            ],
            self.ELEMENT_TIMEOUT_MS,
        )
        more_button.click(timeout=self.ELEMENT_TIMEOUT_MS)
        self._log("已在工时详情 iframe 中点击“三点”操作按钮")

        delete_button = self._first_visible_locator(
            detail_frame,
            [
                "[data-role='menu-item']:has-text('删除')",
                "[data-role='menu'] :text-is('删除')",
                "[data-role='popup'] :text-is('删除')",
            ],
            self.ELEMENT_TIMEOUT_MS,
        )
        delete_button.click(timeout=self.ELEMENT_TIMEOUT_MS)
        self._log("已点击计划工时记录的“删除”")

        confirm_delete = self._first_visible_locator(
            detail_frame,
            [
                "button[data-role='button']:has-text('确定删除')",
                "button:has-text('确定删除')",
            ],
            self.ELEMENT_TIMEOUT_MS,
        )
        enable_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        while time.monotonic() < enable_deadline:
            if confirm_delete.is_enabled():
                break
            page.wait_for_timeout(100)
        else:
            raise TimeoutError("计划工时“确定删除”按钮未启用")

        confirm_delete.click(timeout=self.ELEMENT_TIMEOUT_MS)
        self._log("已确认删除计划工时默认记录")

        self._first_visible_locator(
            detail_frame,
            [":text-is('暂无工时记录')", "text=暂无工时记录"],
            self.ELEMENT_TIMEOUT_MS,
        )

        close_button = self._first_visible_locator(
            detail_frame,
            [
                "header [data-role='icon'][class*='icon-remove']",
                "header .dls-icon.icon-remove",
                "header [class*='icon-remove']",
                "header [data-role='icon']",
            ],
            self.ELEMENT_TIMEOUT_MS,
        )
        close_button.click(timeout=self.ELEMENT_TIMEOUT_MS)
        self._log("计划工时记录已清空，正在关闭工时详情 iframe")

        close_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        while time.monotonic() < close_deadline:
            visible_iframe = False
            iframe_elements = page.locator(
                "iframe[src*='work-time-client/ts/plan']"
            )
            for index in range(iframe_elements.count()):
                if iframe_elements.nth(index).is_visible():
                    visible_iframe = True
                    break
            if not visible_iframe:
                break
            page.wait_for_timeout(100)
        else:
            raise TimeoutError("关闭工时详情后，计划工时 iframe 仍然可见")

        field = self._custom_field_locator(page, "计划工时")
        self._first_visible_within(
            page,
            field,
            [
                "[data-role='add-button-text']:text-is('待添加')",
                "[class*='add-button-text']:text-is('待添加')",
                ":text-is('待添加')",
            ],
            self.ELEMENT_TIMEOUT_MS,
        )
        self._log("“计划工时”已恢复为“待添加”状态")
        return True

    def _ensure_planned_hours_executor(self, page, work_time_frame, executor_name):
        """确认计划工时执行者；不一致时在 iframe 下拉框中重新选择。"""
        executor_name = (executor_name or "").strip()
        if not executor_name:
            raise ValueError("计划工时执行者不能为空")

        executor_selectors = [
            ".executor-wrapper[role='button']",
            "[role='button'][class*='executor-wrapper']",
            "[role='button']:has(.next-avatar)",
        ]
        executor = self._first_visible_locator(
            work_time_frame,
            executor_selectors,
            self.ELEMENT_TIMEOUT_MS,
        )
        current_text = (executor.text_content(timeout=1000) or "").strip()
        if executor_name in current_text:
            self._log(f"计划工时执行者已是“{executor_name}”，无需修改")
            return True

        self._log(
            f"计划工时执行者当前为“{current_text or '无法读取'}”，"
            f"正在切换为“{executor_name}”..."
        )
        popup_selectors = [
            "[data-role='popup']",
            "[x-placement][class*='slide-enter']",
            ".next-overlay-wrapper.opened",
        ]
        popup = None
        popup_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        while time.monotonic() < popup_deadline:
            try:
                popup = self._first_visible_locator(
                    work_time_frame,
                    popup_selectors,
                    200,
                )
                break
            except Exception:
                # iframe 外壳可见不等于内部 React 已完成事件绑定；重新定位后再点。
                executor = self._first_visible_locator(
                    work_time_frame,
                    executor_selectors,
                    500,
                )
                executor.click(timeout=1000)
                page.wait_for_timeout(250)
        if popup is None:
            raise TimeoutError("点击计划工时执行者后，人员下拉框未显示")

        # 下拉框内容是异步渲染的，输入框可能被 React 替换；每次都重新定位并校验值。
        search_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        last_search_error = None
        while time.monotonic() < search_deadline:
            try:
                search_input = self._first_visible_within(
                    work_time_frame,
                    popup,
                    [
                        "input[placeholder='搜索项目成员']",
                        "input[placeholder*='搜索项目成员']",
                    ],
                    800,
                )
                search_input.fill(executor_name, timeout=1500)
                page.wait_for_timeout(50)
                if search_input.input_value(timeout=500).strip() == executor_name:
                    break
            except Exception as exc:
                last_search_error = exc
                page.wait_for_timeout(150)
        else:
            raise TimeoutError(
                f"未能稳定填写计划工时执行者搜索框“{executor_name}”: "
                f"{last_search_error}"
            )

        # 等待筛选结果真正出现后再点击精确姓名，避免误点推荐列表中的其他人员。
        result = popup.get_by_text(executor_name, exact=True).first
        result.wait_for(state="visible", timeout=self.ELEMENT_TIMEOUT_MS)
        result.click(timeout=self.ELEMENT_TIMEOUT_MS)

        matched_since = None
        verify_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        last_executor_text = current_text
        while time.monotonic() < verify_deadline:
            try:
                executor = self._first_visible_locator(
                    work_time_frame,
                    executor_selectors,
                    500,
                )
                last_executor_text = (
                    executor.text_content(timeout=500) or ""
                ).strip()
                if executor_name in last_executor_text:
                    if matched_since is None:
                        matched_since = time.monotonic()
                    elif time.monotonic() - matched_since >= 0.6:
                        self._log(f"计划工时执行者已切换为“{executor_name}”")
                        return True
                else:
                    matched_since = None
            except Exception:
                matched_since = None
            page.wait_for_timeout(100)

        raise RuntimeError(
            f"计划工时执行者未稳定切换为“{executor_name}”，"
            f"当前显示“{last_executor_text or '无法读取'}”"
        )

    def _set_planned_hours(self, page, hours="0.5", executor_name=None):
        """进入工时页签，在计划工时 iframe 中校验执行者、填写小时数并提交。"""
        last_error = None
        for attempt in range(1, 4):
            try:
                work_hours_tab = self._first_visible_locator(
                    page,
                    [
                        "[data-role='field-groups-tabs'] [data-name='工时']",
                        "[data-role='field-groups-tabs'] :text-is('工时')",
                        "[data-name='工时']",
                    ],
                    self.ELEMENT_TIMEOUT_MS,
                )
                work_hours_tab.scroll_into_view_if_needed(
                    timeout=self.ELEMENT_TIMEOUT_MS
                )
                work_hours_tab.click(timeout=self.ELEMENT_TIMEOUT_MS)
                self._log(f"已点击“工时”页签（第 {attempt}/3 次）")

                add_selectors = [
                    "[data-role='add-button-text']:text-is('待添加')",
                    "[class*='add-button-text']:text-is('待添加')",
                    ":text-is('待添加')",
                ]
                field = self._custom_field_locator(page, "计划工时")
                try:
                    # 先给正常的“待添加”状态一个短等待窗口，避免异步渲染时误判。
                    add_button = self._first_visible_within(
                        page,
                        field,
                        add_selectors,
                        1200,
                    )
                except Exception:
                    current_text = field.text_content(timeout=1000) or ""
                    self._clear_existing_planned_hours(page, current_text)
                    field = self._custom_field_locator(page, "计划工时")
                    add_button = self._first_visible_within(
                        page,
                        field,
                        add_selectors,
                        self.ELEMENT_TIMEOUT_MS,
                    )

                add_button.click(timeout=self.ELEMENT_TIMEOUT_MS)
                self._log("已点击“计划工时”右侧的“待添加”")

                # 弹窗内容来自独立的 work-time-client iframe，必须切换 Frame。
                work_time_frame = self._visible_planned_hours_frame(
                    page,
                    self.ELEMENT_TIMEOUT_MS,
                )

                if executor_name:
                    self._ensure_planned_hours_executor(
                        page,
                        work_time_frame,
                        executor_name,
                    )

                hours_input = work_time_frame.locator(
                    "input[placeholder*='计划工时']"
                ).first
                hours_input.wait_for(
                    state="visible", timeout=self.ELEMENT_TIMEOUT_MS
                )
                self._type_form_value_and_blur(hours_input, hours)
                self._log(f"已在 iframe 中填写计划工时: {hours} 小时")

                submit_button = work_time_frame.locator(
                    "button[type='submit'][data-role='button']:has-text('提交'), "
                    "button[type='submit']:has-text('提交')"
                ).first
                submit_button.wait_for(
                    state="visible", timeout=self.ELEMENT_TIMEOUT_MS
                )

                enable_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
                while time.monotonic() < enable_deadline:
                    if submit_button.is_enabled():
                        break
                    page.wait_for_timeout(100)
                else:
                    raise TimeoutError(
                        f"计划工时已填写为 {hours}，但“提交”按钮仍未启用"
                    )

                submit_button.click(timeout=self.ELEMENT_TIMEOUT_MS)
                self._log("计划工时“提交”按钮已启用并完成点击")

                # 等待 iframe 弹窗关闭，确保提交动作已被外层页面接收。
                close_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
                while time.monotonic() < close_deadline:
                    iframe_elements = page.locator(
                        "iframe[src*='work-time-client/ts/plan']"
                    )
                    iframe_visible = False
                    for index in range(iframe_elements.count()):
                        if iframe_elements.nth(index).is_visible():
                            iframe_visible = True
                            break
                    if not iframe_visible:
                        break
                    page.wait_for_timeout(100)
                else:
                    raise TimeoutError("点击提交后计划工时 iframe 弹窗未关闭")

                self._verify_custom_field_value(page, "计划工时", hours)
                return True
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    self._log("计划工时填写未稳定生效，关闭残留弹窗后重试...")
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(1000)

        raise Exception(f"未能将计划工时设置为 {hours} 小时: {last_error}")

    def _set_actual_hours(self, page, hours="0.5", progress="已完成"):
        """在实际工时 iframe 中填写工时和工作进展，提交后返回主页面。"""
        last_error = None
        for attempt in range(1, 4):
            try:
                field = self._custom_field_locator(page, "实际工时")
                current_text = field.text_content(timeout=1000) or ""
                if hours in current_text and "待添加" not in current_text:
                    self._verify_custom_field_value(page, "实际工时", hours)
                    return True

                add_button = self._first_visible_within(
                    page,
                    field,
                    [
                        "[data-role='add-button-text']:text-is('待添加')",
                        "[class*='add-button-text']:text-is('待添加')",
                        ":text-is('待添加')",
                    ],
                    self.ELEMENT_TIMEOUT_MS,
                )
                add_button.scroll_into_view_if_needed(timeout=self.ELEMENT_TIMEOUT_MS)
                add_button.click(timeout=self.ELEMENT_TIMEOUT_MS)
                self._log(
                    f"已点击“实际工时”右侧的“待添加”（第 {attempt}/3 次）"
                )

                frame_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
                actual_frame = None
                while time.monotonic() < frame_deadline:
                    for frame in page.frames:
                        if "work-time-client/ts/actual" in frame.url:
                            actual_frame = frame
                            break
                    if actual_frame is not None:
                        break
                    page.wait_for_timeout(100)
                if actual_frame is None:
                    raise TimeoutError("未找到实际工时录入 iframe")

                hours_input = actual_frame.locator(
                    "input[placeholder*='实际工时']"
                ).first
                hours_input.wait_for(
                    state="visible", timeout=self.ELEMENT_TIMEOUT_MS
                )
                self._type_form_value_and_blur(hours_input, hours)

                progress_input = actual_frame.locator(
                    "textarea[name='description'][data-role='textarea'], "
                    "textarea[placeholder*='工作进展']"
                ).first
                progress_input.wait_for(
                    state="visible", timeout=self.ELEMENT_TIMEOUT_MS
                )
                self._type_form_value_and_blur(progress_input, progress)
                self._log(
                    f"已在 iframe 中填写实际工时 {hours} 小时，工作进展: {progress}"
                )

                submit_button = actual_frame.locator(
                    "button[type='submit'][data-role='button']:has-text('提交'), "
                    "button[type='submit']:has-text('提交')"
                ).first
                submit_button.wait_for(
                    state="visible", timeout=self.ELEMENT_TIMEOUT_MS
                )

                enable_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
                while time.monotonic() < enable_deadline:
                    if submit_button.is_enabled():
                        break
                    page.wait_for_timeout(100)
                else:
                    hours_value = hours_input.input_value(timeout=500)
                    progress_value = progress_input.input_value(timeout=500)
                    raise TimeoutError(
                        "实际工时和工作进展已填写，但“提交”按钮仍未启用；"
                        f"输入框值: actual={hours_value!r}, progress={progress_value!r}"
                    )

                submit_button.click(timeout=self.ELEMENT_TIMEOUT_MS)
                self._log("实际工时“提交”按钮已启用并完成点击")

                # Playwright 的 Frame 对象无需手动 switch_to；等待 iframe 隐藏后，
                # 后续继续使用 page 定位器即已回到主页面上下文。
                close_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
                while time.monotonic() < close_deadline:
                    iframe_elements = page.locator(
                        "iframe[src*='work-time-client/ts/actual']"
                    )
                    iframe_visible = False
                    for index in range(iframe_elements.count()):
                        if iframe_elements.nth(index).is_visible():
                            iframe_visible = True
                            break
                    if not iframe_visible:
                        break
                    page.wait_for_timeout(100)
                else:
                    raise TimeoutError("点击提交后实际工时 iframe 弹窗未关闭")

                self._log("实际工时 iframe 已关闭，已返回任务主页面")
                self._verify_custom_field_value(page, "实际工时", hours)
                return True
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    self._log("实际工时填写未稳定生效，关闭残留弹窗后重试...")
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(1000)

        raise Exception(
            f"未能填写实际工时 {hours} 小时及工作进展“{progress}”: {last_error}"
        )

    def _complete_and_create_next(self, page):
        """提交当前任务并进入下一个新建任务表单。"""
        button = self._first_visible_locator(
            page,
            [
                "button:has-text('完成并创建下一个')",
                "button:has([class*='progress-button']:has-text('完成并创建下一个'))",
                ":text-is('完成并创建下一个')",
            ],
            self.ELEMENT_TIMEOUT_MS,
        )
        enable_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        while time.monotonic() < enable_deadline:
            if button.is_enabled():
                break
            page.wait_for_timeout(100)
        else:
            raise TimeoutError("“完成并创建下一个”按钮仍处于禁用状态")

        button.click(timeout=self.ELEMENT_TIMEOUT_MS)
        self._log("已点击“完成并创建下一个”，正在等待新任务表单重置...")

    def _complete_current_task(self, page, timeout_ms=20000):
        """点击底部右侧的“完成”，并等待当前任务创建弹窗真正关闭。"""
        button = self._first_visible_locator(
            page,
            [
                "footer[class*='task-creator-footer'] button:text-is('完成')",
                "footer button:text-is('完成')",
                "button.progress-button:text-is('完成')",
                "button:text-is('完成')",
            ],
            self.ELEMENT_TIMEOUT_MS,
        )

        enable_deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        while time.monotonic() < enable_deadline:
            if button.is_enabled():
                break
            page.wait_for_timeout(100)
        else:
            raise TimeoutError("固件编译任务的“完成”按钮仍处于禁用状态")

        button.click(timeout=self.ELEMENT_TIMEOUT_MS)
        self._log("已点击固件编译任务“完成”，正在等待任务创建弹窗关闭...")

        close_deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < close_deadline:
            creator_modals = page.locator(
                "div.modal.in:has(.home-task-creator-view), "
                "div.modal[aria-hidden='false']:has(.home-task-creator-view)"
            )
            modal_visible = False
            for index in range(creator_modals.count()):
                if creator_modals.nth(index).is_visible():
                    modal_visible = True
                    break
            if not modal_visible:
                self._log("固件编译任务已完成创建，任务弹窗已关闭")
                return True
            page.wait_for_timeout(100)

        raise TimeoutError("点击固件编译任务“完成”后，任务创建弹窗未关闭")

    def _wait_next_task_form_ready(self, page, timeout_ms=20000):
        """标题为空且拓展任务种类恢复为待添加时，才认定新任务表单就绪。"""
        title_selectors = [
            "textarea[placeholder*='输入标题']",
            "textarea.title-text-area__GR9m__detail",
            ".next-input textarea",
        ]
        deadline = time.monotonic() + timeout_ms / 1000
        last_title = None
        last_task_type = None

        while time.monotonic() < deadline:
            try:
                title_input = self._first_visible_locator(page, title_selectors, 500)
                last_title = title_input.input_value(timeout=500).strip()

                task_type_field = self._custom_field_locator(
                    page, ("拓展任务种类", "变更类型")
                )
                value_areas = task_type_field.locator(
                    "[data-role='object-field-right'], [class*='object-field__right']"
                )
                value_area = value_areas.first if value_areas.count() else task_type_field
                last_task_type = (value_area.text_content(timeout=500) or "").strip()

                if not last_title and "待添加" in last_task_type:
                    self._log("新任务表单已就绪：标题为空，拓展任务种类已恢复为“待添加”")
                    return True
            except Exception:
                pass
            page.wait_for_timeout(100)

        raise TimeoutError(
            "点击“完成并创建下一个”后，新任务表单未在规定时间内就绪；"
            f"标题={last_title!r}, 拓展任务种类={last_task_type!r}"
        )

    def _fill_compilation_task_title(self, page):
        """等待标题输入框确实为空后，填写编译任务名称。"""
        selectors = [
            "textarea[placeholder*='输入标题']",
            "textarea.title-text-area__GR9m__detail",
            ".next-input textarea",
        ]
        deadline = time.monotonic() + self.ELEMENT_TIMEOUT_MS / 1000
        while time.monotonic() < deadline:
            title_input = self._first_visible_locator(page, selectors, 500)
            if not title_input.input_value(timeout=500).strip():
                title_input.fill(
                    self.firmware_task_title,
                    timeout=self.ELEMENT_TIMEOUT_MS,
                )
                self._log(f"已填写固件编译任务名称: {self.firmware_task_title}")
                return True
            page.wait_for_timeout(100)
        raise TimeoutError("编译任务标题输入框未恢复为空，已停止填写以避免覆盖旧任务")

    def _fill_firmware_compilation_task(self, page):
        """填写“固件编译流程”的人员、时间和自定义字段。"""
        self._fill_compilation_task_title(page)

        self._log(f"正在选择固件编译人员: {self.firmware_compiler_name}")
        self._select_firmware_compiler_with_fallback(page)

        self._log("正在清理并设置固件编译任务开始时间...")
        self._click_start_date_picker(page)
        self._confirm_due_date_picker(page, field_name="开始时间")

        self._log("正在清理并设置固件编译任务截止时间...")
        self._click_due_date_picker(page)
        self._confirm_due_date_picker(page, field_name="截止时间")

        self._log(f"正在清理并设置固件编译任务项目工程师: {self.project_engineer_name}")
        self._select_project_engineer(page, self.project_engineer_name)

        self._log("正在选择固件编译任务拓展任务种类: 固件编译发行")
        self._select_extended_task_type(page, "固件编译发行")

        self._log(f"正在填写固件编译任务变更原因: {self.change_reason}")
        self._fill_change_reason(page, self.change_reason)

        self._log(
            f"正在设置固件编译任务计划工时: 0.3 小时，"
            f"执行者: {self.firmware_compiler_name}"
        )
        self._set_planned_hours(
            page,
            "0.3",
            executor_name=self.firmware_compiler_name,
        )
        self._log("固件编译流程必填内容已填写完成")
        return True

    def run(self):
        playwright = None
        browser = None
        context = None
        try:
            from config.settings import settings

            auth_path = settings.resolve_path(
                self.config.get("paths", {}).get("storage_state", "data/auth.json")
            )
            if not os.path.exists(auth_path):
                self.error_signal.emit("未找到登录凭证，请先在右上角完成登录")
                return

            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(headless=False)
            context = browser.new_context(
                storage_state=auth_path,
                viewport={"width": 1366, "height": 900},
            )
            page = context.new_page()
            page.set_default_timeout(self.ELEMENT_TIMEOUT_MS)
            automation_started = time.monotonic()

            self._log("正在打开 Teambition 项目页...")
            page.goto(self.TARGET_URL, wait_until="domcontentloaded")

            self._log("正在点击左侧蓝色加号...")
            self._click_create_entry(page)

            self._log("正在点击“任务”菜单...")
            self._click_task_menu_item(page)

            self._log("正在填写任务标题...")
            self._fill_task_title(page)

            self._log(f"正在选择当前登录用户: {self.assignee_name}")
            self._select_current_user_as_assignee(page)

            self._log("正在点击“设置截止时间”...")
            self._click_due_date_picker(page)

            self._log("正在确认截止时间...")
            self._confirm_due_date_picker(page)

            self._log(f"正在选择并校验项目号: {self.project_number}")
            project_started = time.monotonic()
            self._select_project_with_verification(page)
            self._log(
                f"项目选择与稳定校验完成，耗时 "
                f"{time.monotonic() - project_started:.2f} 秒"
            )

            self._log("正在检查任务类型是否包含“变更”...")
            self._ensure_change_task_type(page)

            self._log(f"正在选择迭代: {self.iteration_text}")
            iteration_started = time.monotonic()
            self._select_iteration(page)
            self._log(
                f"迭代选择与稳定校验完成，耗时 "
                f"{time.monotonic() - iteration_started:.2f} 秒"
            )

            self._log("正在确认选择位置...")
            self._confirm_location_dialog(page)

            self._log("正在快速检查是否出现公开模式提示...")
            # 这是可选弹窗。旧逻辑在弹窗不存在时固定轮询 5 秒，是正常
            # 创建流程中最明显的无效等待；1.2 秒足以覆盖确认位置后的异步弹出。
            self._keep_privacy_if_prompted(page, timeout_ms=1200)

            self._log("正在检查并清理已有开始时间...")
            self._click_start_date_picker(page)
            self._log("正在确认开始时间...")
            self._confirm_due_date_picker(page, field_name="开始时间")

            self._log(f"正在清理并设置项目工程师: {self.project_engineer_name}")
            self._select_project_engineer(page, self.project_engineer_name)

            self._log("正在选择拓展任务种类: 软件编码&调试")
            self._select_extended_task_type(page, "软件编码&调试")

            self._log(f"正在填写变更说明: {self.change_reason}")
            self._fill_change_reason(page, self.change_reason)

            self._log(f"正在设置计划工时: {self.work_hours} 小时")
            self._set_planned_hours(page, self.work_hours)

            self._log(f"正在填写实际工时: {self.work_hours} 小时，工作进展: 已完成")
            actual_hours_started = time.monotonic()
            self._set_actual_hours(page, self.work_hours, "已完成")
            self._log(
                f"实际工时填写与稳定校验完成，耗时 "
                f"{time.monotonic() - actual_hours_started:.2f} 秒"
            )

            self._complete_and_create_next(page)
            self._wait_next_task_form_ready(page)
            self._fill_firmware_compilation_task(page)
            self._complete_current_task(page)
            self._log(
                f"两项变更任务自动填写完成，总耗时 "
                f"{time.monotonic() - automation_started:.2f} 秒"
            )

            try:
                context.storage_state(path=auth_path)
            except Exception as exc:
                self._log(f"保存登录态失败，可忽略: {exc}")

            self._log("软件编码变更与固件编译流程已填写，请在浏览器中检查并继续。")
            while True:
                try:
                    if not browser.is_connected():
                        break
                    open_pages = [p for p in context.pages if not p.is_closed()]
                    if not open_pages:
                        break
                except Exception:
                    break
                self._keep_privacy_if_prompted(page)
                time.sleep(1)

            self.finished_signal.emit()
        except Exception as exc:
            self.error_signal.emit(str(exc))
        finally:
            try:
                if context:
                    context.close()
            except Exception:
                pass
            try:
                if browser:
                    browser.close()
            except Exception:
                pass
            try:
                if playwright:
                    playwright.stop()
            except Exception:
                pass
