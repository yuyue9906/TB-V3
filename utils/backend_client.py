"""
文件功能概述：后台服务器 API 客户端
详细简介：
提供与 TB_V3 后台服务器（Flask）的通信能力，包括：
  - 日志上报（单条 & 批量）
  - 升级检测
自动读取 config.yaml 中的 user.name 和 app.version 作为上报参数。
作者：余越
开发日期：2026-04-11
"""

import threading
import logging
import queue
import time
import os

try:
    import urllib.request
    import urllib.error
    import urllib.parse
    import json as _json
except ImportError:
    pass

logger = logging.getLogger("TB_Auto")

# 默认后台服务器地址，可在 config.yaml 中通过 server.url 覆盖
DEFAULT_SERVER_URL = "http://127.0.0.1:5000"


class BackendClient:
    """
    后台服务器 API 客户端（线程安全）
    通过后台线程异步发送日志，不阻塞 GUI 主线程。
    """

    def __init__(self, server_url=None, user_id=None, app_version=None):
        self.server_url = (server_url or DEFAULT_SERVER_URL).rstrip('/')
        self.user_id = user_id or ''
        self.app_version = app_version or ''

        # 日志缓冲队列 & 后台发送线程
        self._log_queue = queue.Queue(maxsize=500)
        self._running = True
        self._sender_thread = threading.Thread(target=self._log_sender_loop, daemon=True)
        self._sender_thread.start()

    # ======================== 日志上报 ========================

    def _refresh_identity(self):
        """运行期刷新 user_id 与 app_version，避免启动后账号变化导致上报仍是旧值。"""
        try:
            from config.settings import settings

            self.user_id = settings.get('user.name', self.user_id) or self.user_id
            self.app_version = settings.get('app.version', self.app_version) or self.app_version
        except Exception:
            pass

    def report_log(self, content, log_type='info'):
        """
        将一条日志放入发送队列（异步，非阻塞）。
        :param content: 日志内容字符串
        :param log_type: 日志类型 (info / error / warning / action / debug)
        """
        self._refresh_identity()
        try:
            self._log_queue.put_nowait({
                'user_id': self.user_id,
                'log_type': log_type,
                'content': content,
                'app_version': self.app_version
            })
        except queue.Full:
            logger.warning("[BackendClient] 日志队列已满，丢弃本条日志")

    def _log_sender_loop(self):
        """后台线程：批量从队列取出日志并上报"""
        while self._running:
            batch = []
            try:
                # 等待第一条日志（最多阻塞 5 秒）
                item = self._log_queue.get(timeout=5)
                batch.append(item)
                # 尝试继续取更多（最多 50 条一批）
                while len(batch) < 50:
                    try:
                        batch.append(self._log_queue.get_nowait())
                    except queue.Empty:
                        break
            except queue.Empty:
                continue

            if batch:
                self._send_log_batch(batch)

    def _send_log_batch(self, logs):
        """通过 HTTP POST 批量上报日志"""
        url = f"{self.server_url}/api/upload_log_batch"
        payload = _json.dumps({'logs': logs}).encode('utf-8')
        try:
            req = urllib.request.Request(
                url, data=payload,
                headers={'Content-Type': 'application/json'},
                method='POST'
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                result = _json.loads(resp.read().decode('utf-8'))
                if result.get('code') != 200:
                    logger.warning(f"[BackendClient] 日志上报返回异常: {result}")
        except Exception as e:
            logger.debug(f"[BackendClient] 日志上报失败（服务器可能未启动）: {e}")

    # ======================== 升级检测 ========================

    def check_update(self, current_version=None):
        """
        检测是否有新版本。
        :param current_version: 当前版本号，默认使用初始化时传入的 app_version
        :return: dict with keys (version, release_notes, download_url) 或 None（无更新）
        """
        ver = current_version or self.app_version
        url = f"{self.server_url}/api/check_update?current_version={urllib.parse.quote(ver)}"
        try:
            req = urllib.request.Request(url, method='GET')
            with urllib.request.urlopen(req, timeout=10) as resp:
                result = _json.loads(resp.read().decode('utf-8'))
                if result.get('code') == 200 and result.get('data'):
                    return result['data']
                # code=304 表示已是最新，code=404 表示无版本
        except Exception as e:
            logger.debug(f"[BackendClient] 升级检测失败: {e}")
        return None

    # ======================== 生命周期 ========================

    def shutdown(self):
        """优雅关闭：等待队列中剩余日志发送完毕（最多等 3 秒）"""
        self._running = False
        if self._sender_thread.is_alive():
            self._sender_thread.join(timeout=3)


# ======================== 便捷单例 ========================

_client_instance = None
_client_lock = threading.Lock()


def get_backend_client():
    """
    获取全局唯一的 BackendClient 实例。
    自动从 config.yaml 读取服务器地址、用户名、APP 版本。
    """
    global _client_instance
    if _client_instance is None:
        with _client_lock:
            if _client_instance is None:
                # 延迟导入，避免循环依赖
                try:
                    from config.settings import settings
                    server_url = settings.get('server.url', DEFAULT_SERVER_URL)
                    user_id = settings.get('user.name', 'unknown')
                    app_version = settings.get('app.version', '')
                except Exception:
                    server_url = DEFAULT_SERVER_URL
                    user_id = 'unknown'
                    app_version = ''

                _client_instance = BackendClient(
                    server_url=server_url,
                    user_id=user_id,
                    app_version=app_version
                )
    return _client_instance
