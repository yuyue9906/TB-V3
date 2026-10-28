"""Authenticated Teambition API calls used by the automatic download flow.

Requests use Playwright's BrowserContext request client, which shares the
browser context's cookies without depending on page-origin CORS behavior. No
UI controls are clicked by this module.
"""

from datetime import date
from urllib.parse import quote, urljoin, urlsplit
import os
import re
import unicodedata


BASE_URL = "https://www.teambition.com"
TASK_HOME_URL = (
    "https://www.teambition.com/organization/"
    "6332aedbf2f7a37b02722d7c/task/my"
)
TENANT_ID = urlsplit(TASK_HOME_URL).path.split("/")[2]
MY_TASK_VIEW_ID = "670dd5ec5d2dbdbeef24e539"
TASK_QUERY_PATH = "/my/api/tasks/query"
READ_ONLY_POST_PATHS = {TASK_QUERY_PATH, "/my/api/groups/query"}


class TeambitionApiError(RuntimeError):
    """An API call failed or returned an unexpected response shape."""


class TeambitionAuthenticationError(TeambitionApiError):
    """The browser's saved Teambition login state is no longer valid."""


class TeambitionApi:
    def __init__(self, page):
        self.page = page

    def _request(self, method, path, params=None, payload=None, allow_empty=False):
        url = BASE_URL + path
        headers = {
            "accept": "application/json",
            "origin": BASE_URL,
            "referer": TASK_HOME_URL,
            "x-tenant-id": TENANT_ID,
        }
        if payload is not None:
            headers["content-type"] = "application/json"

        response = None
        try:
            response = self.page.context.request.fetch(
                url,
                method=method,
                params=params,
                data=payload,
                headers=headers,
                timeout=60000,
            )
            status = response.status
            final_host = urlsplit(response.url).hostname
            content_type = response.headers.get("content-type", "").lower()
            is_json = "json" in content_type
            try:
                data = response.json() if is_json else None
            except Exception:
                data = None
        except Exception as exc:
            raise TeambitionApiError(
                f"Teambition 接口请求失败：{method} {path}（{type(exc).__name__}）。"
            ) from None
        finally:
            if response is not None:
                response.dispose()

        application_code = (
            str(data.get("code", "")).upper()
            if isinstance(data, dict)
            else ""
        )
        if (
            status in (401, 403)
            or final_host != urlsplit(BASE_URL).hostname
            or application_code in {
                "401",
                "403",
                "UNAUTHORIZED",
                "NO_LOGIN",
            }
        ):
            raise TeambitionAuthenticationError(
                f"Teambition 登录状态无效或接口未返回 JSON（HTTP {status}）。"
            )
        if not 200 <= status < 300:
            raise TeambitionApiError(
                f"Teambition 接口请求失败：{method} {path}（HTTP {status}）。"
            )
        if not is_json:
            if allow_empty:
                return None
            raise TeambitionAuthenticationError(
                f"Teambition 登录状态无效或接口未返回 JSON（HTTP {status}）。"
            )
        if isinstance(data, dict) and data.get("code") not in (None, 200, "200", 0, "0"):
            message = str(data.get("message") or data.get("msg") or "").strip()
            detail = f"，{message[:160]}" if message else ""
            raise TeambitionApiError(
                f"Teambition 接口返回业务错误（code={data.get('code')}{detail}）。"
            )
        return data

    def get(self, path, params=None):
        return self._request("GET", path, params=params)

    def put(self, path, payload):
        return self._request("PUT", path, payload=payload, allow_empty=True)

    def query_tasks_for_date(self, target_date):
        """Return open tasks whose due date falls on target_date."""
        offset = (target_date - date.today()).days
        offset_text = f", {offset}d" if offset else ""
        tql = (
            f"(dueDate >= startOf(d{offset_text}) AND "
            f"dueDate <= endOf(d{offset_text})) AND "
            "isDone = false ORDER BY dueDate ASC"
        )
        body = {
            "viewId": MY_TASK_VIEW_ID,
            "viewType": "myTask",
            "pageSize": 100,
            "tql": tql,
        }
        tasks = []
        seen_tokens = set()

        while True:
            response = self._request("POST", TASK_QUERY_PATH, payload=body)
            data = response.get("data") if isinstance(response, dict) else None
            if not isinstance(data, dict) or not isinstance(data.get("result"), list):
                response_keys = (
                    ",".join(sorted(response.keys()))
                    if isinstance(response, dict)
                    else type(response).__name__
                )
                data_shape = (
                    f"data字段={type(data).__name__}"
                    if not isinstance(data, dict)
                    else f"data字段={','.join(sorted(data.keys()))}; result字段={type(data.get('result')).__name__}"
                )
                raise TeambitionApiError(
                    f"Teambition 任务查询响应格式不符合预期（响应字段={response_keys}; {data_shape}）。"
                )
            tasks.extend(data["result"])
            token = data.get("nextPageToken")
            if not token or token in seen_tokens:
                break
            seen_tokens.add(token)
            body["pageToken"] = token

        return tasks

    def get_task(self, task_id):
        return self.get(f"/api/tasks/{quote(str(task_id), safe='')}")

    def get_task_status(self, task_id):
        task = self.get_task(task_id)
        status_id = task.get("tfsId") or task.get("_tfsId")
        if not status_id:
            raise TeambitionApiError(f"任务 {task_id} 缺少当前状态 ID。")
        status = self.get(f"/api/taskflowstatus/{quote(str(status_id), safe='')}")
        return task, status

    def set_task_in_progress(self, task_id, status_cache=None):
        """Move a not-started task to in-progress, then confirm it by GET."""
        status_cache = status_cache if status_cache is not None else {}
        task, current_status = self.get_task_status(task_id)
        current_name = str(current_status.get("name") or "").strip()

        if current_name == "进行中":
            return current_name
        if current_name != "待启动":
            raise TeambitionApiError(
                f"任务当前状态为“{current_name or '未知'}”，不能自动切换为“进行中”。"
            )

        taskflow_id = current_status.get("_taskflowId")
        if not taskflow_id:
            raise TeambitionApiError(f"任务 {task_id} 缺少状态流 ID。")
        if taskflow_id not in status_cache:
            response = self.get(
                f"/api/taskflows/{quote(str(taskflow_id), safe='')}/taskflowstatus"
            )
            statuses = response.get("result") if isinstance(response, dict) else None
            if not isinstance(statuses, list):
                raise TeambitionApiError("任务流状态列表响应格式不符合预期。")
            status_cache[taskflow_id] = statuses

        in_progress = next(
            (
                item
                for item in status_cache[taskflow_id]
                if str(item.get("name") or "").strip() == "进行中"
            ),
            None,
        )
        if not in_progress or not in_progress.get("_id"):
            raise TeambitionApiError("当前任务流中没有“进行中”状态。")

        self.put(
            f"/api/tasks/{quote(str(task_id), safe='')}/taskflowstatus",
            {
                "_taskflowstatusId": in_progress["_id"],
                "disableRequiredCfIds": [],
                "persistentValidatorEnable": True,
                "sfcRequiredValidateEnable": True,
            },
        )

        # The UI used a three-second stability window; verify through the task
        # resource itself rather than trusting an optimistic response.
        import time

        deadline = time.monotonic() + 12
        stable_since = None
        while time.monotonic() < deadline:
            confirmed = self.get_task(task_id)
            if confirmed.get("tfsId") == in_progress["_id"]:
                if stable_since is None:
                    stable_since = time.monotonic()
                if time.monotonic() - stable_since >= 3:
                    return "进行中"
            else:
                stable_since = None
            time.sleep(0.5)

        raise TeambitionApiError(
            f"任务 {task_id} 的状态未能稳定确认为“进行中”。"
        )

    def _get_paged_list(self, path, parent_id, project_id):
        items = []
        for page_number in range(1, 101):
            response = self.get(
                path,
                params={
                    "_parentId": parent_id,
                    "_projectId": project_id,
                    "order": "updatedDesc",
                    "count": 50,
                    "page": page_number,
                },
            )
            if isinstance(response, dict):
                response = response.get("list") or response.get("result")
            if not isinstance(response, list):
                raise TeambitionApiError(
                    f"Teambition 目录列表响应格式不符合预期：{path}。"
                )
            items.extend(response)
            if len(response) < 50:
                break
        return items

    @staticmethod
    def _normalize_folder_prefix(title):
        normalized = unicodedata.normalize("NFKC", str(title or ""))
        normalized = re.sub(r"\s+", " ", normalized).strip()
        pcb_marker = re.search(r"\(\s*PCB\b", normalized, re.IGNORECASE)
        if pcb_marker:
            normalized = normalized[:pcb_marker.start()].strip()
        normalized = re.sub(r"^\(\s*PLM\s*\)\s*", "", normalized, flags=re.I)
        return normalized.strip()

    def find_demand_material_files(self, project_id, project_version):
        project = self.get(f"/api/projects/{quote(str(project_id), safe='')}")
        root_id = project.get("_rootCollectionId") if isinstance(project, dict) else None
        if not root_id:
            raise TeambitionApiError("项目元数据中没有文件根目录 ID。")

        root_items = self._get_paged_list("/api/collections", root_id, project_id)
        expected_version = self._normalize_folder_prefix(project_version)
        version_folders = [
            item
            for item in root_items
            if isinstance(item, dict)
            and self._normalize_folder_prefix(item.get("title")) == expected_version
            and item.get("_id")
        ]
        if len(version_folders) != 1:
            raise TeambitionApiError(
                f"项目 {project_id} 下版本目录“{project_version}”匹配到 {len(version_folders)} 个。"
            )

        version_folder = version_folders[0]
        child_folders = self._get_paged_list(
            "/api/collections", version_folder["_id"], project_id
        )
        demand_folders = [
            item
            for item in child_folders
            if isinstance(item, dict)
            and str(item.get("title") or "").strip() == "需求资料"
            and item.get("_id")
        ]
        if len(demand_folders) != 1:
            raise TeambitionApiError(
                f"版本目录“{project_version}”下“需求资料”匹配到 {len(demand_folders)} 个。"
            )

        files = self._get_paged_list(
            "/api/works", demand_folders[0]["_id"], project_id
        )
        files = [
            item
            for item in files
            if isinstance(item, dict)
            and item.get("objectType", "work") == "work"
            and item.get("fileName")
        ]
        return project, version_folder, demand_folders[0], files


def extract_customer_abbreviation(file_names, project_version):
    """Match the existing spec-filename rule without inspecting page DOM."""
    version_prefix = str(project_version or "")[:5].strip()
    if not version_prefix:
        return None

    for file_name in file_names:
        name = str(file_name or "")
        if not any(token in name for token in ("规格", "确认书", "规")):
            continue
        if "回签" in name:
            continue
        version_position = name.find(version_prefix)
        if version_position < 0:
            continue
        preceding = name[:version_position]
        if "-" not in preceding:
            continue
        abbreviation = preceding.rsplit("-", 1)[-1].strip()
        if abbreviation:
            return abbreviation
    return None


def safe_download_filename(file_name):
    """Return a Windows-safe basename for a project file."""
    name = os.path.basename(str(file_name or "").replace("\\", "/")).strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(" .")
    return name or "teambition_file"


def absolute_download_url(download_url):
    """Resolve a metadata download URL without logging or exposing its value."""
    return urljoin(BASE_URL + "/", str(download_url or ""))
