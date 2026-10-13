

"""
文件功能概述：执行 Teambition 自动化任务的核心工作线程
详细简介：
封装了 Playwright 的浏览器操作，通过 QThread 实现与 GUI 的异步隔离。
依次调度任务页面的元素匹配、状态切换以及文件下载等核心业务逻辑。
作者：余越
开发日期：2026-03-18
"""


from PySide6.QtCore import QThread, Signal
from playwright.sync_api import sync_playwright
import yaml
import os
import traceback
import logging
from pages.task_page import TaskPage
from utils.file_handler import create_project_folder, get_existing_project_versions, open_folder_in_explorer, create_project_subfolders, wait_for_downloads_to_complete, copy_template_files, extract_chinese_name_and_rename
from utils.doc_overview_design import modify_overview_design_doc
from utils.requirement_snapshot import update_debug_report
from utils.playwright_runtime import configure_packaged_browsers, launch_visible_login_browser

class AutoWorker(QThread):
    # 定义信号：用于更新 UI
    log_signal = Signal(str)      # 发送日志文本 (为了兼容性保留，但建议以后直接用 logger)
    status_signal = Signal(str)   # 发送状态栏信息
    finished_signal = Signal(list)# 任务完成，带上统计数据
    error_signal = Signal(str)    # 发生错误

    def __init__(self, target_date=None, save_path=None, task_type="daily_process"):
        super().__init__()
        self.target_date = target_date
        self.save_path = save_path
        self.task_type = task_type
        self.config = self._load_config()
        self.logger = logging.getLogger("TB_Auto")

    def _load_config(self):
        from config.settings import settings

        return settings.config or {}

    def log_and_emit(self, message, level="info"):
        """辅助方法：同步到终端和信号槽"""
        if level == "info":
            self.logger.info(message)
        elif level == "error":
            self.logger.error(message)
        elif level == "warning":
            self.logger.warning(message)
        
        # 信号依然发送原始信息（因为 logger 已经包含了时间戳和级别，避免在 GUI 显示两次时间）
        # 实际上 GuiLogHandler 会自动发送格式化后的信息到 log_viewer
        # 所以我们可以根据需要精简信号发送
        # self.log_signal.emit(message) # 注释掉，避免重复

    @staticmethod
    def _can_prepare_download(customer_name, save_path):
        """客户名称缺失时，只要有保存路径仍应继续创建目录和下载。"""
        return bool(customer_name) or bool(save_path)

    def run(self):
        """线程入口函数，执行自动化逻辑"""
        self.logger.info("🚀 自动化线程启动...")
        
        playwright = None
        context = None
        try:
            configure_packaged_browsers()
            playwright = sync_playwright().start()
            
            # 1. 状态管理：尝试加载 Cookie
            from config.settings import settings

            auth_path = settings.resolve_path(
                self.config.get('paths', {}).get('storage_state', "data/auth.json")
            )

            if os.path.exists(auth_path):
                self.logger.info(f"📖 加载登录状态: {auth_path}")
                # launch_persistent_context 用于加载 storage_state
                
                # 配置浏览器默认下载路径，这需要设置 accept_downloads=True
                browser = launch_visible_login_browser(playwright, self.logger)
                context = browser.new_context(
                    storage_state=auth_path, 
                    viewport={"width": 1920, "height": 1080},
                    accept_downloads=True
                )
            else:
                self.logger.error("⚠️ 未找到登录凭证，请先执行登录模式！")
                self.error_signal.emit("No auth file found")
                if playwright: playwright.stop()
                return

            page = context.new_page()
            
            # 初始化 POM
            task_page = TaskPage(page)
            
            # --- 业务流程 ---
            processed_versions = set()  # 记录当前运行周期内已处理过的版本号，防止异常导致的死循环
            all_today_versions = {}  # 记录今日所有匹配到的项目版本号及其时间信息
            
            # 用于统计本轮任务的所有项目执行情况
            task_stats = []

            while True:
                # 1. 直接打开指定网址
                target_url = "https://www.teambition.com/organization/6332aedbf2f7a37b02722d7c/task/my"
                self.status_signal.emit("正在打开我的任务页面...")
                self.logger.info(f"正在打开: {target_url}")
                task_page.navigate(target_url)
                
                # 检查是否真的登录成功，增加一定的缓冲时间，避免刚加载时 URL 短暂带有 login 导致误判
                page.wait_for_timeout(2000)
                if "login" in page.url and "task" not in page.url:
                    raise Exception("Cookie 已失效或未加载成功，请重新登录")

                # 2. 获取本地已存在的项目版本列表 (用于查重)
                existing_folders = set()
                if self.save_path:
                    existing_folders = get_existing_project_versions(self.save_path)
                    
                # 合并本次运行中已处理的版本号，作为查重依据
                combined_processed = existing_folders.union(processed_versions)
                self.logger.info(f"🔎 本地已存在或已处理 {len(combined_processed)} 个项目，将进行自动查重跳过。")

                # 3. 根据文本和日期过滤任务并点击
                self.status_signal.emit(f"正在匹配任务 (日期: {self.target_date})...")
                # 传入关键词、排除词和已有文件夹列表
                has_new_task, current_matched_versions = task_page.filter_and_click_task(
                    keywords=["低压户储"],
                    excludes=["激活", "变更1-", "变更2-", "软件需求分析", "概要设计"],
                    target_date=self.target_date,
                    existing_folders=combined_processed
                )
                
                all_today_versions.update(current_matched_versions)
                
                if not has_new_task:
                    self.status_signal.emit("当前没有需要下载的新项目任务，或所有任务已处理完毕。")
                    break  # 跳出循环，结束所有任务的处理

                # 将当前正在处理的版本号加入内存记录
                processed_versions.add(task_page.current_project_version)
                
                # 初始化当前项目的统计信息
                current_project_stat = {
                    "version": task_page.current_project_version,
                    "folder": "未创建",
                    "status": "失败",
                    "error": "未知错误"
                }

                try:
                    # 3.5. 状态必须连续稳定为“进行中”后才进入后续页面。
                    self.status_signal.emit("检查并稳定切换任务状态...")
                    task_page.check_and_switch_task_status()

                    # 4. 跳转至项目文件区
                    self.status_signal.emit("正在跳转至项目文件区...")
                    task_page.navigate_to_project_files()

                    # 5. 查找并进入版本文件夹
                    self.status_signal.emit(f"查找版本文件夹: {task_page.current_project_version}...")
                    task_page.find_and_click_version_folder()

                    # 6. 进入需求资料文件夹
                    self.status_signal.emit("进入需求资料文件夹...")
                    task_page.enter_demand_materials_folder()

                    # 7. 提取客户英文名
                    self.status_signal.emit("正在提取客户名称...")
                    customer_name = task_page.extract_customer_name()
                except Exception as project_error:
                    current_project_stat["error"] = str(project_error)
                    task_stats.append(current_project_stat)
                    self.logger.error(
                        f"❌ 项目 {task_page.current_project_version} 处理失败，"
                        f"已隔离该错误并继续下一个项目: {project_error}"
                    )
                    try:
                        task_page._take_screenshot(
                            f"error_project_{task_page.current_project_version}"
                        )
                        task_page.navigate(target_url)
                    except Exception as recovery_error:
                        self.logger.warning(f"恢复到任务主页失败，将在下一轮重新导航: {recovery_error}")
                    continue
                customer_name_available = bool(customer_name)
                if customer_name_available:
                    self.logger.info(f"🎉 成功提取客户名称: {customer_name}")
                else:
                    self.logger.warning(
                        "未能提取到客户名称，将使用项目版本号创建目录并继续下载。"
                    )
                    self.status_signal.emit(
                        "未识别客户名称，将使用项目版本号创建目录并继续下载..."
                    )

                # 客户名称只是目录命名信息，不应成为下载的硬前置条件。
                # 正常 GUI 流程已有保存路径；即使名称为空，create_project_folder
                # 也会安全地使用“项目N-版本号”作为目录名。
                if self._can_prepare_download(customer_name, self.save_path):
                    # 8. 创建本地项目文件夹及子结构
                    if self.save_path:
                        self.status_signal.emit("正在创建本地项目文件夹及子结构...")
                        project_folder = create_project_folder(
                            base_path=self.save_path, 
                            customer_name=customer_name, 
                            project_version=task_page.current_project_version
                        )
                        current_project_stat["folder"] = os.path.basename(project_folder)
                        
                        # 创建标准子文件夹
                        create_project_subfolders(project_folder)
                        self.logger.info(f"📁 成功创建项目主文件夹及子文件夹结构: {project_folder}")
                        
                        # 复制模板文件
                        self.status_signal.emit("正在复制模板文件...")
                        try:
                            copy_template_files(self.save_path, project_folder, task_page.current_project_version)
                            self.logger.info("✅ 模板文件复制完成")
                        except FileNotFoundError as e:
                            # 抛出具体的路径找不到异常，但不中断流程
                            err_msg = str(e)
                            self.logger.error(f"❌ {err_msg}")
                            # 依然发送错误信号让用户在界面上看到提示，但不再 return
                            self.error_signal.emit(err_msg)
                            self.logger.info("⚠️ 模板复制失败，但将继续执行文件下载步骤...")
                            current_project_stat["error"] = "模板文件缺失"
                        
                        # 自动打开基准保存路径 (根据用户要求，不深入项目文件夹)
                        self.logger.info("自动在资源管理器中打开保存路径...")
                        open_folder_in_explorer(self.save_path)
                        
                        # 9. 执行下载操作
                        self.status_signal.emit("正在点击所有下载按钮...")
                        
                        # 配置 Playwright 下载事件的保存逻辑
                        # 我们希望下载的文件都保存到 project_folder 下的 "输入文件" 子文件夹中
                        target_download_dir = os.path.join(project_folder, "输入文件")
                        
                        # 监听下载事件并指定保存路径
                        def handle_download(download):
                            self.logger.info(f"监听到下载任务: {download.suggested_filename}")
                            final_path = os.path.join(target_download_dir, download.suggested_filename)
                            # 注意：download.save_as 是一个异步操作的同步封装，它会阻塞直到文件保存完成
                            # 所以这其实就自带了等待下载完成的功能，但为了双重保险，我们依然可以用 crdownload 判断
                            download.save_as(final_path)
                            self.logger.info(f"文件已保存到: {final_path}")
                            
                        page.on("download", handle_download)

                        # 必须在触发下载前记录目录快照。download.save_as() 会在下载事件
                        # 回调中同步保存文件；如果点击后才记录，刚下载的文件会被误当成
                        # 已有文件，导致后续 OCR 和客户名称查询完全不执行。
                        import glob
                        files_before = set(glob.glob(os.path.join(target_download_dir, '*')))
                        
                        # 触发点击下载按钮
                        clicked_count = task_page.download_all_files()
                        download_succeeded = False

                        if clicked_count > 0:
                            self.status_signal.emit(f"已点击 {clicked_count} 个下载，等待下载完成...")
                            # 使用 file_handler 中的方法，监控 target_download_dir 目录下 .crdownload 文件消失
                            # 增加一点缓冲时间让下载任务开始
                            page.wait_for_timeout(2000)
                            is_success = wait_for_downloads_to_complete(target_download_dir, timeout_seconds=120)
                            # 检查是否有新文件下载到目录中
                            files_after = set(glob.glob(os.path.join(target_download_dir, '*')))
                            new_files = files_after - files_before
                            if is_success and len(new_files) > 0:
                                self.logger.info(f"✅ 所有需求文件下载成功！新增 {len(new_files)} 个文件")
                                download_succeeded = True
                                
                                # 从规格书首页按客户英文缩写匹配中文名称，并重命名项目文件夹。
                                self.status_signal.emit("正在从规格书匹配客户中文名称并重命名文件夹...")
                                new_project_folder = extract_chinese_name_and_rename(project_folder, customer_name)
                                if new_project_folder != project_folder:
                                    # 如果重命名成功，更新记录的信息
                                    project_folder = new_project_folder
                                    current_project_stat["folder"] = os.path.basename(project_folder)
                                # ----------------------------------------------------
                                
                                # --- 自动填充"软件概要设计文档" ---
                                self.status_signal.emit("正在自动填充概要设计文档...")
                                try:
                                    output_dir = os.path.join(project_folder, "输出文件")
                                    overview_docx = None
                                    for f in os.listdir(output_dir):
                                        if f.endswith(".docx") and "软件概要设计" in f:
                                            overview_docx = os.path.join(output_dir, f)
                                            break
                                    if overview_docx:
                                        folder_text = getattr(task_page, 'current_folder_full_text', '')
                                        modify_overview_design_doc(
                                            docx_path=overview_docx,
                                            project_folder=project_folder,
                                            folder_full_text=folder_text,
                                        )
                                    else:
                                        self.logger.warning("输出文件中未找到概要设计文档，跳过自动填充")
                                except Exception as e:
                                    self.logger.warning(f"⚠️ 概要设计文档自动填充失败: {e}")
                                # -----------------------------------------
                                # --- 将需求表截图插入软件调试报告“总体需求” ---
                                try:
                                    requirement_file = next(
                                        (os.path.join(os.path.join(project_folder, "输入文件"), f)
                                         for f in os.listdir(os.path.join(project_folder, "输入文件"))
                                         if "需求表" in f and f.lower().endswith((".xls", ".xlsx"))),
                                        None,
                                    )
                                    debug_report = next(
                                        (os.path.join(output_dir, f) for f in os.listdir(output_dir)
                                         if "软件调试报告" in f and f.lower().endswith(".docx")),
                                        None,
                                    )
                                    if requirement_file and debug_report:
                                        update_debug_report(requirement_file, debug_report)
                                        self.logger.info("✅ 已将需求表截图写入调试报告总体需求章节")
                                    else:
                                        self.logger.warning("⚠️ 未找到需求表或软件调试报告，跳过总体需求截图")
                                except Exception as e:
                                    self.logger.warning(f"⚠️ 总体需求截图写入失败: {e}")
                            elif not is_success:
                                self.logger.error("❌ 下载超时，可能部分文件未下载完成。")
                                current_project_stat["status"] = "失败"
                                current_project_stat["error"] = "下载超时，可能部分文件未完成"
                            else:
                                self.logger.error("❌ 下载失败：已点击下载按钮但未检测到新文件，可能没有下载权限。")
                                self.status_signal.emit("⚠️ 下载失败：未检测到新文件，请检查下载权限")
                                current_project_stat["status"] = "失败"
                                current_project_stat["error"] = "已触发下载但未检测到新文件"
                        else:
                            self.logger.warning("⚠️ 未找到任何可下载的文件，当前项目可能无下载权限，跳过此项目。")
                            self.status_signal.emit("⚠️ 无下载权限，跳过当前项目，继续处理后续项目...")
                            current_project_stat["status"] = "失败"
                            current_project_stat["error"] = "无下载权限，请联系项目组开通"
                            # 移除监听器
                            page.remove_listener("download", handle_download)
                            # 记录统计并跳转到下一个项目
                            task_stats.append(current_project_stat)
                            continue
                        
                        # 移除监听器防止影响后续操作
                        page.remove_listener("download", handle_download)

                        # 只有实际检测到新增文件才继续更新关联任务状态并标记成功。
                        if not download_succeeded:
                            task_stats.append(current_project_stat)
                            continue
                        
                        # 10. 跳转回主页处理同项目的另一个元素
                        self.status_signal.emit("下载完成，返回主页处理同项目关联元素...")
                        self.logger.info(f"准备返回: {target_url}")
                        task_page.navigate(target_url)
                        
                        # 分别按“版本号 + 流程标题”确认两个流程，不能只按版本号命中第一个。
                        self.logger.info("正在逐一确认概要设计流程和软件编码流程状态...")
                        try:
                            workflow_statuses = task_page.ensure_project_workflow_statuses(
                                task_home_url=target_url,
                                project_version=task_page.current_project_version,
                            )
                            self.logger.info(f"✅ 两个项目流程状态确认完成: {workflow_statuses}")
                        except Exception as sibling_error:
                            current_project_stat["status"] = "失败"
                            current_project_stat["error"] = f"关联流程状态切换失败: {sibling_error}"
                            self.logger.error(
                                f"❌ 当前项目的关联流程处理失败，但不会影响下一个项目: {sibling_error}"
                            )
                            task_stats.append(current_project_stat)
                            continue
                        
                        # 为了确保最后这个状态请求完全发送并被服务器确认
                        # 我们在进入下一次大循环（重新 navigate 到我的任务）之前增加 2 秒的硬等待
                        self.logger.info("等待关联元素状态更新同步至服务器...")
                        page.wait_for_timeout(2000)
                        
                        # 标记项目成功
                        current_project_stat["status"] = "成功"
                        current_project_stat["error"] = "" if "error" not in current_project_stat or current_project_stat["error"] == "未知错误" else current_project_stat["error"]
                        
                    else:
                        self.logger.warning("未提供保存路径，跳过文件夹创建与下载。")
                        current_project_stat["error"] = "未提供保存路径"
                else:
                    self.logger.warning("未提供保存路径，无法创建目录或执行下载。")
                    current_project_stat["error"] = "未提供保存路径"
                    
                # 将当前项目统计结果加入总列表
                task_stats.append(current_project_stat)
            
            # 补全被跳过的任务信息
            skipped_versions = set(all_today_versions.keys()) - processed_versions
            for version in skipped_versions:
                time_info = all_today_versions.get(version, "")
                task_stats.append({
                    "version": version,
                    "folder": version, # 这里用版本号代表项目
                    "status": "跳过",
                    "error": "本地已存在或无需处理",
                    "time": time_info
                })
            
            self.logger.info("✅ 业务流程执行完毕！")

            self.status_signal.emit("任务已完成，即将关闭浏览器...")
            self.finished_signal.emit(task_stats)

        except Exception as e:
            err_msg = f"❌ 运行出错: {str(e)}\n{traceback.format_exc()}"
            self.logger.error(err_msg)
            # 尝试截图保存当前页面状态
            try:
                if 'task_page' in dir() and task_page:
                    task_page._take_screenshot("error_worker_fatal")
            except Exception:
                pass
            self.error_signal.emit(str(e))
        finally:
            if context: context.close()
            if playwright: playwright.stop()
            self.logger.info("🛑 浏览器已关闭")
