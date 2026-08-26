

"""
文件功能概述：实现 Teambition 任务及项目文件界面的交互逻辑
详细简介：
基于 POM 模式封装了任务列表筛选、日期解析、版本匹配等功能，
支持任务状态切换及多文件批量下载等具体的复杂业务交互。
作者：余越
开发日期：2026-03-18
"""


from pages.base_page import BasePage
from playwright.sync_api import expect
import os
import re
import time
import unicodedata

class TaskPage(BasePage):
    # 选择器常量管理 (建议使用 data-testid 或 稳定的 class/text)
    # 注意：这里的选择器是示例，实际开发需要你用 F12 抓取 TB 真实选择器
    SELECTORS = {
        "task_item_container": ".task-item_O3qTe", # 任务条目容器
        "time_label": "[data-role='time-label']",  # 时间标签
        "subject": ".subject_cFkCV",               # 标题/版本号容器
        "url_handler": ".url-handler",             # 前往项目链接
        # data-app/data-title 是页签的业务属性，比可能随版本变动的 class 稳定。
        "project_file_tab": "[data-app='works']",
        "project_file_tab_title": "[data-title='文件']",
        "project_file_tab_legacy": ".hinted.hint-content.name",
        "elastic_title": ".elastic-title-head",    # 文件列表中的标题元素
        "list_item": ".list-item-display",         # 列表条目容器
        "download_row": "li.library-list-item.library-list-work", # 文件列表行（悬停后显示操作按钮）
        "download_btn": ".work-download-handler.icon.icon-circle-arrow-down-o", # 下载按钮
        "middle_container": ".middle_D10Q0",       # 任务列表中的中间容器(用于定位兄弟元素)
        "tab_file": "text=附件",
        "upload_btn": "button:has-text('上传')",
        "file_input": "input[type='file']"
    }

    def _visible_reviewer_row(self):
        """返回当前可见的“审核人员”字段行，避免命中隐藏的旧任务详情。"""
        rows = self.page.locator("[data-role='object-field']:visible").filter(has_text="审核人员")
        expect(rows.first).to_be_visible(timeout=10000)
        for index in range(rows.count()):
            row = rows.nth(index)
            try:
                label = row.get_by_text("审核人员", exact=True)
                if row.is_visible() and label.count() > 0 and label.first.is_visible():
                    return row
            except Exception:
                continue
        raise TimeoutError("未找到当前可见的“审核人员”字段")

    def _reviewer_names(self, reviewer_row):
        """读取审核人员字段中当前已选择的人员名称。"""
        names = []
        title_nodes = reviewer_row.locator("div[class*='item-content-title']")
        for index in range(title_nodes.count()):
            node = title_nodes.nth(index)
            try:
                if node.is_visible():
                    name = node.inner_text().strip()
                    if name and name not in names:
                        names.append(name)
            except Exception:
                continue
        return names

    def _visible_reviewer_popup(self):
        """定位包含人员搜索框的当前可见下拉层。"""
        visible_search_inputs = self.page.locator(
            "div[class*='dropdown-container']:visible input[placeholder='搜索']:visible"
        )
        expect(visible_search_inputs.last).to_be_visible(timeout=5000)

        popups = self.page.locator("div[class*='dropdown-container']:visible")
        for index in range(popups.count() - 1, -1, -1):
            popup = popups.nth(index)
            try:
                search_input = popup.locator("input[placeholder='搜索']")
                if popup.is_visible() and search_input.count() > 0 and search_input.first.is_visible():
                    return popup, search_input.first
            except Exception:
                continue
        raise TimeoutError("审核人下拉框已点击，但未找到可见的人员搜索框")

    def ensure_reviewer(self, reviewer_name: str):
        """
        在“审核流程”中检查并切换审核人，随后重新读取页面字段进行二次确认。

        定位以业务文本和字段作用域为主，不依赖动态 class 后缀，也不直接点击
        页面中大量重复的 svg 元素。
        """
        target_name = (reviewer_name or "").strip()
        if not target_name:
            raise ValueError("目标审核人不能为空")

        review_tab = self.page.get_by_text("审核流程", exact=True)
        for index in range(review_tab.count()):
            tab = review_tab.nth(index)
            try:
                if tab.is_visible():
                    tab.scroll_into_view_if_needed()
                    tab.click()
                    break
            except Exception:
                continue

        reviewer_row = self._visible_reviewer_row()
        reviewer_row.scroll_into_view_if_needed()
        current_names = self._reviewer_names(reviewer_row)
        if target_name in current_names:
            self.logger.info(f"✅ 当前审核人已是 '{target_name}'，无需切换")
            return True

        self.logger.info(
            f"当前审核人为 '{'、'.join(current_names) or '未识别'}'，"
            f"准备切换为 '{target_name}'"
        )

        # 姓名文字被它的父级 div.square 覆盖并拦截鼠标事件；必须悬停
        # 这个真实的人员卡片，不能 hover 姓名文字或整条字段行。
        reviewer_title = reviewer_row.locator("div[class*='item-content-title']").first
        expect(reviewer_title).to_be_visible(timeout=5000)
        reviewer_card = reviewer_title.locator("..")
        expect(reviewer_card).to_be_visible(timeout=5000)
        reviewer_card.hover(timeout=5000)
        self.logger.info("✅ 已悬停当前审核人的人员卡片")

        # 采集信息确认真实热区是 36x36 的外层 div，而不是内部 svg。
        # data-transition 相对稳定；class 仅使用固定前缀，规避动态哈希后缀。
        dropdown = reviewer_row.locator(
            "div[data-transition='true'][class*='single-drop-down']"
        ).first
        expect(dropdown).to_be_visible(timeout=5000)
        dropdown.click(timeout=5000)
        self.logger.info("✅ 已点击审核人右侧下拉按钮")

        popup, search_input = self._visible_reviewer_popup()

        expect(search_input).to_be_editable(timeout=5000)
        search_input.fill(target_name)

        # 结果行的动态后缀会变化，因此只依赖稳定的 class 前缀，并用精确姓名复核。
        result_rows = popup.locator("div[class*='user-item']").filter(has_text=target_name)
        expect(result_rows.first).to_be_visible(timeout=10000)
        target_result = None
        for index in range(result_rows.count()):
            result_row = result_rows.nth(index)
            exact_name = result_row.get_by_text(target_name, exact=True)
            try:
                if result_row.is_visible() and exact_name.count() > 0 and exact_name.first.is_visible():
                    target_result = result_row
                    break
            except Exception:
                continue

        if target_result is None:
            raise LookupError(f"搜索结果中未找到精确匹配的审核人 '{target_name}'")

        target_result.click()

        # 重新按字段作用域取值，避免使用点击前可能已经失效的 DOM 节点。
        reviewer_row = self._visible_reviewer_row()
        expect(reviewer_row.get_by_text(target_name, exact=True).first).to_be_visible(timeout=10000)
        confirmed_names = self._reviewer_names(reviewer_row)
        if target_name not in confirmed_names:
            raise RuntimeError(
                f"审核人切换后二次确认失败：期望 '{target_name}'，"
                f"页面当前为 '{'、'.join(confirmed_names) or '未识别'}'"
            )

        self.logger.info(f"✅ 审核人已切换并确认成功: {target_name}")
        return True

    def _get_date_match_strings(self, target_date):
        """
        根据目标日期生成 Teambition 可能显示的各种时间字符串
        """
        import datetime
        today = datetime.date.today()
        diff = (target_date - today).days
        
        date_strs = []
        
        # 1. 处理绝对日期格式 (如 3月18日, 2026-03-18)
        month_str = str(target_date.month)
        day_str = str(target_date.day)
        date_strs.append(f"{month_str}月{day_str}日")
        date_strs.append(target_date.strftime("%Y-%m-%d"))
        
        # 2. 处理极近的相对日期
        relative_map = {
            0: "今天",
            -1: "昨天",
            -2: "前天",
            1: "明天",
            2: "后天"
        }
        if diff in relative_map:
            date_strs.append(relative_map[diff])
            
        # 3. 处理周几 (周一, 周二... 周日)
        weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        target_weekday = weekdays[target_date.weekday()]
        
        # 判断是否在“本周” (这里简单定义为 diff 在 -7 到 7 之间且属于同一个自然周或相邻周)
        # TB 通常对本周内的日期直接显示 "周五"
        if abs(diff) < 7:
            date_strs.append(target_weekday)
            
        # 4. 处理 "上周X" / "下周X"
        if -14 < diff < -1:
            date_strs.append(f"上{target_weekday}")
        if 1 < diff < 14:
            date_strs.append(f"下{target_weekday}")
            
        return list(set(date_strs))

    def _extract_version(self, version_text: str) -> str:
        """
        提取项目版本号：提取开头的所有大写字母、数字、点号和横杠，直到遇到空格或中文
        """
        import re
        version_match = re.search(r'^([A-Z0-9.-]+)', version_text) 
        if version_match: 
            project_version = version_match.group(1) 
        else: 
            project_version = version_text[:9]  # 保底逻辑
        return project_version

    def filter_and_click_task(self, keywords: list, target_date, excludes: list = None, existing_folders: set = None):
        """
        核心业务逻辑：
        1. 获取所有 class="task-item_O3qTe" 的元素
        2. 过滤包含 keywords 且不包含 excludes 的元素
        3. 匹配 target_date (支持相对时间如“今天”“上周五”)
        4. 提取版本号，并与 existing_folders 比对。如果已存在则跳过。
        5. 点击第一个未下载的匹配项
        返回: (has_new_task, all_matched_versions)
        """
        self.logger.info(f"Starting filter_and_click_task with keywords: {keywords}, excludes: {excludes}, target_date: {target_date}")
        if existing_folders is None:
            existing_folders = set()

        # 操作前主动关闭可能弹出的系统通知弹窗
        self._dismiss_notification_modal()

        # 等待列表加载
        try:
            self.page.wait_for_selector(self.SELECTORS["task_item_container"], timeout=20000)
        except Exception as e:
            self.logger.error(f"等待任务列表加载超时: {e}")
            self._take_screenshot("error_filter_task_list_timeout")
            raise
        
        # 获取所有任务条目
        items = self.page.locator(self.SELECTORS["task_item_container"])
        count = items.count()
        self.logger.info(f"Found {count} task items.")

        # 准备日期字符串匹配
        date_strs = self._get_date_match_strings(target_date)
        self.logger.info(f"Target date match strings: {date_strs}")

        matched_items = []
        matched_versions = []
        all_today_versions = {}

        for i in range(count):
            item = items.nth(i)
            item_text = item.inner_text()
            
            # 1. 参考用户优化建议：先进行文本维度的综合过滤
            if all(kw in item_text for kw in keywords) and \
               any(ds in item_text for ds in date_strs) and \
               (not excludes or not any(ex in item_text for ex in excludes)):
                
                # 2. 进一步验证时间标签
                time_element = item.locator(self.SELECTORS["time_label"])
                if time_element.count() > 0:
                    time_text = time_element.inner_text().strip()
                    
                    if any(ds in time_text for ds in date_strs):
                        # 3. 提取版本号
                        subject_element = item.locator(self.SELECTORS["subject"])
                        if subject_element.count() > 0:
                            version_text = subject_element.inner_text().strip()
                            version = self._extract_version(version_text)
                            all_today_versions[version] = time_text
                            
                            # --- 新增查重逻辑 ---
                            # 检查该版本号是否已经存在于本地文件夹名称中
                            is_downloaded = False
                            for folder_name in existing_folders:
                                if version in folder_name:
                                    is_downloaded = True
                                    break
                            
                            if is_downloaded:
                                self.logger.info(f"⏭️ 项目本地已存在或本轮已处理，跳过: {version}")
                                continue
                            
                            self.logger.info(f"✅ 找到新项目: {version} (Time: {time_text})")
                            matched_versions.append(version)
                            matched_items.append(item)
                        else:
                            self.logger.warning(f"Item {i} has no subject element for version extraction.")
                else:
                    pass
        
        match_count = len(matched_items)
        self.logger.info(f"Total NEW matched items: {match_count}")

        if match_count == 0:
            self.logger.info("🎉 恭喜！当前日期下没有需要下载的新项目。")
            return False, all_today_versions
        
        # 保存版本号供后续使用
        self.current_project_version = matched_versions[0]
        self.logger.info(f"Setting current_project_version: {self.current_project_version}")

        # 点击第一个匹配项
        self.logger.info("Clicking the first matched item...")
        self._dismiss_notification_modal()  # 点击前再关闭一次，防止弹窗在这期间出现
        matched_items[0].click()
        
        # 增加短暂停留，让用户在 GUI 运行期间能看到点击跳转的动作
        self.page.wait_for_timeout(3000)
        self.page.wait_for_load_state("networkidle")
        return True, all_today_versions

    def upload_files_to_task(self, version: str, file_paths: list):
        """
        自动定位到指定项目的任务节点并上传文件。
        1. 根据版本号或名称在任务列表中找到对应的项目
        2. 点击进入任务详情页
        3. 切换到“附件”或“文件”标签
        4. 点击“上传”按钮并传入文件路径
        5. 等待上传完成
        """
        self.logger.info(f"正在定位项目节点: {version}")
        
        # 1. 查找并点击任务
        # 这里复用之前 filter_and_click_task 的部分逻辑或简单的文本选择器
        task_selector = f"text='{version}'"
        try:
            self.page.wait_for_selector(task_selector, timeout=10000)
            self.page.click(task_selector)
            self.page.wait_for_load_state("networkidle")
            
            # 2. 切换到“附件”或“文件”标签 (假设选择器为 text="附件")
            # 根据实际 Teambition 结构调整
            attachment_tab = self.page.locator("text='附件'")
            if attachment_tab.count() > 0:
                attachment_tab.first.click()
                self.page.wait_for_timeout(1000)
                
            # 3. 点击上传按钮，Playwright 提供了非常方便的 set_input_files 拦截文件选择器
            # 我们需要找到 input[type='file'] 元素
            file_input = self.page.locator("input[type='file']")
            if file_input.count() > 0:
                self.logger.info(f"开始上传 {len(file_paths)} 个文件...")
                file_input.set_input_files(file_paths)
                
                # 4. 验证上传成功 (例如等待出现某个成功的 toast 或文件列表新增)
                # 简单延时等待上传进度条跑完
                self.page.wait_for_timeout(3000 + 1000 * len(file_paths))
                return True
            else:
                self.logger.error("未找到上传文件的 input 节点")
                return False
                
        except Exception as e:
            self.logger.error(f"定位任务节点或上传失败: {e}")
            return False

    def find_and_click_task_for_upload(self, project_version, keyword="概要设计", exclude_keyword=None):
        """
        在任务列表中寻找匹配指定版本号并且标题中包含特定关键字(如'概要设计')的任务，并点击进入。
        支持传入排除关键字 (exclude_keyword)
        """
        self.logger.info(f"尝试定位任务: 版本号 '{project_version}', 包含 '{keyword}', 排除 '{exclude_keyword}'")
        try:
            # 操作前关闭可能存在的系统通知弹窗
            self._dismiss_notification_modal()

            # 1. 获取所有的 subject_cFkCV 元素
            self.page.wait_for_selector(".subject_cFkCV", state="visible", timeout=15000)
            subjects = self.page.locator(".subject_cFkCV")
            count = subjects.count()
            self.logger.info(f"当前页面共扫描到 {count} 个 .subject_cFkCV 节点")
            
            for i in range(count):
                elem = subjects.nth(i)
                title_text = elem.inner_text().strip()
                
                # 2. 同时匹配项目版本号和关键字，且不包含排除关键字
                if project_version in title_text and keyword in title_text:
                    if exclude_keyword and exclude_keyword in title_text:
                        continue
                        
                    self.logger.info(f"✅ 找到目标节点: [{title_text}]")
                    # 滚动到该元素并点击
                    elem.scroll_into_view_if_needed()
                    elem.click(force=True)
                    
                    # 等待右侧详情面板或新页面打开
                    self.page.wait_for_timeout(2000)
                    return True
                    
            self.logger.warning(f"遍历完所有节点，未找到匹配项。")
            return False
            
        except Exception as e:
            self.logger.error(f"定位上传节点时出错: {e}")
            self._take_screenshot("error_find_click_task_for_upload")
            return False

    def perform_upload_and_hash_flow(self, file_paths: list, project_version: str, target_folder_name: str, actual_hours: str = "", reviewer_name: str = "", progress_callback=None):
        """
        在任务详情页中执行上传文件的全套交互流程，并计算填入哈希值与工时。
        """
        import os
        import time
        import hashlib
        
        # 定义内部进度汇报辅助函数 (单次流程假设 12 个关键步)
        def report_step(step_num):
            if progress_callback:
                progress_callback(step_num, 12)

        def calculate_file_hash(file_path):
            """计算文件的MD5哈希值"""
            hasher = hashlib.md5()
            with open(file_path, "rb") as f:
                # 4 KB 会让大文件产生大量 Python 循环；1 MB 缓冲区不改变
                # MD5 结果，但能显著减少本地哈希计算开销。
                for byte_block in iter(lambda: f.read(1024 * 1024), b""):
                    hasher.update(byte_block)
            return hasher.hexdigest().upper()

        # 确定填入工时：概要设计流程固定 0.2，软件编码流程使用传入的 actual_hours
        target_hours = "0.2" if target_folder_name == "软件需求分析（概要设计）" else actual_hours
        
        self.logger.info(f"开始执行上传及哈希填写流程: 目标目录 '{target_folder_name}' (文件数: {len(file_paths)}, 工时: {target_hours})")
        try:
            # 1. 查找并点击 "文件上传后状态请从“进行中”切换为“评审中”"
            report_step(1)
            self.logger.info("步骤1: 查找点击 '文件上传后状态请从“进行中”切换为“评审中”'")
            # ...
            step1_selector = "text=文件上传后状态请从“进行中”切换为“评审中”"
            self.page.wait_for_selector(step1_selector, state="visible", timeout=10000)
            self.page.locator(step1_selector).first.click()
            
            # 2. 查找并点击 "从文件库选择"
            report_step(2)
            self.logger.info("步骤2: 查找点击 '从文件库选择'")
            step2_btn = self.page.get_by_text("从文件库选择").nth(1)
            step2_btn.wait_for(state="visible", timeout=10000)
            step2_btn.scroll_into_view_if_needed()
            step2_btn.click(force=True)
            
            # 3. 遍历文件列表并匹配项目版本号
            report_step(3)
            self.logger.info("步骤3: 遍历文件列表并匹配")
            file_name_selector = ".file-name__vGWn__detail"
            self.page.wait_for_selector(file_name_selector, state="visible", timeout=10000)
            
            file_elements = self.page.locator(file_name_selector)
            file_count = file_elements.count()
            
            target_file_element = None
            for i in range(file_count):
                elem = file_elements.nth(i)
                raw_text = elem.inner_text().strip()
                if "（PCB" not in raw_text: continue
                temp_text = raw_text.split("（PCB")[0].strip()
                if temp_text.startswith("（PLM）"): temp_text = temp_text[5:].strip()
                if project_version == temp_text and len(project_version) == len(temp_text):
                    target_file_element = elem
                    break
                    
            if not target_file_element:
                raise Exception(f"❌ 未找到匹配的文件库目录: {project_version}")
                
            target_file_element.click()
            
            # 4. 点击 目标文件夹 (如 "软件需求分析（概要设计）" 或 "软件编码&调试")
            report_step(4)
            self.logger.info(f"步骤4: 点击 '{target_folder_name}'")
            # 使用模糊匹配类名以应对动态后缀 (如 folder-container__bK0q__detail)
            container_selector = 'div[class*="folder-container"]'
            
            try:
                # 等待容器出现
                self.page.wait_for_selector(container_selector, state="visible", timeout=10000)
                # 确保页面上至少有两个这样的容器（根据用户反馈，目标在第二个）
                self.page.wait_for_function(
                    f"() => document.querySelectorAll('{container_selector}').length >= 2",
                    timeout=10000
                )
                
                # 定位到第二个容器
                second_container = self.page.locator(container_selector).nth(1)
                self.logger.info("已定位到第二个文件夹容器")
                
                # 在第二个容器内精准查找文本
                target_node = second_container.get_by_text(target_folder_name, exact=True)
                
                # 滚动后直接点击；Playwright 会等待元素可操作，无需固定停顿。
                target_node.scroll_into_view_if_needed()
                target_node.click(force=True)
                self.logger.info(f"✅ 已点击第二个容器中的 '{target_folder_name}'")
                
            except Exception as e:
                self.logger.warning(f"通过容器定位失败: {e}，尝试使用备选方案...")
                self._take_screenshot(f"warn_step4_container_fallback")
                # 备选方案：直接在全局查找所有的该文本，点击第二个（如果存在）或第一个
                all_targets = self.page.get_by_text(target_folder_name, exact=True)
                if all_targets.count() >= 2:
                    all_targets.nth(1).click(force=True)
                    self.logger.info(f"✅ 已点击全局找到的第二个 '{target_folder_name}'")
                elif all_targets.count() == 1:
                    all_targets.first.click(force=True)
                    self.logger.info(f"✅ 已点击全局找到的唯一 '{target_folder_name}'")
                else:
                    raise Exception(f"页面上未找到 '{target_folder_name}' 文本")
                
            # 5. 点击加号图标 (上传按钮)
            report_step(5)
            self.logger.info("步骤5: 点击加号图标")
            self.page.locator("button[name='plus-o-fill']").first.click()
            
            # 6. 点击 "上传文件" 并执行上传
            report_step(6)
            self.logger.info("步骤6: 点击 '上传文件'")
            with self.page.expect_file_chooser() as fc_info:
                self.page.get_by_text("上传文件").first.click()
            file_chooser = fc_info.value
            file_chooser.set_files(file_paths)
            
            # 7. 等待并点击确认按钮
            report_step(7)
            self.logger.info(f"步骤7: 等待上传完成并点击 '确定({len(file_paths)})'")
            # 1. 使用 dialog 角色定位确认按钮，参考用户 xpath: //div[@role='dialog']//button[.//span[contains(text(), '确定')]]
            confirm_btn_dialog = self.page.get_by_role("dialog").get_by_role("button").filter(has_text="确定")
            
            # 2. 等待按钮内文本出现括号内的文件数
            target_btn_text = f"({len(file_paths)})"
            self.logger.info(f"等待按钮状态变为 '{target_btn_text}'...")
            try:
                self.page.wait_for_function(
                    """(countStr) => {
                        const btns = Array.from(document.querySelectorAll('div[role="dialog"] button'));
                        const target = btns.find(b => b.innerText.includes('确定') && b.innerText.includes(countStr));
                        return !!target;
                    }""",
                    arg=target_btn_text,
                    timeout=60000
                )
                self.logger.info(f"✅ 检测到 '{target_btn_text}'，上传已就绪")
                
                # 3. 点击确认按钮
                confirm_btn_dialog.first.click(force=True)
                self.logger.info(f"✅ 已点击 '确定{target_btn_text}' 按钮")
                
                # 4. 上传弹窗关闭表示 Teambition 已接受本次上传。旧逻辑依赖
                # 页面层级很深的 XPath；页面改版后会白等 15 秒再固定等待。
                self.logger.info("步骤7.5: 等待上传确认弹窗关闭...")
                try:
                    confirm_btn_dialog.first.wait_for(
                        state="hidden",
                        timeout=15000,
                    )
                    self.logger.info("✅ 上传确认弹窗已关闭，继续后续步骤")
                except Exception:
                    self.logger.warning(
                        "上传确认弹窗未按预期关闭，将继续通过后续字段状态校验"
                    )
                    
            except Exception as e:
                self.logger.error(f"等待确认按钮或文件渲染失败: {e}")
                self._take_screenshot("error_step7_upload_confirm")
                # 兜底方案
                fallback_btn = self.page.get_by_text(f"确定({len(file_paths)})").first
                if fallback_btn.count() > 0:
                    fallback_btn.click(force=True)
                    self.page.wait_for_timeout(3000)
                else:
                    raise e
            
            # 8. 填写哈希值
            report_step(8)
            self.logger.info("步骤8: 计算并填写哈希值")
            
            hash_lines = []
            for file_path in file_paths:
                f_name = os.path.basename(file_path)
                f_hash = calculate_file_hash(file_path)
                f_size = os.path.getsize(file_path)
                f_ctime = os.path.getctime(file_path)
                f_ctime_str = time.strftime("%Y年%m月%d日 %H:%M:%S", time.localtime(f_ctime))
                
                hash_lines.append(f"{f_name}")
                hash_lines.append(f"文件大小： {f_size} 字节")
                hash_lines.append(f"创建日期： {f_ctime_str}")
                hash_lines.append(f"哈希值(MD5)： {f_hash}")
                hash_lines.append("-" * 20) # 分隔符

            hash_text = "\n".join(hash_lines)

            # 8.1 填入哈希值到 PLM编号 区域
            # 优先找“待添加”且类名匹配的区域
            hash_area_selector = '.rtf-field-wrapper__J7Kg__detail.previewable:has-text("待添加")'
            try:
                hash_area = self.page.locator(hash_area_selector).first
                hash_area.wait_for(state="visible", timeout=5000)
                hash_area.click()
            except:
                self.logger.warning("未直接找到'待添加'区域，尝试通过'PLM编号'文本定位...")
                # 兜底：找包含 PLM编号 的行，点它右边的值区域
                plm_row = self.page.locator("div:has(div:text('PLM编号'))").first
                hash_area = plm_row.locator("div").nth(1) # 假设第二列是输入区
                hash_area.click()

            self.page.wait_for_timeout(500) # 减少等待时间
            self.page.keyboard.type(hash_text)
            self.page.keyboard.press("Enter")
            self.page.wait_for_timeout(300) # 减少等待时间

            # 9. 保存哈希值
            report_step(9)
            self.logger.info("步骤9: 点击保存按钮并等待同步")
            save_btn_xpath = '//*[@id="detail-scrollable"]/div/div[4]/div[1]/div[13]/div[2]/div/div/div/div[2]/button[2]'
            try:
                # 显式等待保存按钮出现，但降低超时时间
                save_btn = self.page.locator(f"xpath={save_btn_xpath}")
                
                # 显式等待按钮变为可见（最多等3秒，不等死）
                try:
                    save_btn.wait_for(state="visible", timeout=3000)
                except:
                    pass

                # 检查按钮是否存在且可见
                if save_btn.count() > 0:
                    save_btn.scroll_into_view_if_needed()
                    self.page.wait_for_timeout(200)
                    save_btn.click(force=True, timeout=3000)
                    self.logger.info("✅ 已点击保存按钮")
                else:
                    # 备选方案：尝试找文本为“保存”的按钮
                    fallback_save = self.page.get_by_role("button", name="保存").first
                    if fallback_save.count() > 0:
                        fallback_save.click(force=True, timeout=2000)
                        self.logger.info("✅ 已通过备选方案点击 '保存' 按钮")
                    else:
                        self.logger.info("ℹ️ 未发现保存按钮，可能已自动保存或无需手动点击")
                
                # 点击完保存后强制等待 2 秒，确保保存成功不被后续跳转打断
                self.logger.info("等待 2 秒以确保保存动作完成...")
                time.sleep(2)
                
            except Exception as e:
                self.logger.warning(f"❌ 点击保存按钮跳过或失败: {e}")

            # 10. 工时填写前检查并切换审核人；概要设计和软件编码流程都会执行。
            report_step(10)
            self.logger.info(f"步骤10: 检查审核人是否为 '{reviewer_name}'")
            self.ensure_reviewer(reviewer_name)

            # 11. 填写实际工时 (参考用户 Step 12)
            report_step(11)
            self.logger.info("步骤11: 填入详细工时记录")
            work_hours_started = time.monotonic()
            try:
                # 11.1 点击工时按钮
                work_hours_btn_xpath = '//*[@id="detail-scrollable"]/div/div[5]/div/div[1]/div[2]/div'
                work_hours_btn = self.page.locator(f"xpath={work_hours_btn_xpath}")
                work_hours_btn.wait_for(state="visible", timeout=5000)
                work_hours_btn.scroll_into_view_if_needed()
                work_hours_btn.click(force=True)
                self.logger.info("✅ 已点击工时按钮")
                
                # 11.2 检查工时状态
                # 这里是用户强调的重点：在点击工时后，准备点击待添加时再判断
                status_span_xpath = '//*[@id="detail-scrollable"]/div/div[5]/div/div[2]/div[2]/div[1]/div[3]/div[2]/div/div/div/div/span'
                status_elem = self.page.locator(f"xpath={status_span_xpath}").first
                
                # 等待工时条目出现，比强制延时更智能
                try:
                    status_elem.wait_for(state="visible", timeout=3000)
                except:
                    pass
                
                if status_elem.count() == 0:
                    self.logger.info("ℹ️ 未发现工时条目（找不到 status_span），判断为已填过工时，跳过")
                else:
                    status_text = status_elem.inner_text().strip()
                    if "待添加" not in status_text:
                        self.logger.info(f"ℹ️ 工时状态为 '{status_text}'，非 '待添加'，判断为已填过工时，跳过")
                    else:
                        # 如果是"待添加"，则继续点击该元素
                        status_elem.click(force=True)
                        self.logger.info("✅ 已点击添加实际工时")
                        
                        # 11.3 切换 iframe 并填入工时
                        self.logger.info("正在等待并切换至工时填写 iframe...")
                        iframe_locator = self.page.frame_locator("iframe[src*='work-time-client/add/actual']")
                        
                        # 11.4 填入工时数值 (使用在函数开头计算好的 target_hours)
                        fill_hours = target_hours if target_hours else "0.5"
                        input_xpath = '/html/body/div[3]/div/div/div/div[1]/div[2]/div/form/div[1]/div[3]/div[2]/input'
                        input_elem = iframe_locator.locator(f"xpath={input_xpath}")
                        input_elem.wait_for(state="visible", timeout=10000)
                        input_elem.fill(fill_hours)
                        self.logger.info(f"✅ 已在 iframe 中填入工时: {fill_hours}")
                        
                        # 11.5 填入备注
                        remark_xpath = '/html/body/div[3]/div/div/div/div[1]/div[2]/div/form/div[1]/div[5]/textarea'
                        remark_elem = iframe_locator.locator(f"xpath={remark_xpath}")
                        remark_elem.wait_for(state="visible", timeout=10000)
                        remark_elem.fill("已完成")
                        self.logger.info("✅ 已在 iframe 中填入备注: 已完成")
                        
                        # 11.6 点击确认按钮
                        confirm_btn_xpath = '/html/body/div[3]/div/div/div/div[1]/div[2]/div/form/div[2]/button/span'
                        iframe_locator.locator(f"xpath={confirm_btn_xpath}").click()
                        self.logger.info("✅ 已点击工时确认按钮")
                        
                        # 等实际工时弹窗关闭；页面响应快时立即继续，网络慢时
                        # 仍保留足够上限，避免固定等待不足或无谓空等。
                        self.page.locator(
                            "iframe[src*='work-time-client/add/actual']"
                        ).first.wait_for(state="hidden", timeout=10000)
                        
            except Exception as e:
                self.logger.warning(f"⚠️ 填写详细工时记录流程结束 (可能已填或结构有变): {e}")
                self._take_screenshot("error_step11_work_hours")
            finally:
                self.logger.info(
                    f"步骤11实际耗时: {time.monotonic() - work_hours_started:.2f} 秒"
                )

            report_step(12)
            self.logger.info("✅ 上传及哈希/工时填写流程全部完成")
            return True
            
        except Exception as e:
            self.logger.error(f"上传及哈希流程失败: {e}")
            self._take_screenshot("error_upload_hash_flow")
            return False

    def perform_upload_flow(self, file_paths: list, project_version: str):
        """
        在任务详情页中执行上传文件的全套交互流程。
        基于用户提供的 Selenium 参考代码用 Playwright 重构。
        """
        self.logger.info("开始执行上传交互流程...")
        try:
            # 1. 查找并点击 "文件上传后状态请从“进行中”切换为“评审中”"
            self.logger.info("步骤1: 查找点击 '文件上传后状态请从“进行中”切换为“评审中”'")
            step1_selector = "text=文件上传后状态请从“进行中”切换为“评审中”"
            self.page.wait_for_selector(step1_selector, state="visible", timeout=10000)
            self.page.locator(step1_selector).first.click()
            
            # 2. 查找并点击 "从文件库选择"
            self.logger.info("步骤2: 查找点击 '从文件库选择'")
            # 根据 Playwright 录制工具生成的最新代码
            # 直接使用 get_by_text 并且取第 2 个匹配项（.nth(1)）
            try:
                # 给一点等待时间让弹窗完全渲染
                self.page.wait_for_timeout(1000)
                step2_btn = self.page.get_by_text("从文件库选择").nth(1)
                step2_btn.scroll_into_view_if_needed()
                step2_btn.click(force=True)
            except Exception as e:
                self.logger.warning(f"⚠️ 步骤2 get_by_text.nth(1) 点击失败，尝试回退定位: {e}")
                # 兜底方案：如果页面上其实只有一个，就尝试点击第一个
                self.page.get_by_text("从文件库选择").first.click(force=True)
            
            # 3. 遍历文件列表并匹配项目版本号
            self.logger.info("步骤3: 遍历文件列表并匹配")
            # 替换为最新的 class 定位
            file_name_selector = ".file-name__vGWn__detail"
            self.page.wait_for_selector(file_name_selector, state="visible", timeout=10000)
            
            file_elements = self.page.locator(file_name_selector)
            file_count = file_elements.count()
            self.logger.info(f"找到 {file_count} 个文件候选项")
            
            target_file_element = None
            for i in range(file_count):
                elem = file_elements.nth(i)
                raw_text = elem.inner_text().strip()
                
                # 过滤掉没有“（PCB”的元素
                if "（PCB" not in raw_text:
                    continue
                
                # 提取 Temp_text: 从开始到 "（PCB" 前
                temp_text = raw_text.split("（PCB")[0].strip()
                    
                if temp_text.startswith("（PLM）"):
                    temp_text = temp_text[5:].strip()
                    
                # 匹配项目版本号并且进行长度对比 (保证完全一致)
                if project_version == temp_text and len(project_version) == len(temp_text):
                    self.logger.info(f"[OK] 匹配成功! Temp_text='{temp_text}' 包含在 text='{raw_text}' 中")
                    target_file_element = elem
                    break
                    
            if not target_file_element:
                raise Exception(f"❌ 未找到匹配的文件。目标版本号='{project_version}'")
                
            # 滚动并点击匹配的文件
            target_file_element.scroll_into_view_if_needed()
            self.page.wait_for_timeout(500)
            target_file_element.click()
            self.logger.info(f"✅ 已选择文件库目录")
            
            # 4. 点击 "软件需求分析（概要设计）"
            self.logger.info("步骤4: 点击 '软件需求分析（概要设计）'")
            try:
                # 按照用户要求，使用 dialog 角色结合精确文本匹配进行点击
                target_node = self.page.get_by_role("dialog").get_by_text("软件需求分析（概要设计）", exact=True).first
                target_node.wait_for(state="visible", timeout=10000)
                target_node.scroll_into_view_if_needed()
                self.page.wait_for_timeout(500)
                # 使用 force=True 强制点击，防止被其它元素遮挡
                target_node.click(force=True)
                self.logger.info("✅ 已点击 '软件需求分析（概要设计）'")
            except Exception as e:
                self.logger.warning(f"通过 dialog 角色定位失败，尝试全局模糊查找兜底: {e}")
                # 兜底：直接在全局页面里强找文本
                fallback_node = self.page.get_by_text("软件需求分析（概要设计）", exact=True).first
                if fallback_node.count() > 0:
                    fallback_node.click(force=True)
                    self.logger.info("✅ 已通过全局兜底点击 '软件需求分析（概要设计）'")
                else:
                    raise Exception("彻底未找到 '软件需求分析（概要设计）' 节点")
                
            # 5. 点击加号图标 (上传按钮)
            self.logger.info("步骤5: 点击加号图标")
            # 结合录制代码
            step5_btn = self.page.locator("button[name='plus-o-fill']").first
            step5_btn.scroll_into_view_if_needed()
            self.page.wait_for_timeout(500)
            step5_btn.click()
            
            # 6. 点击 "上传文件" 并通过 Playwright 拦截文件上传
            self.logger.info("步骤6 & 7: 点击 '上传文件' 并执行上传")
            step6_btn = self.page.get_by_text("上传文件").first
            
            # Playwright 魔法：拦截即将弹出的文件选择器
            with self.page.expect_file_chooser() as fc_info:
                step6_btn.click()
            file_chooser = fc_info.value
            
            # 传入本地文件路径列表
            self.logger.info(f"准备上传 {len(file_paths)} 个文件...")
            file_chooser.set_files(file_paths)
            
            # 等待上传完成（这里用一个通用的等待，实际可以检查进度条消失或出现成功提示）
            self.page.wait_for_timeout(5000)
            self.logger.info("✅ 文件上传流程执行完毕")
            return True
            
        except Exception as e:
            self.logger.error(f"上传交互流程失败: {e}")
            self._take_screenshot("error_upload_flow")
            return False

    def _current_task_status_text(self, selector):
        """重新定位并读取状态，避免 SPA 重渲染后复用失效 locator。"""
        locator = self.page.locator(selector).first
        locator.wait_for(state="visible", timeout=5000)
        return locator.inner_text().strip()

    def _wait_task_status_stable(
        self, selector, expected_status="进行中", stable_ms=3000, timeout_ms=12000
    ):
        """只有状态连续保持 stable_ms 才确认成功，短暂切换后回滚不算成功。"""
        deadline = time.monotonic() + timeout_ms / 1000
        stable_since = None
        last_text = ""
        while time.monotonic() < deadline:
            try:
                last_text = self._current_task_status_text(selector)
            except Exception:
                stable_since = None
                self.page.wait_for_timeout(250)
                continue

            if expected_status in last_text:
                if stable_since is None:
                    stable_since = time.monotonic()
                if (time.monotonic() - stable_since) * 1000 >= stable_ms:
                    return True
            else:
                stable_since = None
            self.page.wait_for_timeout(250)

        self.logger.warning(
            f"状态未能连续稳定为“{expected_status}”，最后读取到: '{last_text}'"
        )
        return False

    def check_and_switch_task_status(self, max_attempts=3):
        """
        检查并切换任务状态到“进行中”。
        根据用户最新提供的 DOM 结构：
        1. 找到状态按钮并判断文本。
        2. 如果是“待启动”，点击它。
        3. 在下拉菜单中点击包含“进行中”的选项。
        """
        self.logger.info("Checking task status with stable verification...")
        status_btn_selector = (
            "[class*='status-checkbox-taskflow'][class*='detail'], "
            "[class*='status-tag-1'][class*='detail']"
        )
        dropdown_item_selector = ".next-menu-item:has-text('进行中')"
        last_error = None

        for attempt in range(1, max_attempts + 1):
            try:
                self.page.wait_for_selector(
                    status_btn_selector, state="visible", timeout=10000
                )
                status_text = self._current_task_status_text(status_btn_selector)
                self.logger.info(
                    f"第 {attempt}/{max_attempts} 次检查，当前任务状态: {status_text}"
                )

                if "进行中" not in status_text:
                    if "待启动" not in status_text:
                        raise RuntimeError(f"任务状态“{status_text}”不允许切换到“进行中”")
                    self.page.locator(status_btn_selector).first.click()
                    self.page.wait_for_selector(
                        dropdown_item_selector, state="visible", timeout=5000
                    )
                    self.page.locator(dropdown_item_selector).first.click()

                if self._wait_task_status_stable(status_btn_selector):
                    self.logger.info("✅ 任务状态已稳定保持为“进行中”")
                    return True

                last_error = RuntimeError("状态短暂变为“进行中”后发生回滚")
                self.logger.warning(
                    f"第 {attempt} 次状态确认未通过，将重新定位并再次切换"
                )
            except Exception as exc:
                last_error = exc
                self.logger.warning(
                    f"第 {attempt}/{max_attempts} 次状态切换失败: {type(exc).__name__}: {exc}"
                )

            if attempt < max_attempts:
                self.page.wait_for_timeout(750)

        self._take_screenshot("error_switch_task_status")
        raise RuntimeError(
            f"任务状态在 {max_attempts} 次尝试后仍未稳定切换为“进行中”: {last_error}"
        )

    def navigate_to_project_files(self):
        """
        在任务详情页点击“前往项目：”，然后点击“文件”
        """
        self.logger.info("Navigating to project files...")
        
        # 1. 点击“前往项目：”——这会触发一次完整的页面导航
        goto_project_selector = f"{self.SELECTORS['url_handler']}:has-text('前往项目：')"
        
        # 记录点击前的 URL，用于判断导航是否真正发生
        url_before = self.page.url
        self.click_element(goto_project_selector, "前往项目：链接")
        
        # 智能等待：确保页面 URL 确实发生了变化（最多等15秒）
        try:
            self.page.wait_for_function(
                f"() => window.location.href !== '{url_before}'",
                timeout=15000
            )
            self.logger.info(f"✅ 页面已跳转: {self.page.url}")
        except Exception:
            self.logger.warning("页面 URL 未变化，可能是 SPA 内部路由切换，尝试继续...")
        
        # 等待 SPA 渲染完成
        try:
            self.page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        
        # 2. 点击“文件”标签。页面可能同时保留隐藏的旧导航 DOM，
        # 所以不能只用 page.click(单一选择器)，需要逐个找可见候选项。
        self._click_project_file_tab()
        
        # 等待文件列表开始加载（确保 DOM 更新而不是仅等网络空闲）
        try:
            self.page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        # 额外等待文件列表元素出现，作为页面就绪的真实标志
        try:
            self.page.wait_for_selector(self.SELECTORS["elastic_title"], timeout=15000)
            self.logger.info("✅ 文件列表已加载完成")
        except Exception:
            self.logger.warning("文件列表未在预期时间内加载，尝试继续...")
        
        self.logger.info("Successfully navigated to project files area.")

    def _click_project_file_tab(self, timeout_ms=15000):
        """用多级选择器定位并点击项目的“文件”页签。

        优先使用截图 DOM 中稳定的 data-app="works"，其次使用
        data-title="文件"，最后才回退到可见文本和旧 class。所有候选项
        都会逐个检查可见性，避免隐藏的重复节点导致等待卡住或严格
        模式的多元素错误。
        """
        self.logger.info("等待并查找项目‘文件’页签...")
        self._dismiss_notification_modal()

        project_nav = self.page.locator("nav.project-navigation")
        candidates = [
            (
                "项目导航 data-app=works",
                project_nav.locator(self.SELECTORS["project_file_tab"]),
            ),
            (
                "全局 data-app=works",
                self.page.locator(self.SELECTORS["project_file_tab"]),
            ),
            (
                "项目导航 data-title=文件",
                project_nav.locator(self.SELECTORS["project_file_tab_title"]),
            ),
            (
                "works 页签内的 data-title=文件",
                self.page.locator(
                    f"{self.SELECTORS['project_file_tab']} "
                    f"{self.SELECTORS['project_file_tab_title']}"
                ),
            ),
            (
                "项目导航精确文本=文件",
                project_nav.get_by_text("文件", exact=True),
            ),
            (
                "旧 class + 文本",
                self.page.locator(
                    f"{self.SELECTORS['project_file_tab_legacy']}:has-text('文件')"
                ),
            ),
            (
                "全局精确文本=文件",
                self.page.get_by_text("文件", exact=True),
            ),
        ]

        deadline = time.monotonic() + timeout_ms / 1000
        click_errors = []

        while time.monotonic() < deadline:
            found_visible_candidate = False

            for description, locator in candidates:
                try:
                    count = locator.count()
                except Exception as e:
                    click_errors.append(f"{description}: 计数失败 ({e})")
                    continue

                for index in range(count):
                    item = locator.nth(index)
                    try:
                        if not item.is_visible():
                            continue
                        found_visible_candidate = True
                        self.logger.info(
                            f"尝试点击‘文件’页签: {description} "
                            f"(第 {index + 1}/{count} 个匹配项)"
                        )
                        item.scroll_into_view_if_needed(timeout=2000)
                        item.click(timeout=3000)
                        self.logger.info(f"✅ 已点击‘文件’页签，定位方式: {description}")
                        return
                    except Exception as e:
                        click_errors.append(
                            f"{description}[第 {index + 1} 个]: {type(e).__name__}: {e}"
                        )

            # 已经找到可见节点但普通点击都失败，尝试点击其可点击父节点。
            if found_visible_candidate:
                try:
                    clicked = self.page.evaluate(
                        """
                        () => {
                            const nodes = Array.from(document.querySelectorAll('[data-app="works"]'));
                            const target = nodes.find((node) => {
                                const style = window.getComputedStyle(node);
                                const rect = node.getBoundingClientRect();
                                return style.display !== 'none' &&
                                       style.visibility !== 'hidden' &&
                                       rect.width > 0 && rect.height > 0;
                            });
                            if (!target) return false;
                            target.click();
                            return true;
                        }
                        """
                    )
                    if clicked:
                        self.logger.info("✅ 已通过可见 data-app=works 父节点完成兜底点击")
                        return
                except Exception as e:
                    click_errors.append(f"JavaScript 兜底点击: {type(e).__name__}: {e}")

            self.page.wait_for_timeout(250)

        error_summary = " | ".join(click_errors[-5:]) if click_errors else "页面中没有可见候选项"
        error_message = (
            f"{timeout_ms / 1000:.0f} 秒内未能点击项目‘文件’页签。"
            f"最近的定位/点击结果: {error_summary}"
        )
        self.logger.error(error_message)
        self._take_screenshot("error_click_project_file_tab")
        raise RuntimeError(error_message)

    def find_and_click_version_folder(self):
        """
        在项目文件列表里查找匹配版本号的文件夹并点击：
        1. 获取所有 class="elastic-title-head"
        2. 处理文本：兼容全角/半角括号，删掉“(PLM)”，截取“(PCB”之前的文本
        3. 全词匹配 self.current_project_version
        """
        if not hasattr(self, 'current_project_version') or not self.current_project_version:
            raise Exception("未找到当前项目版本号，请先执行任务筛选。")

        self.logger.info(f"Searching for folder matching version: {self.current_project_version}")
        
        # 等待列表加载
        try:
            self.page.wait_for_selector(self.SELECTORS["elastic_title"], timeout=20000)
        except Exception as e:
            self.logger.error(f"等待文件列表加载超时: {e}")
            self._take_screenshot("error_version_folder_list_timeout")
            raise
        
        titles = self.page.locator(self.SELECTORS["elastic_title"])
        count = titles.count()
        self.logger.info(f"Found {count} elastic-title-head elements.")

        for i in range(count):
            title_element = titles.nth(i)

            # 完整名称通常保存在标题本身或外层 title-bar 的 data-title/title 中；
            # inner_text 可能因省略号组件拆成 head/tail，只能作为最后兜底。
            original_text = ""
            attribute_sources = [title_element]
            try:
                title_container = title_element.locator(
                    "xpath=ancestor::*[@data-title or @title][1]"
                )
                if title_container.count() > 0:
                    attribute_sources.append(title_container.first)
            except Exception:
                pass

            for source in attribute_sources:
                for attribute in ("data-title", "title"):
                    try:
                        original_text = (source.get_attribute(attribute) or "").strip()
                    except Exception:
                        original_text = ""
                    if original_text:
                        break
                if original_text:
                    break
            if not original_text:
                original_text = title_element.inner_text().strip()

            # NFKC 会把全角括号转为半角；同时合并 DOM 拆分产生的多余空白。
            normalized_text = unicodedata.normalize("NFKC", original_text)
            normalized_text = re.sub(r"\s+", " ", normalized_text).strip()
            pcb_marker = re.search(r"\(\s*PCB\b", normalized_text, re.IGNORECASE)
            if not pcb_marker:
                self.logger.debug(f"跳过非 PCB 文件夹: '{original_text}'")
                continue

            cleaned_text = normalized_text[:pcb_marker.start()].strip()
            cleaned_text = re.sub(
                r"^\(\s*PLM\s*\)\s*", "", cleaned_text, flags=re.IGNORECASE
            ).strip()
            expected_version = unicodedata.normalize(
                "NFKC", str(self.current_project_version)
            ).strip()
            
            self.logger.info(f"Original: '{original_text}' -> Cleaned: '{cleaned_text}'")
            
            # 3. 与 project_version 进行全词匹配（字符及个数）
            if cleaned_text == expected_version:
                self.logger.info(f"✅ Found exact match: '{cleaned_text}'. Clicking...")
                # 保存完整原始文本，供后续提取 PCB 号等信息
                self.current_folder_full_text = original_text
                title_element.click()
                self.page.wait_for_load_state("networkidle")
                return

        self._take_screenshot("error_version_folder_not_found")
        raise Exception(f"未找到与版本号 '{self.current_project_version}' 匹配的文件夹。")

    def enter_demand_materials_folder(self):
        """
        点击 class="list-item-display" 且文本包含"需求资料"的元素，
        并等待文件夹内容实际加载完成。
        """
        self.logger.info("Entering '需求资料' folder...")
        
        # 记录点击前的 elastic_title 数量，用于检测 DOM 变化
        old_titles = self.page.locator(self.SELECTORS["elastic_title"])
        old_count = old_titles.count()
        
        selector = f"{self.SELECTORS['list_item']}:has-text('需求资料')"
        self.click_element(selector, "需求资料文件夹")
        
        # 等待页面内容刷新：旧的 elastic_title 元素消失或内容改变
        # SPA 页面切换文件夹时，旧元素会被移除再加载新元素
        try:
            if old_count > 0:
                # 等待旧的第一个元素被 detach（说明 DOM 已经开始更新）
                old_titles.first.wait_for(state="detached", timeout=10000)
            # 等待新的 elastic_title 出现（需求资料文件夹内的文件列表）
            self.page.wait_for_selector(self.SELECTORS["elastic_title"], timeout=20000)
            self.page.wait_for_load_state("networkidle", timeout=10000)
        except Exception as e:
            self.logger.warning(f"等待需求资料文件夹内容加载时出现异常: {e}")
            # 降级等待：给页面额外时间加载
            self.page.wait_for_timeout(3000)
        
        self.logger.info("Successfully entered '需求资料' folder.")

    def extract_customer_name(self):
        """
        在需求资料文件夹内，通过"规格确认书"文件名提取客户中文名缩写（英文名）
        参考用户提供的逻辑：
        1. 找到所有 class="elastic-title-head"
        2. 找到包含 "规格", "确认书" 或 "规" 且不包含 "回签" 的文件
        3. 从文件名中，以项目版本号前5位为基准向前遍历，直到遇到 '-'，提取出客户名称
        """
        self.logger.info("Starting to extract customer name from spec file...")
        
        # 带重试的等待机制：确保文件列表真正加载完毕
        count = 0
        max_retries = 5
        for attempt in range(max_retries):
            try:
                self.page.wait_for_selector(self.SELECTORS["elastic_title"], timeout=10000)
            except Exception as e:
                if attempt < max_retries - 1:
                    self.logger.warning(f"第 {attempt + 1} 次等待文件列表加载未果，重试中...")
                    self.page.wait_for_timeout(2000)
                    continue
                else:
                    self.logger.error(f"等待需求资料文件列表加载超时: {e}")
                    self._take_screenshot("error_extract_customer_name_timeout")
                    return None
            
            elements = self.page.locator(self.SELECTORS["elastic_title"])
            count = elements.count()
            if count > 0:
                break
            
            # count 为 0 说明 DOM 可能正在刷新中，等一下再试
            if attempt < max_retries - 1:
                self.logger.warning(f"文件列表元素数为 0（第 {attempt + 1} 次），等待 DOM 刷新...")
                self.page.wait_for_timeout(2000)
        
        self.logger.info(f"识别到\u201c需求资料\u201d中的文件: {count}")

        if count == 0:
            self.logger.warning("需求资料文件夹内未找到任何文件，可能页面加载异常。")
            self._take_screenshot("error_demand_folder_empty")
            return None

        if not hasattr(self, 'current_project_version') or not self.current_project_version:
            self.logger.warning("未找到当前项目版本号，无法进行提取。")
            return None

        # 获取版本号前5位字符
        version_prefix = self.current_project_version[:5].strip()
        if not version_prefix:
            self.logger.warning("警告: 版本号前5位为空")
            return None

        found_spec = False
        customer_name = None

        elements = self.page.locator(self.SELECTORS["elastic_title"])
        count = elements.count()
        for i in range(count):
            element = elements.nth(i)
            # Teambition 有时会把可见文本截断，但把完整文件名保存在 title/data-title。
            # 优先读取完整属性，避免日志里只出现“规”等省略后的短文本。
            text = ""
            for attribute in ("title", "data-title"):
                try:
                    text = (element.get_attribute(attribute) or "").strip()
                except Exception:
                    text = ""
                if text:
                    break
            if not text:
                text = element.inner_text().strip()
            
            # 找到规格确认书
            if ("规格" in text or "确认书" in text or "规" in text) and "回签" not in text:
                found_spec = True
                self.logger.info(f"原始文本: {text}")
                
                # 找到版本号在文本中的位置
                version_pos = text.find(version_prefix)
                
                if version_pos != -1:
                    english_name = ''
                    dash_pos = -1
                    
                    # 反向遍历(从version_pos-1开始往前)
                    for j in range(version_pos - 1, -1, -1):
                        current_char = text[j]
                        if current_char == '-':
                            dash_pos = j
                            break
                        english_name = current_char + english_name  # 反向构建字符串
                        
                    if dash_pos != -1:
                        english_name = english_name.strip()
                        self.logger.info(f"提取的客户英文名称: {english_name} (长度: {len(english_name)})")
                        self.logger.info(f"终止于 '-' (位于位置 {dash_pos})")
                        customer_name = english_name
                        self.customer_name = customer_name # 保存到实例变量中
                    else:
                        self.logger.warning("警告: 未找到分隔符'-'")
                else:
                    self.logger.warning(f"警告: 未在文本中找到版本号前缀 '{version_prefix}'")
                
                # 只有真正提取成功才停止。某个规格书命名不含项目号时，
                # 继续检查后续候选文件，而不是过早返回 None。
                if customer_name:
                    break

        if not found_spec:
            self.logger.warning("未找到规格确认书")
            
        return customer_name

    def download_all_files(self):
        """
        在当前目录下逐行悬停并点击下载按钮。

        Teambition 的下载操作区默认隐藏，只有悬停文件行才显示。每次点击
        都必须实际触发 Playwright download 事件才计为成功；DOM 可能在点击后
        重渲染，因此每轮都会重新获取文件行。
        """
        self.logger.info("准备下载所有文件...")
        click_errors = []
        clicked_count = 0

        def click_and_confirm(button, row_number):
            button.wait_for(state="visible", timeout=5000)
            with self.page.expect_download(timeout=15000) as download_info:
                button.click(timeout=5000)
            download = download_info.value
            self.logger.info(
                f"✅ 第 {row_number} 行已触发下载: {download.suggested_filename}"
            )

        try:
            rows = self.page.locator(self.SELECTORS["download_row"])
            row_count = rows.count()

            if row_count > 0:
                self.logger.info(f"发现 {row_count} 个文件行，开始逐行悬停并下载...")
                for index in range(row_count):
                    try:
                        # 点击下载可能触发局部重渲染，不能复用旧 row locator。
                        current_rows = self.page.locator(self.SELECTORS["download_row"])
                        if index >= current_rows.count():
                            click_errors.append(f"第 {index + 1} 行在重渲染后已不存在")
                            continue

                        row = current_rows.nth(index)
                        row.scroll_into_view_if_needed(timeout=3000)
                        row.hover(timeout=5000)
                        self.logger.info(f"已悬停第 {index + 1} 个文件行")

                        buttons = row.locator(self.SELECTORS["download_btn"])
                        if buttons.count() == 0:
                            click_errors.append(f"第 {index + 1} 行没有下载按钮节点")
                            continue

                        click_and_confirm(buttons.first, index + 1)
                        clicked_count += 1
                        self.page.wait_for_timeout(500)
                    except Exception as e:
                        message = f"第 {index + 1} 行下载失败: {type(e).__name__}: {e}"
                        click_errors.append(message)
                        self.logger.warning(message)
            else:
                # 兼容旧版文件列表 DOM：没有 library-list-work 行时回退到全局按钮。
                download_btns = self.page.locator(self.SELECTORS["download_btn"])
                count = download_btns.count()
                self.logger.info(f"未识别到新版文件行，发现 {count} 个旧版下载按钮")
                for index in range(count):
                    try:
                        button = self.page.locator(self.SELECTORS["download_btn"]).nth(index)
                        click_and_confirm(button, index + 1)
                        clicked_count += 1
                        self.page.wait_for_timeout(500)
                    except Exception as e:
                        message = f"第 {index + 1} 个旧版下载按钮失败: {type(e).__name__}: {e}"
                        click_errors.append(message)
                        self.logger.warning(message)

            if clicked_count == 0:
                details = " | ".join(click_errors[-3:]) if click_errors else "页面中没有下载按钮"
                self.logger.warning(f"未能触发任何文件下载。最近结果: {details}")
                self._take_screenshot("error_download_no_event")

            return clicked_count
        except Exception as e:
            self.logger.error(f"点击下载按钮时出错: {e}")
            self._take_screenshot("error_download_all_files")
            return 0

    def find_sibling_element_and_switch_status(self, keywords: list, target_date, project_version: str, excludes: list = None):
        """
        专门用于在下载完成后返回主页时，找到同一个项目的另一个任务元素（元素2）。
        逻辑：
        1. 检查所有 class="middle_D10Q0" 的元素。
        2. 判断文本是否包含“待启动”。
        3. 为了避免相似版本号（如 42018-1.3 和 42018-1.3-A）冲突，对元素的文本再次提取真正的版本号，
           并与传入的 project_version 进行全等比较。
        4. 匹配成功后，点击该元素进入详情页。
        5. 在详情页内调用 check_and_switch_task_status。
        """
        self.logger.info(f"开始寻找版本号为 '{project_version}' 的关联元素(元素2)...")
        
        # 等待元素加载
        self.page.wait_for_selector(self.SELECTORS["middle_container"], timeout=20000)
        items = self.page.locator(self.SELECTORS["middle_container"])
        count = items.count()
        
        for i in range(count):
            item = items.nth(i)
            item_text = item.inner_text()
            
            # 避免版本号相似导致的误判 (核心修复点)
            current_extracted_version = self._extract_version(item_text)
            
            # 全等比较 (Exact Match)
            keyword_matched = not keywords or any(word in item_text for word in keywords)
            excluded = any(word in item_text for word in (excludes or []))
            if current_extracted_version == project_version and keyword_matched and not excluded:
                # “进行中”也必须进入详情做稳定确认，不能只相信列表瞬时文本。
                terminal_statuses = ["已完成", "已验收", "已拒绝", "已暂停"]
                for status_name in terminal_statuses:
                    if status_name in item_text:
                        self.logger.info(
                            f"✅ 关联任务已处于终态“{status_name}”，无需切换。"
                        )
                        return True
                
                self.logger.info(f"\u2705 精准定位到关联任务元素2 (版本号: {current_extracted_version})！准备点击进入...")
                
                # 点击进入关联任务的详情页
                item.click()
                
                # 在详情页内部调用已有的切换状态方法 (内部已经有智能等待元素的逻辑)
                self.check_and_switch_task_status()
                
                # 处理完毕后直接退出
                return True
                                
        self._take_screenshot("error_sibling_element_not_found")
        self.logger.warning(f"未能找到版本号为 '{project_version}' 的关联任务元素2。")
        return False

    def _find_project_workflow_item(self, project_version, include_any, exclude_any=()):
        """按精确版本号和流程标题定位任务，避免同版本的两个流程互相误命中。"""
        self.page.wait_for_selector(self.SELECTORS["middle_container"], timeout=20000)
        items = self.page.locator(self.SELECTORS["middle_container"])
        for index in range(items.count()):
            item = items.nth(index)
            item_text = item.inner_text().strip()
            if self._extract_version(item_text) != project_version:
                continue
            if include_any and not any(keyword in item_text for keyword in include_any):
                continue
            if any(keyword in item_text for keyword in exclude_any):
                continue
            return item, item_text
        return None, ""

    def ensure_project_workflow_statuses(self, task_home_url, project_version):
        """逐一进入概要设计与软件编码任务，稳定切换后回列表再次复核。"""
        workflows = (
            ("概要设计流程", ("概要设计", "软件需求分析"), ()),
            ("软件编码流程", ("软件编码", "编码&调试"), ("概要设计", "软件需求分析")),
        )
        results = {}

        for workflow_name, include_any, exclude_any in workflows:
            last_error = None
            for attempt in range(1, 3):
                try:
                    self.navigate(task_home_url)
                    item, item_text = self._find_project_workflow_item(
                        project_version, include_any, exclude_any
                    )
                    if item is None:
                        raise RuntimeError(
                            f"任务列表未找到版本 {project_version} 的{workflow_name}"
                        )

                    self.logger.info(
                        f"第 {attempt}/2 次处理{workflow_name}，列表状态: {item_text}"
                    )
                    terminal_status = next(
                        (
                            status for status in ("已完成", "已验收", "已拒绝", "已暂停")
                            if status in item_text
                        ),
                        None,
                    )
                    if terminal_status:
                        self.logger.info(
                            f"{workflow_name}已处于终态“{terminal_status}”，不回退状态"
                        )
                        results[workflow_name] = terminal_status
                        break

                    item.click()
                    self.page.wait_for_url(re.compile(r".*/task/.*"), timeout=10000)
                    self.check_and_switch_task_status()

                    # 返回列表再次确认，防止详情页稳定后又被较晚的列表请求覆盖。
                    self.navigate(task_home_url)
                    verify_item, verify_text = self._find_project_workflow_item(
                        project_version, include_any, exclude_any
                    )
                    if verify_item is None or "进行中" not in verify_text:
                        raise RuntimeError(
                            f"详情页切换后列表复核失败，当前显示: {verify_text or '未找到任务'}"
                        )

                    self.logger.info(f"✅ {workflow_name}已在详情页和任务列表双重确认“进行中”")
                    results[workflow_name] = "进行中"
                    break
                except Exception as exc:
                    last_error = exc
                    self.logger.warning(
                        f"{workflow_name}第 {attempt}/2 次确认失败: {type(exc).__name__}: {exc}"
                    )
                    if attempt < 2:
                        self.page.wait_for_timeout(1000)
            else:
                self._take_screenshot(f"error_{workflow_name}_status")
                raise RuntimeError(f"{workflow_name}未能稳定切换为“进行中”: {last_error}")

        return results
