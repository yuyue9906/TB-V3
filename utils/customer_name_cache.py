import os
import re
import logging
import datetime

logger = logging.getLogger("TB_Auto")

DINGTALK_PROJECT_SHEET_URL = (
    "https://alidocs.dingtalk.com/i/nodes/R1zknDm0WR3AAppoHZrxeKgmVBQEx5rG"
    "?utm_scene=team_space&iframeQuery=viewId%3DiTx36xw%26sheetId%3DkM7PFJZ"
)

def get_default_summary_xlsx_path():
    return os.path.join("data", "customer_project_summary.xlsx")


def normalize_project_no(project_version: str) -> str:
    project_version = (project_version or "").strip()
    match = re.search(r"\d{5}", project_version)
    return match.group(0) if match else project_version


def is_probable_chinese_name(value: str) -> bool:
    value = (value or "").strip()
    if not value:
        return False
    if not re.fullmatch(r"[\u4e00-\u9fa5]{2,8}", value):
        return False
    blocked_words = {
        "项目", "项目号", "客户", "客户名", "客户名称", "中文名", "产品", "型号",
        "阶段", "状态", "日期", "备注", "负责人", "需求", "规格", "确认书",
        "所有项目", "汇总表", "低压户储", "软件", "硬件",
    }
    return value not in blocked_words


def rename_project_folder_with_customer_cn(project_folder: str, customer_abbr: str, customer_cn_name: str) -> str:
    customer_cn_name = (customer_cn_name or "").strip()
    if not project_folder or not customer_cn_name:
        return project_folder

    customer_abbr = (customer_abbr or "").strip()
    customer_abbr_letters = "".join([c for c in customer_abbr if c.isalpha()])
    if not customer_abbr_letters:
        logger.warning(f"⚠️ 客户缩写 '{customer_abbr}' 无效，无法使用本地表格中文名重命名。")
        return project_folder

    base_path = os.path.dirname(project_folder)
    old_folder_name = os.path.basename(project_folder)
    if customer_cn_name in old_folder_name:
        return project_folder

    if customer_abbr_letters not in old_folder_name:
        logger.warning(f"⚠️ 文件夹名 '{old_folder_name}' 中未包含客户缩写 '{customer_abbr_letters}'，跳过本地表格重命名。")
        return project_folder

    new_folder_name = old_folder_name.replace(customer_abbr_letters, f"{customer_cn_name}{customer_abbr_letters}", 1)
    new_project_folder = os.path.join(base_path, new_folder_name)
    try:
        if os.path.exists(new_project_folder):
            logger.warning(f"⚠️ 目标文件夹已存在，跳过本地表格重命名: {new_project_folder}")
            return project_folder
        os.rename(project_folder, new_project_folder)
        logger.info(f"✅ 使用本地项目汇总表中文名重命名项目文件夹: {old_folder_name} -> {new_folder_name}")
        return new_project_folder
    except Exception as e:
        logger.error(f"❌ 使用本地项目汇总表中文名重命名失败: {e}")
        return project_folder


class CustomerNameResolver:
    def __init__(self, sheet_url=DINGTALK_PROJECT_SHEET_URL, summary_xlsx_path=None, **_):
        self.sheet_url = sheet_url
        self.summary_xlsx_path = summary_xlsx_path or get_default_summary_xlsx_path()
        self._online_page = None
        self._summary_download_attempted = False

    def close(self):
        try:
            if self._online_page and not self._online_page.is_closed():
                self._online_page.close()
        except Exception:
            pass
        self._online_page = None

    def resolve(self, project_version: str, browser_context=None) -> str | None:
        project_version = (project_version or "").strip()
        if not project_version:
            return None

        excel_name = self.lookup_local_excel(project_version)
        if excel_name:
            logger.info(f"✅ 命中本地项目汇总 Excel: {project_version} -> {excel_name}")
            return excel_name

        if browser_context is not None:
            self.refresh_summary_excel(browser_context)
            excel_name = self.lookup_local_excel(project_version)
            if excel_name:
                logger.info(f"✅ 更新本地项目汇总 Excel 后命中: {project_version} -> {excel_name}")
                return excel_name

        logger.info(f"🔎 本地 Excel 未命中，准备实时查询钉钉项目汇总表: {project_version}")
        online_name = self.lookup_online(project_version, browser_context)
        if online_name:
            logger.info(f"✅ 钉钉项目汇总表实时命中: {project_version} -> {online_name}")
            return online_name

        logger.warning(f"⚠️ 未能从本地 Excel 或钉钉项目汇总表找到客户中文名: {project_version}")
        return None

    def lookup_local_excel(self, project_version: str) -> str | None:
        if not os.path.exists(self.summary_xlsx_path):
            logger.info(f"ℹ️ 本地项目汇总 Excel 不存在，跳过: {self.summary_xlsx_path}")
            return None

        try:
            from openpyxl import load_workbook
        except Exception as e:
            logger.warning(f"⚠️ openpyxl 不可用，无法读取本地项目汇总 Excel: {e}")
            return None

        project_version = (project_version or "").strip()
        project_no = normalize_project_no(project_version)
        try:
            workbook = load_workbook(self.summary_xlsx_path, read_only=True, data_only=True)
            try:
                for sheet in workbook.worksheets:
                    rows = sheet.iter_rows(values_only=True)
                    header_values = []
                    header_index = None
                    for idx, row in enumerate(rows, start=1):
                        values = [self._cell_to_text(value) for value in row]
                        if not any(values):
                            continue
                        if header_index is None and self._looks_like_header(values):
                            header_values = values
                            header_index = idx
                            continue
                        if header_index is None:
                            continue

                        if not self._row_matches_project(values, project_version, project_no):
                            continue

                        name = self._extract_customer_name_from_excel_row(values, header_values)
                        if name:
                            logger.info(f"✅ 本地项目汇总 Excel 命中: sheet={sheet.title}, row={idx}")
                            return name
            finally:
                workbook.close()
        except Exception as e:
            logger.warning(f"⚠️ 读取本地项目汇总 Excel 失败: {e}")
        return None

    def refresh_summary_excel(self, browser_context=None) -> bool:
        if self._summary_download_attempted:
            return False
        self._summary_download_attempted = True

        if browser_context is None:
            logger.warning("⚠️ 缺少浏览器上下文，跳过钉钉项目汇总表 Excel 下载。")
            return False

        try:
            page = self._get_online_page(browser_context)
            if not page:
                return False

            os.makedirs(os.path.dirname(self.summary_xlsx_path), exist_ok=True)
            logger.info("📥 正在尝试将钉钉项目汇总表导出为 Excel...")
            if self._try_download_excel(page, self.summary_xlsx_path):
                logger.info(f"✅ 钉钉项目汇总表已保存为 Excel: {self.summary_xlsx_path}")
                return True

            logger.warning("⚠️ 未能在钉钉项目汇总表页面触发 Excel 下载，改用页面数据采集生成本地 Excel。")
            return self._scrape_recent_rows_to_excel(page, self.summary_xlsx_path)
        except Exception as e:
            logger.warning(f"⚠️ 钉钉项目汇总表 Excel 下载失败，已降级: {e}")
            try:
                if self._online_page:
                    self._online_page.screenshot(path=os.path.join("data", "logs", "dingtalk_sheet_export_failed.png"))
            except Exception:
                pass
            return False

    def lookup_online(self, project_version: str, browser_context=None) -> str | None:
        if browser_context is None:
            logger.warning("⚠️ 缺少浏览器上下文，跳过钉钉项目汇总表查询。")
            return None

        project_no = normalize_project_no(project_version)
        search_terms = [project_version]
        if project_no and project_no != project_version:
            search_terms.append(project_no)

        try:
            page = self._get_online_page(browser_context)
            if not page:
                return None

            for term in search_terms:
                name = self._search_visible_sheet(page, term)
                if name:
                    return name
            return None
        except Exception as e:
            logger.warning(f"⚠️ 钉钉项目汇总表查询失败，已降级为原命名逻辑: {e}")
            try:
                if self._online_page:
                    self._online_page.screenshot(path=os.path.join("data", "logs", "dingtalk_sheet_lookup_failed.png"))
            except Exception:
                pass
            return None

    def _get_online_page(self, browser_context):
        if self._online_page and not self._online_page.is_closed():
            return self._online_page

        page = browser_context.new_page()
        self._online_page = page
        logger.info("📄 正在打开钉钉项目汇总表...")
        page.goto(self.sheet_url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(6000)

        body_text = self._safe_body_text(page)
        if any(keyword in body_text for keyword in ["扫码登录", "登录钉钉", "验证码", "请输入手机号"]):
            logger.warning("⚠️ 钉钉项目汇总表仍要求登录，无法后台补全客户中文名。")
            return None

        return page

    def _try_download_excel(self, page, save_path: str) -> bool:
        click_candidates = [
            "text=下载",
            "text=导出",
            "text=导出为",
            "text=更多",
            "text=更多操作",
            "button:has-text('下载')",
            "button:has-text('导出')",
            "button:has-text('更多')",
            "[aria-label*='下载']",
            "[aria-label*='导出']",
            "[aria-label*='更多']",
            "[class*='download']",
            "[class*='export']",
            "[class*='more']",
        ]
        excel_candidates = [
            "text=Excel",
            "text=.xlsx",
            "text=XLSX",
            "text=导出为 Excel",
            "text=下载为 Excel",
            "text=Microsoft Excel",
            "[role='menuitem']:has-text('Excel')",
            "[role='menuitem']:has-text('xlsx')",
        ]

        def click_first_visible(selectors):
            for selector in selectors:
                try:
                    loc = page.locator(selector).first
                    if loc.count() > 0 and loc.is_visible(timeout=1000):
                        loc.click(force=True, timeout=3000)
                        page.wait_for_timeout(1000)
                        return True
                except Exception:
                    continue
            return False

        try:
            with page.expect_download(timeout=8000) as download_info:
                if not click_first_visible(click_candidates):
                    raise Exception("未找到下载/导出入口")
            download = download_info.value
            download.save_as(save_path)
            return True
        except Exception:
            pass

        try:
            if click_first_visible(click_candidates):
                with page.expect_download(timeout=12000) as download_info:
                    if not click_first_visible(excel_candidates):
                        raise Exception("未找到 Excel 下载项")
                download = download_info.value
                download.save_as(save_path)
                return True
        except Exception:
            return False

        return False

    def _scrape_recent_rows_to_excel(self, page, save_path: str, months_back: int = 2) -> bool:
        try:
            from openpyxl import Workbook
        except Exception as e:
            logger.warning(f"⚠️ openpyxl 不可用，无法保存页面采集 Excel: {e}")
            return False

        cutoff_date = datetime.date.today() - datetime.timedelta(days=31 * months_back)
        logger.info(f"🧾 开始采集钉钉表格近两个月数据（开始日期 >= {cutoff_date}）...")

        records = []
        seen_keys = set()
        last_count = -1
        stable_rounds = 0

        for round_index in range(80):
            visible_texts = self._collect_visible_sheet_row_texts(page)
            for text in visible_texts:
                record = self._parse_sheet_row_text(text)
                if not record:
                    continue
                start_date = self._parse_date(record.get("开始日期"))
                if start_date and start_date < cutoff_date:
                    continue

                key = (record.get("项目名称"), record.get("版本"), record.get("开始日期"))
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                records.append(record)

            if len(records) == last_count:
                stable_rounds += 1
            else:
                stable_rounds = 0
                last_count = len(records)

            if stable_rounds >= 8:
                break

            try:
                page.mouse.wheel(0, 900)
            except Exception:
                try:
                    page.evaluate("window.scrollBy(0, 900)")
                except Exception:
                    pass
            page.wait_for_timeout(350)

        if not records:
            logger.warning("⚠️ 页面采集未获得有效项目行，未生成本地 Excel。")
            return False

        headers = [
            "项目名称", "版本", "底板版本", "框架搭建日期", "开始日期", "完成日期",
            "项目类型", "项目搭建状态", "优先级", "客户", "项目工程师",
            "开发类别", "开发者", "工时", "软件需求", "重点需求"
        ]
        try:
            os.makedirs(os.path.dirname(save_path), exist_ok=True)
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "项目汇总近两个月"
            sheet.append(headers)
            for record in records:
                sheet.append([record.get(header, "") for header in headers])
            workbook.save(save_path)
            logger.info(f"✅ 已通过页面采集保存项目汇总 Excel: {save_path}（{len(records)} 行）")
            return True
        except Exception as e:
            logger.warning(f"⚠️ 页面采集结果保存 Excel 失败: {e}")
            return False

    def _collect_visible_sheet_row_texts(self, page):
        try:
            return page.evaluate(
                """() => {
                    const selectors = [
                        '[role="row"]', 'tr', '[class*="row"]', '[class*="Row"]',
                        '[class*="record"]', '[class*="Record"]', '[data-row-index]'
                    ];
                    const rows = [];
                    const seen = new Set();
                    const projectRe = /\\d{5}[-A-Z0-9]*P\\d+[A-Z0-9-]*/;
                    const dateRe = /20\\d{2}[-年]\\d{1,2}[-月]\\d{1,2}/;
                    for (const selector of selectors) {
                        for (const el of Array.from(document.querySelectorAll(selector))) {
                            const rect = el.getBoundingClientRect();
                            if (rect.width < 120 || rect.height < 10 || rect.bottom < 0 || rect.top > window.innerHeight) {
                                continue;
                            }
                            const text = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                            if (!text || text.length > 1500) continue;
                            if (!projectRe.test(text) || !dateRe.test(text)) continue;
                            if (!seen.has(text)) {
                                seen.add(text);
                                rows.push(text);
                            }
                        }
                    }
                    return rows;
                }"""
            ) or []
        except Exception:
            return []

    def _parse_sheet_row_text(self, text: str):
        text = (text or "").strip()
        if not text:
            return None

        project_match = re.search(r"(\d{5}[-A-Z0-9]*P\d+[A-Z0-9-]*(?:-[^\s]+)?)", text)
        if not project_match:
            return None

        version_match = re.search(r"\b\d+\.\d+\b", text[project_match.end():])
        dates = re.findall(r"20\d{2}[-年]\d{1,2}[-月]\d{1,2}(?:日)?", text)
        normalized_dates = [self._normalize_date_text(date_text) for date_text in dates]

        # 钉钉表格列较多，页面 DOM 不一定稳定暴露单元格。这里保留核心可用于匹配的列，
        # 其余列用后续窗口解析做尽力补充。
        record = {
            "项目名称": project_match.group(1),
            "版本": version_match.group(0) if version_match else "",
            "底板版本": "",
            "框架搭建日期": normalized_dates[0] if len(normalized_dates) > 0 else "",
            "开始日期": normalized_dates[1] if len(normalized_dates) > 1 else (normalized_dates[0] if normalized_dates else ""),
            "完成日期": normalized_dates[2] if len(normalized_dates) > 2 else "",
            "项目类型": self._first_match(text, ["正式", "临时A", "临时B", "临时C", "临时D", "临时G", "临时Y"]),
            "项目搭建状态": self._first_match(text, ["已搭框架", "已完成", "未开始", "进行中"]),
            "优先级": self._first_match(text, ["一般", "简单", "中等", "困难"]),
            "客户": "",
            "项目工程师": "",
            "开发类别": self._first_match(text, ["刘虹谊", "顾坤博", "其他"]),
            "开发者": "",
            "工时": "",
            "软件需求": "",
            "重点需求": "",
        }

        cn_candidates = re.findall(r"[\u4e00-\u9fa5]{2,8}", text)
        for candidate in cn_candidates:
            if is_probable_chinese_name(candidate):
                record["客户"] = candidate
                break

        return record

    def _normalize_date_text(self, value: str) -> str:
        value = (value or "").strip().replace("年", "-").replace("月", "-").replace("日", "")
        parts = [part for part in value.split("-") if part]
        if len(parts) >= 3:
            return f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
        return value

    def _parse_date(self, value: str):
        value = self._normalize_date_text(value)
        try:
            return datetime.datetime.strptime(value, "%Y-%m-%d").date()
        except Exception:
            return None

    def _first_match(self, text: str, candidates):
        for candidate in candidates:
            if candidate in text:
                return candidate
        return ""

    def _search_visible_sheet(self, page, search_text: str) -> str | None:
        search_text = (search_text or "").strip()
        if not search_text:
            return None

        logger.info(f"🔎 正在钉钉项目汇总表中检索项目号: {search_text}")
        try:
            page.keyboard.press("Control+F")
            page.keyboard.type(search_text, delay=10)
            page.keyboard.press("Enter")
            page.keyboard.press("Escape")
            page.wait_for_timeout(2500)
        except Exception:
            pass

        row_texts = self._collect_candidate_rows(page, search_text)
        for row_text in row_texts:
            name = self._extract_customer_name_from_row_text(row_text, search_text)
            if name:
                return name

        body_text = self._safe_body_text(page)
        return self._extract_customer_name_from_text_window(body_text, search_text)

    def _collect_candidate_rows(self, page, search_text: str):
        try:
            rows = page.evaluate(
                """(term) => {
                    const selectors = [
                        '[role="row"]', 'tr', '.row', '[class*="row"]',
                        '[class*="Row"]', '[class*="record"]', '[class*="Record"]'
                    ];
                    const found = [];
                    const seen = new Set();
                    for (const selector of selectors) {
                        for (const el of Array.from(document.querySelectorAll(selector))) {
                            const text = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                            if (text && text.includes(term) && !seen.has(text)) {
                                seen.add(text);
                                found.push(text);
                            }
                        }
                    }
                    return found.slice(0, 20);
                }""",
                search_text,
            )
            return rows or []
        except Exception:
            return []

    def _extract_customer_name_from_row_text(self, row_text: str, search_text: str) -> str | None:
        row_text = (row_text or "").strip()
        if not row_text or search_text not in row_text:
            return None

        tokens = re.split(r"[\s,，;；|｜\t]+", row_text)
        candidates = [token.strip() for token in tokens if is_probable_chinese_name(token.strip())]
        if candidates:
            return candidates[0]

        compact = row_text.replace(" ", "")
        return self._extract_customer_name_from_text_window(compact, search_text)

    def _extract_customer_name_from_text_window(self, text: str, search_text: str) -> str | None:
        text = (text or "").strip()
        pos = text.find(search_text)
        if pos == -1:
            return None

        window = text[max(0, pos - 120): pos + 180]
        candidates = re.findall(r"[\u4e00-\u9fa5]{2,8}", window)
        for candidate in candidates:
            if is_probable_chinese_name(candidate):
                return candidate
        return None

    def _safe_body_text(self, page) -> str:
        try:
            return page.locator("body").inner_text(timeout=5000)
        except Exception:
            return ""

    def _cell_to_text(self, value) -> str:
        if value is None:
            return ""
        return str(value).strip()

    def _looks_like_header(self, values) -> bool:
        joined = "".join(values)
        project_hit = any(keyword in joined for keyword in ["项目号", "项目编号", "项目版本", "项目"])
        customer_hit = any(keyword in joined for keyword in ["客户中文", "客户名称", "客户名", "客户"])
        return project_hit and customer_hit

    def _row_matches_project(self, values, project_version: str, project_no: str) -> bool:
        for value in values:
            if not value:
                continue
            if project_version and project_version in value:
                return True
            if project_no and project_no in value:
                return True
        return False

    def _extract_customer_name_from_excel_row(self, values, header_values) -> str | None:
        preferred_column_keywords = ["客户中文名", "客户中文名称", "中文客户名", "客户名称", "客户名", "客户"]
        for index, header in enumerate(header_values):
            if any(keyword in header for keyword in preferred_column_keywords):
                if index < len(values) and is_probable_chinese_name(values[index]):
                    return values[index]

        for value in values:
            if is_probable_chinese_name(value):
                return value
        return None
