

"""
文件功能概述：执行 Teambition 自动化任务的核心工作线程
详细简介：
通过 Playwright 登录态调用 Teambition 接口，通过 QThread 与 GUI 异步隔离。
按日期查询任务、更新两个任务状态、遍历项目目录并直接下载需求资料。
作者：余越
开发日期：2026-03-18
"""


from PySide6.QtCore import QThread, Signal
from playwright.sync_api import sync_playwright
import os
import re
import traceback
import logging
from urllib.parse import urlsplit
from utils.file_handler import create_project_folder, get_existing_project_versions, open_folder_in_explorer, create_project_subfolders, copy_template_files, extract_chinese_name_and_rename
from utils.doc_overview_design import modify_overview_design_doc
from utils.requirement_snapshot import update_debug_report
from utils.playwright_runtime import configure_packaged_browsers, launch_visible_login_browser
from utils.teambition_api import (
    READ_ONLY_POST_PATHS,
    TASK_HOME_URL,
    TeambitionApi,
    TeambitionAuthenticationError,
    TeambitionApiError,
    extract_customer_abbreviation,
    safe_download_filename,
    absolute_download_url,
)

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

    @staticmethod
    def _extract_project_version(task_title):
        match = re.search(r"^([A-Z0-9.-]+)", str(task_title or ""))
        return match.group(1) if match else ""

    @staticmethod
    def _task_id(task):
        return task.get("id") or task.get("taskId") or task.get("_id")

    @staticmethod
    def _api_request_guard(route):
        request = route.request
        parsed = urlsplit(request.url)
        method = request.method.upper()
        if parsed.hostname != "www.teambition.com" or method not in {
            "POST", "PUT", "PATCH", "DELETE"
        }:
            route.continue_()
            return

        if method == "POST" and parsed.path in READ_ONLY_POST_PATHS:
            route.continue_()
            return
        if method == "PUT" and re.fullmatch(
            r"/api/tasks/[^/]+/taskflowstatus", parsed.path
        ):
            route.continue_()
            return

        # The download workflow only needs task queries and explicit task
        # status updates. Keep unrelated page-side writes blocked.
        route.abort("blockedbyclient")

    @staticmethod
    def _browser_session_is_valid(page):
        try:
            return bool(
                page.evaluate(
                    """async () => {
                        for (const path of ['/api/users/me', '/api/v2/users/me']) {
                            try {
                                const response = await fetch(path, {
                                    credentials: 'include'
                                });
                                if (!response.ok ||
                                    !(response.headers.get('content-type') || '')
                                        .toLowerCase().includes('json')) {
                                    continue;
                                }
                                const data = await response.json();
                                const profile = data && (data.data || data);
                                if (profile && (
                                    profile._id || profile.id || profile.userId
                                )) return true;
                            } catch (_) {}
                        }
                        return false;
                    }"""
                )
            )
        except Exception:
            return False

    def _wait_for_qr_login(self, page, context, auth_path, route_guard):
        self.status_signal.emit("登录已失效，请在弹出的 Teambition 页面扫码登录...")
        self.logger.warning("Teambition 登录态失效，等待扫码登录。")
        try:
            context.unroute("**/*", route_guard)
        except Exception:
            pass

        page.goto("https://www.teambition.com/login", wait_until="domcontentloaded")
        for _ in range(300):
            if self._browser_session_is_valid(page):
                os.makedirs(os.path.dirname(auth_path) or ".", exist_ok=True)
                context.storage_state(path=auth_path)
                context.route("**/*", route_guard)
                page.goto(TASK_HOME_URL, wait_until="domcontentloaded")
                self.logger.info("扫码登录成功，已保存新的 Teambition 登录态。")
                return True
            try:
                page.wait_for_timeout(2000)
            except Exception:
                break
        return False

    @staticmethod
    def _collect_download_groups(tasks):
        groups = {}
        excluded_terms = ("激活", "变更1-", "变更2-")

        for task in tasks:
            if not isinstance(task, dict):
                continue
            title = str(task.get("content") or "")
            project_info = task.get("projectInfo") or {}
            project_name = str(project_info.get("name") or "")
            combined_text = f"{title} {project_name}"
            if "低压户储" not in combined_text:
                continue
            if any(term in combined_text for term in excluded_terms):
                continue

            version = AutoWorker._extract_project_version(title)
            project_id = task.get("projectId") or project_info.get("_id")
            task_id = AutoWorker._task_id(task)
            if not version or not project_id or not task_id:
                continue

            if "概要设计" in title or "软件需求分析" in title:
                role = "design"
            elif "软件编码" in title or "编码&调试" in title:
                role = "coding"
            else:
                continue

            key = (str(project_id), version)
            group = groups.setdefault(
                key,
                {
                    "project_id": str(project_id),
                    "project_name": project_name,
                    "project_number": (
                        re.match(r"^(\d+)", project_name).group(1)
                        if re.match(r"^(\d+)", project_name)
                        else version.split("-", 1)[0]
                    ),
                    "version": version,
                    "design": None,
                    "coding": None,
                    "due_date": task.get("dueDate"),
                },
            )
            if group[role] is None:
                group[role] = task

        return list(groups.values())

    def _download_work_files(self, context, files, target_dir):
        os.makedirs(target_dir, exist_ok=True)
        saved_paths = []

        for index, item in enumerate(files, start=1):
            file_name = safe_download_filename(item.get("fileName"))
            raw_url = item.get("downloadUrl")
            if not raw_url:
                raise TeambitionApiError(f"文件“{file_name}”没有可用的下载地址。")

            self.status_signal.emit(
                f"正在下载文件 ({index}/{len(files)}): {file_name}"
            )
            try:
                response = context.request.get(
                    absolute_download_url(raw_url),
                    timeout=120000,
                )
            except Exception as exc:
                # The Playwright exception may contain a signed URL; do not log it.
                raise TeambitionApiError(
                    f"文件“{file_name}”下载请求失败（{type(exc).__name__}）。"
                ) from None

            if not response.ok:
                status = response.status
                response.dispose()
                raise TeambitionApiError(
                    f"文件“{file_name}”下载失败（HTTP {status}）。"
                )

            content_type = response.headers.get("content-type", "").lower()
            if any(
                marker in content_type
                for marker in ("text/html", "application/json", "application/xml", "text/xml")
            ):
                response.dispose()
                raise TeambitionAuthenticationError(
                    f"文件“{file_name}”返回了登录页面，请重新登录后重试。"
                )

            try:
                content = response.body()
            finally:
                response.dispose()

            target_path = os.path.join(target_dir, file_name)
            base, extension = os.path.splitext(target_path)
            suffix = 1
            while os.path.exists(target_path):
                target_path = f"{base} ({suffix}){extension}"
                suffix += 1

            partial_path = target_path + ".part"
            try:
                with open(partial_path, "wb") as output_file:
                    output_file.write(content)
                os.replace(partial_path, target_path)
            finally:
                if os.path.exists(partial_path):
                    try:
                        os.remove(partial_path)
                    except OSError:
                        pass

            saved_paths.append(target_path)
            self.logger.info(
                f"文件已保存: {os.path.basename(target_path)} ({len(content)} bytes)"
            )

        return saved_paths

    def _process_project_group(self, api, context, group, status_cache):
        version = group["version"]
        project_id = group["project_id"]
        design_task = group["design"]
        coding_task = group["coding"]
        if design_task is None or coding_task is None:
            raise TeambitionApiError(
                f"指定日期内未同时找到项目 {group['project_number']} "
                f"版本 {version} 的概要设计与软件编码任务。"
            )

        design_task_id = self._task_id(design_task)
        coding_task_id = self._task_id(coding_task)
        self.status_signal.emit(f"切换 {version} 的两个任务为进行中...")
        statuses = {
            "概要设计": api.set_task_in_progress(design_task_id, status_cache),
            "软件编码": api.set_task_in_progress(coding_task_id, status_cache),
        }
        self.logger.info(f"{version} 两个任务状态已确认: {statuses}")

        self.status_signal.emit(
            f"按项目号 {group['project_number']} 和版本号 {version} 查找需求资料..."
        )
        project, version_folder, demand_folder, files = (
            api.find_demand_material_files(project_id, version)
        )
        if not files:
            raise TeambitionApiError(f"版本 {version} 的需求资料文件夹为空。")

        file_names = [str(item.get("fileName") or "") for item in files]
        customer_name = extract_customer_abbreviation(file_names, version)
        if customer_name:
            self.logger.info(f"从规格确认书文件名提取到客户缩写: {customer_name}")
        else:
            self.logger.warning(
                f"版本 {version} 未能从规格确认书文件名提取客户缩写，将用版本号创建目录。"
            )

        if not self._can_prepare_download(customer_name, self.save_path):
            raise TeambitionApiError("未提供本地保存路径，无法创建目录或下载文件。")

        self.status_signal.emit("正在创建本地项目文件夹及子结构...")
        project_folder = create_project_folder(
            base_path=self.save_path,
            customer_name=customer_name,
            project_version=version,
        )
        project_stat = {
            "version": version,
            "folder": os.path.basename(project_folder),
            "status": "失败",
            "error": "下载未完成",
        }
        create_project_subfolders(project_folder)
        self.logger.info(f"本地项目目录已创建: {project_folder}")

        self.status_signal.emit("正在复制模板文件...")
        try:
            copy_template_files(self.save_path, project_folder, version)
            self.logger.info("模板文件复制完成。")
        except FileNotFoundError as exc:
            self.logger.error(f"模板文件缺失，将继续下载: {exc}")
            self.error_signal.emit(str(exc))
            project_stat["error"] = "模板文件缺失"

        self.logger.info("打开保存基准路径...")
        open_folder_in_explorer(self.save_path)

        target_download_dir = os.path.join(project_folder, "输入文件")
        saved_paths = self._download_work_files(
            context, files, target_download_dir
        )
        if not saved_paths:
            raise TeambitionApiError(f"版本 {version} 没有下载到文件。")

        self.status_signal.emit("正在从规格书匹配客户中文名称并重命名文件夹...")
        try:
            renamed_folder = extract_chinese_name_and_rename(
                project_folder, customer_name
            )
            if renamed_folder != project_folder:
                project_folder = renamed_folder
                project_stat["folder"] = os.path.basename(project_folder)
        except Exception as exc:
            self.logger.warning(f"客户中文名称识别失败，保留原目录名: {exc}")

        output_dir = os.path.join(project_folder, "输出文件")
        self.status_signal.emit("正在自动填充概要设计文档...")
        try:
            overview_docx = next(
                (
                    os.path.join(output_dir, name)
                    for name in os.listdir(output_dir)
                    if name.endswith(".docx") and "软件概要设计" in name
                ),
                None,
            )
            if overview_docx:
                modify_overview_design_doc(
                    docx_path=overview_docx,
                    project_folder=project_folder,
                    folder_full_text=str(version_folder.get("title") or ""),
                )
            else:
                self.logger.warning("输出文件中未找到概要设计文档，跳过自动填充。")
        except Exception as exc:
            self.logger.warning(f"概要设计文档自动填充失败: {exc}")

        self.status_signal.emit("正在将需求表截图插入调试报告...")
        try:
            input_dir = os.path.join(project_folder, "输入文件")
            requirement_file = next(
                (
                    os.path.join(input_dir, name)
                    for name in os.listdir(input_dir)
                    if "需求表" in name
                    and name.lower().endswith((".xls", ".xlsx"))
                ),
                None,
            )
            debug_report = next(
                (
                    os.path.join(output_dir, name)
                    for name in os.listdir(output_dir)
                    if "软件调试报告" in name and name.lower().endswith(".docx")
                ),
                None,
            )
            if requirement_file and debug_report:
                update_debug_report(requirement_file, debug_report)
                self.logger.info("已将需求表截图写入调试报告总体需求章节。")
            else:
                self.logger.warning("未找到需求表或调试报告，跳过总体需求截图。")
        except Exception as exc:
            self.logger.warning(f"总体需求截图写入失败: {exc}")

        project_stat["status"] = "成功"
        project_stat["error"] = (
            "" if project_stat["error"] == "下载未完成" else project_stat["error"]
        )
        self.logger.info(
            f"项目 {group['project_number']} / {version} 下载完成，"
            f"共保存 {len(saved_paths)} 个文件。"
        )
        return project_stat

    def run(self):
        """通过 Teambition 接口查任务、更新状态并直接下载需求资料。"""
        self.logger.info("启动 Teambition 接口下载任务...")
        playwright = None
        browser = None
        context = None
        task_stats = []

        try:
            if not self.save_path:
                raise TeambitionApiError("请先选择本地保存路径。")

            configure_packaged_browsers()
            playwright = sync_playwright().start()
            browser = launch_visible_login_browser(playwright, self.logger)

            from config.settings import settings

            auth_path = settings.resolve_path(
                self.config.get("paths", {}).get("storage_state", "data/auth.json")
            )
            context_options = {
                "viewport": {"width": 1920, "height": 1080},
                "accept_downloads": True,
            }
            if os.path.exists(auth_path):
                context_options["storage_state"] = auth_path
            context = browser.new_context(**context_options)
            page = context.new_page()
            route_guard = self._api_request_guard
            context.route("**/*", route_guard)

            self.status_signal.emit("正在连接 Teambition 任务接口...")
            page.goto(TASK_HOME_URL, wait_until="domcontentloaded", timeout=60000)
            api = TeambitionApi(page)
            target_date = self.target_date
            if target_date is None:
                from datetime import date

                target_date = date.today()

            try:
                tasks = api.query_tasks_for_date(target_date)
            except TeambitionAuthenticationError:
                if not self._wait_for_qr_login(
                    page, context, auth_path, route_guard
                ):
                    raise TeambitionAuthenticationError(
                        "扫码登录等待超时，请重新点击登录后再运行。"
                    )
                tasks = api.query_tasks_for_date(target_date)

            self.status_signal.emit(
                f"已读取 {len(tasks)} 条任务，正在匹配 {target_date} 的项目..."
            )
            groups = self._collect_download_groups(tasks)
            if not groups:
                self.logger.info(f"{target_date} 没有匹配的低压户储项目任务。")
                self.status_signal.emit("所选日期没有匹配的项目任务。")
                self.finished_signal.emit([])
                return

            existing_folders = get_existing_project_versions(self.save_path)
            status_cache = {}
            for group in groups:
                version = group["version"]
                if any(version in str(name) for name in existing_folders):
                    self.logger.info(
                        f"本地已存在版本 {version}，跳过重复下载。"
                    )
                    task_stats.append(
                        {
                            "version": version,
                            "folder": version,
                            "status": "跳过",
                            "error": "本地已存在",
                        }
                    )
                    continue

                try:
                    project_stat = self._process_project_group(
                        api, context, group, status_cache
                    )
                    task_stats.append(project_stat)
                    existing_folders.add(project_stat["folder"])
                except TeambitionAuthenticationError:
                    raise
                except Exception as project_error:
                    self.logger.error(
                        f"项目 {group['project_number']} / {version} 处理失败: "
                        f"{project_error}"
                    )
                    task_stats.append(
                        {
                            "version": version,
                            "folder": version,
                            "status": "失败",
                            "error": str(project_error),
                        }
                    )

            self.logger.info("Teambition 接口下载流程完成。")
            self.status_signal.emit("任务已完成，即将关闭浏览器...")
            self.finished_signal.emit(task_stats)

        except Exception as exc:
            err_msg = f"❌ 运行出错: {str(exc)}\n{traceback.format_exc()}"
            self.logger.error(err_msg)
            self.error_signal.emit(str(exc))
        finally:
            if context:
                try:
                    context.close()
                except Exception:
                    pass
            if browser:
                try:
                    browser.close()
                except Exception:
                    pass
            if playwright:
                playwright.stop()
            self.logger.info("🛑 浏览器已关闭")
