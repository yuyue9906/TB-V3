import hashlib
import logging
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta

from PySide6.QtCore import QThread, Signal
from playwright.sync_api import sync_playwright

from pages.task_page import TaskPage


class SoftwareChangeUploadWorker(QThread):
    """Associate the generated change documents with a software-change task."""

    status_signal = Signal(str)
    ui_release_signal = Signal()
    finished_signal = Signal()
    error_signal = Signal(str)
    warning_signal = Signal(str)

    TASK_HOME_URL = (
        "https://www.teambition.com/organization/"
        "6332aedbf2f7a37b02722d7c/task/my"
    )
    VERSION_PATTERN = re.compile(
        r"(?<!\d)(?P<version>\d{5}-\d+(?:\.\d+)+(?:-[A-Z])?)"
        r"(?![A-Z0-9.-])"
    )
    REQUIRED_FILE_LABELS = ("SVN路径&软件变更说明",)
    OPTIONAL_FILE_LABELS = ("软件调试报告", "审查报告")
    DOCUMENT_LABELS = REQUIRED_FILE_LABELS + OPTIONAL_FILE_LABELS

    def __init__(self, file_paths, reviewer_name):
        super().__init__()
        self.file_paths = [
            os.path.normpath(str(path))
            for path in (file_paths or [])
        ]
        self.reviewer_name = (reviewer_name or "").strip()
        self.logger = logging.getLogger("TB_Auto")
        self.ui_released = False

    def _log(self, message):
        self.logger.info(message)
        self.status_signal.emit(message)

    @classmethod
    def _extract_project_info_from_file_name(cls, output_path):
        """Prefer the version written in a selected change-document name."""
        normalized_path = os.path.normpath(str(output_path))
        file_name = unicodedata.normalize(
            "NFKC", os.path.basename(normalized_path)
        )
        label = cls.document_label(file_name)
        if label is None:
            return None
        prefix = file_name.split(label, 1)[0].rstrip("-_ ")
        if label == "软件调试报告":
            # 下载流程为调试报告追加三位文档修订号；它不属于项目版本。
            prefix = re.sub(r"-\d{3}$", "", prefix)
        matches = list(cls.VERSION_PATTERN.finditer(prefix))
        if not matches:
            return None
        version = matches[-1].group("version")
        return version.split("-", 1)[0], version

    @classmethod
    def extract_project_info(cls, output_path):
        """Extract project/version from the file name, then its parent path."""
        file_info = cls._extract_project_info_from_file_name(output_path)
        if file_info is not None:
            return file_info

        normalized_path = os.path.normpath(str(output_path))
        search_root = (
            normalized_path
            if os.path.isdir(normalized_path)
            else os.path.dirname(normalized_path)
        )
        parent_path = os.path.dirname(search_root)
        match = cls.VERSION_PATTERN.search(parent_path)
        if match is None:
            raise ValueError(
                f"无法从“输出文件”的上一级路径解析项目号和版本号: {parent_path}"
            )
        version = match.group("version")
        return version.split("-", 1)[0], version

    @classmethod
    def version_candidates(cls, project_version):
        """Return exact version first, then the .1/.10 compatibility form."""
        normalized = unicodedata.normalize(
            "NFKC", str(project_version or "")
        ).strip()
        candidates = [normalized]
        # Temporary versions such as 1.1-A must remain exact.
        if re.search(r"-[A-Z]$", normalized):
            return tuple(candidates)

        match = re.fullmatch(
            r"(?P<head>\d{5}-\d+(?:\.\d+)*\.)(?P<tail>\d+)",
            normalized,
        )
        if match is None:
            return tuple(candidates)

        tail = match.group("tail")
        alternate_tail = None
        if len(tail) == 1:
            alternate_tail = tail + "0"
        elif tail.endswith("0"):
            alternate_tail = tail[:-1]
        if alternate_tail:
            alternate = match.group("head") + alternate_tail
            if alternate != normalized:
                candidates.append(alternate)
        return tuple(candidates)

    @classmethod
    def version_token_matches(cls, text, project_version):
        text = unicodedata.normalize("NFKC", str(text or ""))
        escaped = re.escape(project_version)
        if re.search(r"-[A-Z]$", project_version):
            pattern = rf"(?<!\d){escaped}(?![A-Z0-9.-])"
        else:
            pattern = rf"(?<!\d){escaped}(?!-[A-Z])(?![\d.])"
        return re.search(pattern, text) is not None

    @classmethod
    def task_title_matches(cls, title, project_number, project_version):
        normalized = unicodedata.normalize("NFKC", str(title or "")).strip()
        return (
            "变更" in normalized
            and "软件开发" in normalized
            and "固件编译发行" not in normalized
            and project_number in normalized
            and cls.version_token_matches(normalized, project_version)
        )

    @classmethod
    def project_folder_matches(cls, folder_name, project_version):
        normalized = unicodedata.normalize("NFKC", str(folder_name or "")).strip()
        match = cls.VERSION_PATTERN.search(normalized)
        return bool(match and match.group("version") == project_version)

    @classmethod
    def document_version_matches(cls, text, project_version):
        """Match file naming conventions without relaxing task/folder matching."""
        if cls.version_token_matches(text, project_version):
            return True
        normalized = unicodedata.normalize("NFKC", str(text or ""))
        # 文件名通常以“-文档类型”紧跟项目版本，例如
        # 51080-1.3-SVN路径...。这里的 -S 不是项目版本后缀，
        # 应按已知文档类型分隔符识别，而不是依赖完整文件名相同。
        label_pattern = "|".join(
            re.escape(label) for label in cls.DOCUMENT_LABELS
        )
        if re.search(
            rf"(?<!\d){re.escape(project_version)}"
            rf"(?=-(?:{label_pattern}))",
            normalized,
        ) is not None:
            return True
        if re.search(
            rf"(?<!\d){re.escape(project_version)}-\d{{3}}"
            rf"(?=-(?:{label_pattern}))",
            normalized,
        ) is not None:
            return True
        formal_match = re.fullmatch(
            r"(?P<project>\d{5})-(?P<major>\d+)\.(?P<minor>\d)",
            project_version,
        )
        if formal_match is None:
            return False
        document_version = (
            f"{formal_match.group('project')}-"
            f"{formal_match.group('major')}."
            f"{formal_match.group('minor')}0"
        )
        if re.search(
            rf"(?<!\d){re.escape(document_version)}(?!\d)",
            normalized,
        ) is not None:
            return True

        # 审查报告可能使用 SST25-1080-1.30 这类编号：51080 的
        # 后四位 1080 仍保留，但前缀和首位项目数字被产品编号取代。
        # 在项目尾号一致的前提下，将网页版本 1.30 的末尾补零
        # 规范化回界面项目版本 1.3 后再比较。
        project_suffix = formal_match.group("project")[-4:]
        if re.search(
            rf"(?<!\d){re.escape(project_suffix)}(?!\d)",
            normalized,
        ) is None:
            return False

        expected_major = formal_match.group("major")
        expected_minor = formal_match.group("minor").rstrip("0") or "0"
        for version_match in re.finditer(
            r"(?<!\d)(?P<major>\d+)\.(?P<minor>\d+)(?!\d)",
            normalized,
        ):
            candidate_minor = (
                version_match.group("minor").rstrip("0") or "0"
            )
            if (
                version_match.group("major") == expected_major
                and candidate_minor == expected_minor
            ):
                return True
        return False

    @classmethod
    def document_label(cls, file_name):
        normalized = unicodedata.normalize("NFKC", str(file_name or ""))
        return next(
            (label for label in cls.DOCUMENT_LABELS if label in normalized),
            None,
        )

    @classmethod
    def collect_change_files(cls, file_paths):
        selected = []
        seen_paths = set()
        selected_labels = {}
        for raw_path in file_paths or []:
            path = os.path.normpath(str(raw_path))
            if path in seen_paths:
                continue
            if not os.path.isfile(path):
                raise ValueError(f"拖入的文档不存在或不是文件: {path}")
            label = cls.document_label(os.path.basename(path))
            if label is None:
                raise ValueError(
                    f"不支持的变更文档: {os.path.basename(path)}。"
                    f"仅支持“{'、'.join(cls.DOCUMENT_LABELS)}”。"
                )
            if label in selected_labels:
                raise ValueError(
                    f"同一批次不能拖入两个“{label}”文档，请只保留要更新的那个。"
                )
            selected_labels[label] = path
            seen_paths.add(path)
            selected.append(path)

        missing = [
            label for label in cls.REQUIRED_FILE_LABELS
            if label not in selected_labels
        ]
        if missing:
            raise ValueError(
                "拖入的文件中缺少必需文档: "
                + "、".join(f"“{label}”" for label in missing)
            )
        return selected

    @classmethod
    def resolve_project_info(cls, file_paths):
        # A project folder can retain a packaging-style version such as 1.10
        # while the selected document and Teambition task use 1.1.  At least
        # the required SVN document contains the authoritative project token,
        # so do not mix its value with fallback values parsed from directories.
        file_name_infos = {
            info
            for file_path in file_paths
            if (
                info := cls._extract_project_info_from_file_name(file_path)
            ) is not None
        }
        infos = file_name_infos or {
            cls.extract_project_info(file_path)
            for file_path in file_paths
        }
        if len(infos) != 1:
            values = "、".join(
                f"{project_number}/{version}"
                for project_number, version in sorted(infos)
            )
            raise ValueError(
                f"拖入的文档不属于同一个项目版本: {values}"
            )
        return next(iter(infos))

    @staticmethod
    def _visible_exact_text(root, text, timeout_ms=10000):
        deadline = time.monotonic() + timeout_ms / 1000
        wait_page = root if hasattr(root, "wait_for_timeout") else root.page
        while time.monotonic() < deadline:
            candidates = root.get_by_text(text, exact=True)
            for index in range(candidates.count()):
                candidate = candidates.nth(index)
                try:
                    if candidate.is_visible():
                        return candidate
                except Exception:
                    continue
            wait_page.wait_for_timeout(100)
        raise TimeoutError(f"未找到可见元素: {text}")

    def _find_and_open_change_task(
        self, page, project_number, project_version
    ):
        page.wait_for_selector(".subject_cFkCV", state="visible", timeout=15000)
        subjects = page.locator(".subject_cFkCV")
        visible_subjects = []
        for index in range(subjects.count()):
            subject = subjects.nth(index)
            try:
                if not subject.is_visible():
                    continue
                title = subject.inner_text().strip()
                visible_subjects.append((subject, title))
            except Exception:
                continue

        matches = []
        matched_version = project_version
        for candidate_version in self.version_candidates(project_version):
            matches = [
                (subject, title)
                for subject, title in visible_subjects
                if self.task_title_matches(
                    title, project_number, candidate_version
                )
            ]
            if matches:
                matched_version = candidate_version
                break

        if not matches:
            versions = "、".join(self.version_candidates(project_version))
            raise LookupError(
                f"“我的任务”中未找到同时包含“变更”、"
                f"版本“{versions}”和“软件开发”的任务"
            )
        if matched_version != project_version:
            self._log(
                f"未找到精确版本“{project_version}”的变更任务，"
                f"已兼容匹配“{matched_version}”"
            )
        if len(matches) > 1:
            self._log(
                f"检测到 {len(matches)} 个匹配任务，将进入列表中的第一个: "
                f"{matches[0][1]}"
            )
        else:
            self._log(f"已找到变更任务: {matches[0][1]}")

        target = matches[0][0]
        target.scroll_into_view_if_needed()
        target.click(force=True)
        page.wait_for_selector(
            "[class*='status-checkbox-taskflow'][class*='detail'], "
            "[class*='status-tag-1'][class*='detail']",
            state="visible",
            timeout=15000,
        )
        return matched_version

    def _open_project_file_picker(self, page):
        add_button = self._visible_exact_text(page, "从资源添加")
        add_button.scroll_into_view_if_needed()
        add_button.click()

        project_files = self._visible_exact_text(page, "项目文件", timeout_ms=5000)
        project_files.click()
        page.wait_for_selector(
            "div.modal:visible:has([class*='object-picker-view'])",
            state="visible",
            timeout=10000,
        )

    def _click_project_folder(self, page, project_version):
        modal = page.locator(
            "div.modal:visible:has([class*='object-picker-view'])"
        ).last
        deadline = time.monotonic() + 15
        observed = []
        while time.monotonic() < deadline:
            names = modal.locator("span.collection-name")
            observed = []
            visible_names = []
            for index in range(names.count()):
                name = names.nth(index)
                try:
                    if not name.is_visible():
                        continue
                    text = name.inner_text().strip()
                    observed.append(text)
                    visible_names.append((name, text))
                except Exception:
                    continue
            for candidate_version in self.version_candidates(project_version):
                for name, text in visible_names:
                    if self.project_folder_matches(text, candidate_version):
                        name.locator("..").click(force=True)
                        if candidate_version == project_version:
                            self._log(f"已精确选择项目文件夹: {text}")
                        else:
                            self._log(
                                f"精确版本“{project_version}”的项目文件夹"
                                f"不存在，已兼容选择: {text}"
                            )
                        return modal
            page.wait_for_timeout(150)
        versions = "、".join(self.version_candidates(project_version))
        raise LookupError(
            f"项目文件弹窗中未找到版本“{versions}”。"
            f"当前可见目录: {observed}"
        )

    def _click_coding_folder(self, page, modal):
        target = self._visible_exact_text(
            modal, "软件编码&调试", timeout_ms=10000
        )
        target.scroll_into_view_if_needed()
        target.locator("..").click(force=True)
        self._log("已进入项目文件夹“软件编码&调试”")

    @staticmethod
    def _item_text_matches_file(item_text, file_name):
        item_text = unicodedata.normalize("NFKC", str(item_text or "")).strip()
        file_name = unicodedata.normalize("NFKC", file_name).strip()
        return item_text == file_name

    @classmethod
    def _candidate_matches_local_file(
        cls, candidate_name, local_path, project_version
    ):
        candidate = unicodedata.normalize(
            "NFKC", str(candidate_name or "")
        ).strip()
        local_name = unicodedata.normalize(
            "NFKC", os.path.basename(local_path)
        ).strip()
        candidate_label = cls.document_label(candidate)
        local_label = cls.document_label(local_name)
        if candidate_label != local_label:
            return 0
        if cls.document_version_matches(candidate, project_version):
            return 2
        # 审查报告的网页旧版本和本地新版本文件名必然不同。若产品
        # 编号也采用无法从项目号推导的历史格式，则只按文档类型
        # 作为最后兜底；多个候选仍由 _match_picker_item 拒绝误选。
        if local_label == "审查报告":
            return 1
        return 0

    @staticmethod
    def _is_picker_item_selected(item):
        classes = (item.get_attribute("class") or "").split()
        return (
            any("object-picker__work-item" in value for value in classes)
            and "selected" in classes
        )

    def _match_picker_item(
        self, visible_items, local_path, project_version, used_indexes
    ):
        ranked = []
        for index, item, item_name in visible_items:
            if index in used_indexes:
                continue
            rank = self._candidate_matches_local_file(
                item_name, local_path, project_version
            )
            if rank:
                ranked.append((rank, index, item, item_name))

        if not ranked:
            return None
        best_rank = max(entry[0] for entry in ranked)
        best = [entry for entry in ranked if entry[0] == best_rank]
        if len(best) > 1:
            raise LookupError(
                f"“{os.path.basename(local_path)}”在项目文件中存在多个"
                "同等匹配候选，为防止误选已停止操作: "
                + "、".join(entry[3] for entry in best)
            )
        _rank, index, item, item_name = best[0]
        return index, item, item_name

    @staticmethod
    def _picker_item_display_name(item):
        name_node = item.locator("span.file-name").first
        sources = [name_node, item]
        candidates = []
        for source in sources:
            try:
                if not source.count():
                    continue
                for attribute in ("title", "data-title", "aria-label"):
                    value = source.get_attribute(attribute)
                    if value:
                        candidates.append(value.strip())
                text = source.inner_text().strip()
                if text:
                    candidates.append(text)
                text_content = source.text_content()
                if text_content:
                    candidates.append(text_content.strip())
            except Exception:
                continue
        candidates = [
            unicodedata.normalize("NFKC", value)
            for value in candidates
            if value
        ]
        if not candidates:
            return ""
        # 带省略号的可见文本通常比 title/data-title 短，优先使用最长的完整名称。
        return max(candidates, key=len)

    def _collect_visible_picker_items(self, modal):
        items = modal.locator("li[class*='object-picker__work-item']")
        visible_items = []
        for index in range(items.count()):
            item = items.nth(index)
            try:
                if not item.is_visible():
                    continue
                name = self._picker_item_display_name(item)
                if name:
                    visible_items.append((index, item, name))
            except Exception:
                continue
        return visible_items

    def _select_files_and_confirm(
        self, page, modal, file_paths, project_version
    ):
        page.wait_for_selector(
            "div.modal:visible li[class*='object-picker__work-item']",
            state="visible",
            timeout=10000,
        )

        selected = []
        missing_optional = []
        used_indexes = set()
        for local_path in file_paths:
            # 每次点击都会触发文件列表重渲染，必须重新获取 locator 和完整文件名。
            visible_items = self._collect_visible_picker_items(modal)
            label = self.document_label(os.path.basename(local_path))
            matched = self._match_picker_item(
                visible_items,
                local_path,
                project_version,
                used_indexes,
            )
            if matched is None:
                if label in self.REQUIRED_FILE_LABELS:
                    raise LookupError(
                        f"“软件编码&调试”中未找到必需文档"
                        f"“{os.path.basename(local_path)}”"
                    )
                missing_optional.append(os.path.basename(local_path))
                self._log(
                    f"未在项目文件中匹配到可选文档"
                    f"“{os.path.basename(local_path)}”；"
                    "当前可见文档: "
                    + "、".join(item[2] for item in visible_items)
                )
                continue

            index, item, browser_name = matched
            item.click(force=True)
            selected_deadline = time.monotonic() + 5
            while time.monotonic() < selected_deadline:
                if self._is_picker_item_selected(item):
                    break
                page.wait_for_timeout(100)
            else:
                raise RuntimeError(
                    f"文档“{browser_name}”点击后没有进入 selected 状态"
                )
            used_indexes.add(index)
            selected.append(
                {
                    "local_path": local_path,
                    "browser_name": browser_name,
                    "label": label,
                }
            )
            self._log(f"已选中并确认 selected class: {browser_name}")

        if not selected:
            raise LookupError("没有任何拖入的文档能在项目文件中找到")

        confirm_buttons = modal.get_by_text("确定", exact=True)
        confirm = None
        for index in range(confirm_buttons.count()):
            candidate = confirm_buttons.nth(index)
            try:
                if candidate.is_visible() and candidate.is_enabled():
                    confirm = candidate
                    break
            except Exception:
                continue
        if confirm is None:
            raise RuntimeError("文件已选择，但“确定”按钮仍不可用")

        confirm.click()
        page.wait_for_selector(
            "div.modal:visible:has([class*='object-picker-view'])",
            state="hidden",
            timeout=10000,
        )
        self._log(
            "已关联变更文件: "
            + "、".join(item["browser_name"] for item in selected)
        )
        return selected, missing_optional

    def _linked_file_item(self, page, browser_name, timeout_ms=15000):
        deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < deadline:
            wrappers = page.locator("div[class*='link-item-wrap']:visible")
            for index in range(wrappers.count()):
                wrapper = wrappers.nth(index)
                try:
                    exact_title = wrapper.get_by_text(
                        browser_name, exact=True
                    )
                    if (
                        wrapper.is_visible()
                        and exact_title.count()
                        and exact_title.first.is_visible()
                    ):
                        return wrapper, exact_title.first
                except Exception:
                    continue
            page.wait_for_timeout(150)
        raise LookupError(f"关联内容中未出现文档“{browser_name}”")

    @staticmethod
    def _event_identity(event, index):
        return (
            event.get_attribute("id")
            or event.get_attribute("data-spm-anchor-id")
            or f"index:{index}:{event.inner_text().strip()}"
        )

    def _capture_existing_update_events(self, page, viewer_modal):
        """Wait briefly for historical activity to settle before uploading."""
        previous = None
        stable_since = None
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            events = viewer_modal.locator(
                "div[class*='activity-item']"
            ).filter(has_text="更新了文件版本")
            identities = set()
            for index in range(events.count()):
                try:
                    identities.add(self._event_identity(events.nth(index), index))
                except Exception:
                    continue
            if identities == previous:
                if stable_since is None:
                    stable_since = time.monotonic()
                if time.monotonic() - stable_since >= 0.6:
                    return identities
            else:
                previous = identities
                stable_since = None
            page.wait_for_timeout(150)
        return previous or set()

    @staticmethod
    def _event_time_is_current(event_text, operation_started, now):
        match = re.search(
            r"今天\s*(?P<hour>\d{1,2}):(?P<minute>\d{2})",
            unicodedata.normalize("NFKC", str(event_text or "")),
        )
        if match is None:
            return False
        event_time = now.replace(
            hour=int(match.group("hour")),
            minute=int(match.group("minute")),
            second=0,
            microsecond=0,
        )
        start_minute = operation_started.replace(second=0, microsecond=0)
        return start_minute <= event_time <= now + timedelta(minutes=1)

    def _wait_for_version_update_event(
        self,
        page,
        viewer_modal,
        baseline_event_ids,
        operation_started,
        timeout_ms=60000,
    ):
        deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < deadline:
            events = viewer_modal.locator(
                "div[class*='activity-item']"
            ).filter(has_text="更新了文件版本")
            now = datetime.now()
            for index in range(events.count()):
                event = events.nth(index)
                try:
                    identity = self._event_identity(event, index)
                    if identity in baseline_event_ids:
                        continue
                    event_text = event.inner_text().strip()
                    if self._event_time_is_current(
                        event_text, operation_started, now
                    ):
                        self._log(
                            "已检测到本次新动态并通过系统时间校验: "
                            + event_text.replace("\n", " ")
                        )
                        return True
                except Exception:
                    continue
            page.wait_for_timeout(250)
        return False

    def _close_file_viewer(self, page, viewer_modal):
        def wait_until_closed(timeout_ms=5000):
            viewer_modal.wait_for(state="hidden", timeout=timeout_ms)
            # 文件预览层关闭后，底下的任务详情弹窗仍应存在。这里只校验预览层
            # 本身消失，不再依赖某一种任务状态控件，避免不同任务模板误判。
            task_modal = page.locator(
                "div.modal.task-detail-modal-transform:visible, "
                "div.modal:visible:has([id='root-detail'])"
            ).last
            task_modal.wait_for(state="visible", timeout=timeout_ms)

        # 文件查看器位于主文档的 modal 中。页面里虽然存在 iframe#axond，
        # 但它是 0x0 的通知 iframe，与这个关闭按钮无关。
        # 当前 Teambition 的叉号结构为：
        # div.action-button > i.next-icon.next-icon-remove > svg
        close_buttons = viewer_modal.locator(
            "[class*='action-bar'] [class*='action-button']"
            ":has(i.next-icon-remove), "
            "[class*='action-bar'] [class*='action-button']"
            ":has(.next-icon-remove), "
            "button:has(i.next-icon-remove), "
            "button:has(.next-icon-remove)"
        )
        for index in range(close_buttons.count() - 1, -1, -1):
            close_button = close_buttons.nth(index)
            try:
                if not close_button.is_visible():
                    continue
                close_button.scroll_into_view_if_needed()
                close_button.click(force=True, timeout=3000)
                wait_until_closed()
                self._log("已点击文件预览工具栏关闭按钮")
                return
            except Exception:
                continue

        # 兼容旧版 DOM：关闭类名可能挂在图标自身而不是外层按钮。
        close_icons = viewer_modal.locator(
            "i.next-icon-remove, "
            ".next-icon-close, "
            "[class*='icon-close'], "
            "button[aria-label='关闭'], "
            "[title='关闭']"
        )
        for index in range(close_icons.count() - 1, -1, -1):
            close_icon = close_icons.nth(index)
            try:
                if not close_icon.is_visible():
                    continue
                clickable = close_icon.locator(
                    "xpath=ancestor-or-self::*[self::button or "
                    "contains(@class, 'action-button')][1]"
                )
                target = clickable if clickable.count() else close_icon
                target.click(force=True, timeout=3000)
                wait_until_closed()
                self._log("已通过兼容选择器关闭文件预览窗口")
                return
            except Exception:
                continue

        # 键盘关闭仅作为兜底，避免它优先关闭错误的浮层。
        page.keyboard.press("Escape")
        try:
            wait_until_closed()
            self._log("已通过 Escape 关闭文件预览窗口")
            return
        except Exception:
            pass

        raise RuntimeError("文件版本更新完成，但无法关闭文件预览窗口")

    def _update_linked_file_version(self, page, selected_file):
        browser_name = selected_file["browser_name"]
        local_path = selected_file["local_path"]
        _wrapper, title = self._linked_file_item(page, browser_name)
        title.scroll_into_view_if_needed()
        title.click(force=True)

        viewer_modal = page.locator(
            "div.modal:visible:has([class*='work-viewer-view'])"
        ).last
        viewer_modal.wait_for(state="visible", timeout=15000)
        baseline_event_ids = self._capture_existing_update_events(
            page, viewer_modal
        )

        update_button = viewer_modal.get_by_text(
            "更新版本", exact=True
        ).first
        update_button.wait_for(state="visible", timeout=10000)
        self._log(
            f"正在用本地文档更新“{browser_name}”: {local_path}"
        )
        operation_started = datetime.now()
        with page.expect_file_chooser(timeout=10000) as chooser_info:
            update_button.click()
        chooser_info.value.set_files(local_path)

        if not self._wait_for_version_update_event(
            page,
            viewer_modal,
            baseline_event_ids,
            operation_started,
        ):
            raise RuntimeError(
                f"“{browser_name}”上传后未检测到时间属于本次操作的"
                "“更新了文件版本”动态"
            )

        page.wait_for_timeout(1250)
        self._log(f"已确认文件版本更新成功: {browser_name}")
        self._close_file_viewer(page, viewer_modal)

    @staticmethod
    def build_hash_text(file_paths):
        hash_lines = []
        for file_path in file_paths:
            file_name = os.path.basename(file_path)
            hasher = hashlib.md5()
            with open(file_path, "rb") as file_stream:
                for block in iter(lambda: file_stream.read(4096), b""):
                    hasher.update(block)
            created_at = time.strftime(
                "%Y年%m月%d日 %H:%M:%S",
                time.localtime(os.path.getctime(file_path)),
            )
            hash_lines.extend(
                (
                    file_name,
                    f"文件大小： {os.path.getsize(file_path)} 字节",
                    f"创建日期： {created_at}",
                    f"哈希值(MD5)： {hasher.hexdigest().upper()}",
                    "-" * 20,
                )
            )
        return "\n".join(hash_lines)

    @staticmethod
    def _replace_rich_text(page, editor_shell, text):
        """通过真实键盘事件替换 Teambition Cangjie 富文本内容。"""
        editable = editor_shell.locator(
            "[data-cangjie-editable='true'], "
            "[contenteditable='true']"
        ).first
        if editable.count() and editable.is_visible():
            input_target = editable
        else:
            # 部分页面把可编辑行为挂在 role=textbox 的普通 div 上，
            # 虽然它没有 contenteditable 属性，但点击后仍由编辑器接管键盘事件。
            input_target = editor_shell

        input_target.click(force=True)
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        page.keyboard.insert_text(text)

    def _fill_plm_hashes(self, page, updated_files):
        hash_text = self.build_hash_text(
            [item["local_path"] for item in updated_files]
        )
        rows = page.locator(
            "[data-role='object-field']:visible"
        ).filter(has_text="PLM编号")
        target_row = None
        for index in range(rows.count()):
            row = rows.nth(index)
            try:
                if (
                    row.is_visible()
                    and row.get_by_text(
                        "PLM编号", exact=True
                    ).first.is_visible()
                ):
                    target_row = row
                    break
            except Exception:
                continue
        if target_row is None:
            raise LookupError("未找到可编辑的“PLM编号”字段")

        target_row.scroll_into_view_if_needed()
        add_area = target_row.locator(
            "[data-role='add-button-text'], "
            "div[class*='add-button-text'], "
            "div[class*='rtf-field-wrapper']"
        ).first
        add_area.click(force=True)

        editor = target_row.locator("[role='textbox']").first
        editor.wait_for(state="visible", timeout=10000)
        self._replace_rich_text(page, editor, hash_text)

        # 输入动作必须真正进入富文本编辑器，不能只停留在浏览器键盘层。
        expected_markers = [
            os.path.basename(item["local_path"]) for item in updated_files
        ]
        expected_markers.append("哈希值(MD5)")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            current_text = editor.inner_text()
            if all(marker in current_text for marker in expected_markers):
                break
            page.wait_for_timeout(100)
        else:
            raise RuntimeError("PLM编号富文本框未成功写入文档哈希信息")

        save_button = target_row.get_by_role(
            "button", name="保存", exact=True
        ).first
        save_button.wait_for(state="visible", timeout=5000)

        saved = False
        for attempt in range(1, 4):
            # 保存会重渲染整行，因此每次尝试都重新定位按钮。
            save_button = target_row.get_by_role(
                "button", name="保存", exact=True
            ).first
            if save_button.count() and save_button.is_visible():
                save_button.scroll_into_view_if_needed()
                save_button.click(force=True)

            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                saved_text = target_row.inner_text()
                current_save = target_row.get_by_role(
                    "button", name="保存", exact=True
                )
                save_visible = False
                for index in range(current_save.count()):
                    try:
                        if current_save.nth(index).is_visible():
                            save_visible = True
                            break
                    except Exception:
                        # 保存过程中该行会短暂重渲染，下轮重新获取即可。
                        continue
                if (
                    not save_visible
                    and all(
                        marker in saved_text
                        for marker in expected_markers
                    )
                ):
                    saved = True
                    break
                page.wait_for_timeout(150)
            if saved:
                break
            self._log(
                f"PLM编号第 {attempt} 次保存后仍处于编辑状态，"
                "将重新定位保存按钮"
            )

        if not saved:
            raise RuntimeError(
                "PLM编号内容已输入，但点击保存后未退出编辑状态"
            )
        self._log(
            f"已计算 {len(updated_files)} 个文档的 MD5 并保存到 PLM编号"
        )

    def run(self):
        playwright = None
        browser = None
        context = None
        try:
            if not self.reviewer_name:
                raise ValueError("请先填写审核人，再上传变更文件。")

            file_paths = self.collect_change_files(self.file_paths)
            project_number, project_version = self.resolve_project_info(
                file_paths
            )
            self._log(
                f"已解析项目号 {project_number}、版本号 {project_version}，"
                f"用户明确选择了 {len(file_paths)} 个文件"
            )

            from config.settings import settings

            auth_path = settings.resolve_path(
                settings.get("paths.storage_state", "data/auth.json")
            )
            if not os.path.exists(auth_path):
                raise FileNotFoundError("未找到登录凭证，请先点击右上角登录。")

            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(headless=False)
            context = browser.new_context(
                storage_state=auth_path,
                viewport={"width": 1920, "height": 1080},
            )
            page = context.new_page()
            page.set_default_timeout(10000)
            task_page = TaskPage(page)

            self._log("正在打开“我的任务”并查找软件变更任务...")
            page.goto(self.TASK_HOME_URL, wait_until="domcontentloaded")
            matched_task_version = self._find_and_open_change_task(
                page, project_number, project_version
            )

            self._log("正在切换并稳定确认任务状态为“进行中”...")
            task_page.check_and_switch_task_status()

            self._log(f"正在检查并确认审核人为“{self.reviewer_name}”...")
            task_page.ensure_reviewer(self.reviewer_name)

            self._log("正在从“项目文件”关联变更文档...")
            self._open_project_file_picker(page)
            modal = self._click_project_folder(
                page, matched_task_version
            )
            self._click_coding_folder(page, modal)
            selected_files, missing_optional = (
                self._select_files_and_confirm(
                    page, modal, file_paths, matched_task_version
                )
            )

            self._log("正在确认关联结果并逐个更新文件版本...")
            for selected_file in selected_files:
                self._linked_file_item(
                    page, selected_file["browser_name"]
                )
            for selected_file in selected_files:
                self._update_linked_file_version(page, selected_file)

            self._log("正在计算已更新文档的哈希值并填写 PLM编号...")
            self._fill_plm_hashes(page, selected_files)

            if missing_optional:
                self.warning_signal.emit(
                    "以下拖入文档未在“软件编码&调试”中找到，"
                    "因此没有关联、更新版本或写入哈希：\n"
                    + "\n".join(missing_optional)
                )

            context.storage_state(path=auth_path)
            self._log(
                f"上传变更文件完成：已关联、更新并写入 "
                f"{len(selected_files)} 个文档的哈希，请检查浏览器。"
            )
            self.ui_released = True
            self.ui_release_signal.emit()

            while True:
                try:
                    if not browser.is_connected():
                        break
                    if not [p for p in context.pages if not p.is_closed()]:
                        break
                except Exception:
                    break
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
