from PySide6.QtCore import QThread, Signal
from playwright.sync_api import sync_playwright
import yaml
import os
import traceback
import logging
import time
import datetime
import re
from pages.task_page import TaskPage

class UploadWorker(QThread):
    status_signal = Signal(str)
    progress_signal = Signal(int, int) # current, total
    item_status_signal = Signal(str, str, str) # path, status(success/failed/uploading), error_msg
    ui_release_signal = Signal()
    finished_signal = Signal()
    error_signal = Signal(str)

    def __init__(self, items=None, actual_hours="", reviewer_name=""):
        super().__init__()
        self.items = items or []
        self.actual_hours = actual_hours
        self.reviewer_name = reviewer_name.strip()
        self.config = self._load_config()
        self.logger = logging.getLogger("TB_Auto")
        self.ui_released = False

    def _log_with_time(self, message):
        """记录带时间戳的日志并发送状态信号"""
        timestamp = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
        log_msg = f"[{timestamp}] {message}"
        self.logger.info(log_msg)
        self.status_signal.emit(message)

    def _load_config(self):
        from config.settings import settings

        return settings.config or {}

    def run(self):
        self._log_with_time("🚀 上传线程启动...")
        playwright = None
        context = None
        browser = None
        try:
            playwright = sync_playwright().start()
            from config.settings import settings

            auth_path = settings.resolve_path(
                self.config.get('paths', {}).get('storage_state', "data/auth.json")
            )

            if os.path.exists(auth_path):
                browser = playwright.chromium.launch(headless=False)
                context = browser.new_context(
                    storage_state=auth_path, 
                    viewport={"width": 1920, "height": 1080}
                )
            else:
                self.error_signal.emit("未找到登录凭证，请先执行登录模式！")
                return

            page = context.new_page()
            task_page = TaskPage(page)
            
            total_items = len(self.items)
            for i, item_path in enumerate(self.items):
                version = "未知版本"
                self.item_status_signal.emit(item_path, "uploading", "")
                self._log_with_time(f"正在处理 ({i+1}/{total_items}): {os.path.basename(item_path)}")
                
                try:
                    # 1. 拖拽校验：必须是名为“输出文件”的文件夹
                    base_name = os.path.basename(item_path)
                    if base_name != "输出文件":
                        raise Exception(f"错误：仅支持拖拽名为“输出文件”的文件夹，当前为“{base_name}”")

                    # 2. 筛选指定文件
                    design_files = [] # 概要设计流程文件
                    coding_file_map = {
                        "SVN路径&软件变更说明": None,
                        "软件调试报告": None,
                        "审查报告": None,
                    }
                    review_report_exts = (".doc", ".docx", ".pdf", ".md", ".xls", ".xlsx")
                    
                    if os.path.isdir(item_path):
                        for root, _, files in os.walk(item_path):
                            for file in files:
                                # 2.1 概要设计流程文件筛选：包含“软件概要设计文档”的 .docx
                                if "软件概要设计文档" in file and file.endswith(".docx") and not design_files:
                                    design_files.append(os.path.join(root, file))
                                
                                file_path = os.path.join(root, file)
                                file_lower = file.lower()

                                # 2.2 软件编码流程文件筛选：只提交 SVN路径&软件变更说明、软件调试报告、审查报告
                                if "SVN路径&软件变更说明" in file and coding_file_map["SVN路径&软件变更说明"] is None:
                                    coding_file_map["SVN路径&软件变更说明"] = file_path

                                if "软件调试报告" in file and coding_file_map["软件调试报告"] is None:
                                    coding_file_map["软件调试报告"] = file_path

                                # 2.3 审查报告：文件名中带有“审查报告”的文档，有则一并提交并计算哈希
                                if (
                                    "审查报告" in file
                                    and file_lower.endswith(review_report_exts)
                                    and coding_file_map["审查报告"] is None
                                ):
                                    coding_file_map["审查报告"] = file_path

                    required_coding_labels = ["SVN路径&软件变更说明", "软件调试报告"]
                    missing_coding_files = [
                        file_label for file_label, file_path in coding_file_map.items()
                        if file_label in required_coding_labels and file_path is None
                    ]
                    if missing_coding_files:
                        missing_text = "、".join(
                            f"“{file_label}”文件"
                            for file_label in missing_coding_files
                        )
                        raise Exception(f"提交前发现输出文件中缺少{missing_text}，请补齐后再提交")

                    if coding_file_map["审查报告"] is None:
                        self._log_with_time("⚠️ 未找到名称包含“审查报告”的文档，本次不作为致命错误，继续提交已匹配文件")

                    coding_files = list(dict.fromkeys(
                        file_path for file_path in coding_file_map.values() if file_path
                    ))
                    if len(coding_files) < len(required_coding_labels):
                        raise Exception(f"软件编码阶段至少应提交 {len(required_coding_labels)} 个必需文件，当前匹配到 {len(coding_files)} 个")
                    
                    if not design_files and not coding_files:
                        raise Exception("在“输出文件”文件夹中未找到任何符合上传条件的文件")
                    
                    # 提取项目版本号
                    # 用户路径示例: D:\project\今日任务\项目2-锂户LH42018-1.3-B\输出文件
                    parent_dir = os.path.dirname(item_path)
                    match = re.search(r'\d{5}-\d\.\d(?:-[A-Z])?', parent_dir)
                    if not match:
                        raise Exception(f"无法从路径 '{item_path}' 中解析出有效的项目版本号")
                        
                    version = match.group()
                    self._log_with_time(f"🔍 成功解析项目版本号: {version}")
                    
                    # 定义通用的任务主页 URL
                    task_home_url = "https://www.teambition.com/organization/6332aedbf2f7a37b02722d7c/task/my"
                    
                    # 存储任务 URL 用于后续人工校验
                    
                    # 定义进度汇报回调
                    total_steps_per_item = 24
                    def update_sub_progress(step_in_phase, total_in_phase, phase_index):
                        current_overall_step = (i * total_steps_per_item) + (phase_index * 12) + step_in_phase
                        total_overall_steps = total_items * total_steps_per_item
                        self.progress_signal.emit(current_overall_step, total_overall_steps)

                    # --- 第一阶段：概要设计流程 ---
                    if design_files:
                        self._log_with_time("📅 [Step 1/2] 开始执行阶段一：概要设计流程")
                        start_time_p1 = time.time()
                        
                        # 1.1 导航到主页
                        self._log_with_time("1.1 正在导航至‘我的任务’页面...")
                        task_page.navigate(task_home_url)
                        
                        # 1.2 点击并进入详情
                        self._log_with_time("1.2 正在定位并点击‘概要设计’任务节点...")
                        node_found = task_page.find_and_click_task_for_upload(version, keyword="概要设计")
                        if not node_found:
                            raise Exception(f"❌ 阶段一失败：未找到版本号为 '{version}' 的概要设计任务节点")
                        
                        # 1.3 确认跳转成功
                        self._log_with_time("1.3 正在确认‘概要设计’详情页加载...")
                        try:
                            task_page.page.wait_for_url(re.compile(r'.*/task/.*'), timeout=8000)
                            self._log_with_time(f"✅ 详情页确认成功: {task_page.page.url}")
                        except:
                            self._log_with_time("⚠️ 警告：URL 未能在预期时间内完全跳转，尝试继续执行后续步骤...")

                        self._log_with_time("1.3.1 正在切换并稳定确认概要设计任务状态...")
                        task_page.check_and_switch_task_status()
                        
                        
                        # 1.4 执行核心自动化流
                        self._log_with_time("1.4 启动‘概要设计’自动化上传与哈希填写...")
                        success = task_page.perform_upload_and_hash_flow(
                            design_files, version, "软件需求分析（概要设计）", 
                            actual_hours=self.actual_hours,
                            reviewer_name=self.reviewer_name,
                            progress_callback=lambda s, t: update_sub_progress(s, t, 0)
                        )
                        
                        if not success:
                            raise Exception("❌ 阶段一：概要设计流程自动化执行失败")
                            
                        end_time_p1 = time.time()
                        self._log_with_time(f"✅ 阶段一：概要设计流程处理完毕 (用时: {end_time_p1 - start_time_p1:.2f}s)")

                    # --- 并发控制：严格确保第一阶段彻底结束后再开始第二阶段 ---
                    # --- 第二阶段：软件编码流程 ---
                    if coding_files:
                        self._log_with_time("📅 [Step 2/2] 开始执行阶段二：软件编码流程")
                        start_time_p2 = time.time()
                        
                        # 2.1 重新导航到主页（确保状态刷新）
                        self._log_with_time("2.1 保留概要设计页面，新开页面导航至'我的任务'...")
                        page = context.new_page()
                        page.goto(task_home_url, wait_until="domcontentloaded")
                        task_page = TaskPage(page)
                        
                        # 2.2 定位节点
                        self._log_with_time(f"2.2 正在定位版本号为 '{version}' 的软件编码任务节点...")
                        subjects = task_page.page.locator(".subject_cFkCV")
                        task_page.page.wait_for_selector(".subject_cFkCV", timeout=15000)
                        
                        coding_node_found = False
                        for idx in range(subjects.count()):
                            elem = subjects.nth(idx)
                            title_text = elem.inner_text().strip()
                            if version in title_text and "概要设计" not in title_text:
                                self._log_with_time(f"✅ 找到软件编码节点: [{title_text}]")
                                elem.scroll_into_view_if_needed()
                                elem.click(force=True)
                                coding_node_found = True
                                break
                        
                        if not coding_node_found:
                            raise Exception(f"❌ 阶段二失败：未找到版本号为 '{version}' 的软件编码任务节点")
                        
                        # 2.3 确认跳转
                        self._log_with_time("2.3 正在确认‘软件编码’详情页加载...")
                        task_page.page.wait_for_timeout(2000)
                        try:
                            task_page.page.wait_for_url(re.compile(r'.*/task/.*'), timeout=8000)
                            self._log_with_time(f"✅ 详情页确认成功: {task_page.page.url}")
                        except:
                            self._log_with_time("⚠️ 警告：URL 未能在预期时间内完全跳转，尝试继续执行后续步骤...")

                        self._log_with_time("2.3.1 正在切换并稳定确认软件编码任务状态...")
                        task_page.check_and_switch_task_status()
                            
                        
                        # 2.4 执行核心流
                        self._log_with_time("2.4 启动‘软件编码’自动化上传与哈希填写...")
                        success = task_page.perform_upload_and_hash_flow(
                            coding_files, version, "软件编码&调试", 
                            actual_hours=self.actual_hours,
                            reviewer_name=self.reviewer_name,
                            progress_callback=lambda s, t: update_sub_progress(s, t, 1)
                        )
                        
                        if not success:
                            raise Exception("❌ 阶段二：软件编码流程自动化执行失败")
                            
                        end_time_p2 = time.time()
                        self._log_with_time(f"✅ 阶段二：软件编码流程处理完毕 (用时: {end_time_p2 - start_time_p2:.2f}s)")

                    # --- 两个阶段都完成，保留页面供用户核对 ---
                    self._log_with_time("📢 所有自动化步骤已完成，当前已保留概要设计和软件编码两个页面供核对。")
                    self._log_with_time("✨ 请在浏览器中手动检查提交内容，确认无误后将任务状态切换为\"审核中\"，然后关闭浏览器。")

                    try:
                        task_page.page.context.storage_state(path=auth_path)
                    except Exception as e:
                        self._log_with_time(f"⚠️ 警告：保存登录态失败: {e}")

                    self.ui_released = True
                    self.ui_release_signal.emit()
                    self._log_with_time("✅ 上传按钮已释放，可开始下一次上传")

                    # 等待用户关闭浏览器
                    while True:
                        try:
                            if not browser.is_connected():
                                break
                            # 检查所有页面是否都已关闭
                            open_pages = [p for p in context.pages if not p.is_closed()]
                            if not open_pages:
                                break
                        except:
                            break
                        time.sleep(1)
                    self._log_with_time("🛑 用户已关闭浏览器。")

                    self.item_status_signal.emit(item_path, "success", "")
                    self._log_with_time(f"✨ 项目 {version} 的全套自动化流程执行完毕")
                    self.progress_signal.emit((i + 1) * total_steps_per_item, total_items * total_steps_per_item)

                except Exception as e:
                    self.item_status_signal.emit(item_path, "failed", str(e))
                    error_msg = f"❌ 上传流程在版本 {version} 处发生错误: {str(e)}"
                    self._log_with_time(error_msg)
                    # 截图保存
                    try:
                        safe_version = re.sub(r"[^A-Za-z0-9_.-]+", "_", version)
                        task_page._take_screenshot(f"error_{safe_version}_{int(time.time())}")
                    except:
                        pass
                    self._log_with_time("⚠️ 已隔离当前项目错误，继续处理下一个上传项目")
                    continue

            self._log_with_time("✨ 所有上传任务圆满结束")
            self.finished_signal.emit()

        except Exception as e:
            self.logger.error(f"❌ 运行中遭遇致命错误: {str(e)}\n{traceback.format_exc()}")
            self.error_signal.emit(str(e))
        finally:
            try:
                if context:
                    context.close()
            except:
                pass
            try:
                if browser:
                    browser.close()
            except:
                pass
            try:
                if playwright:
                    playwright.stop()
            except:
                pass
            self._log_with_time("🛑 浏览器引擎已关闭")
