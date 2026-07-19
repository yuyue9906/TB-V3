import logging
import os
import sys
from PySide6.QtCore import QObject, Signal
from logging.handlers import TimedRotatingFileHandler

class LogSignal(QObject):
    """用于将日志从非 GUI 线程转发到 GUI 线程的信号对象"""
    message_received = Signal(str)

class GuiLogHandler(logging.Handler):
    """自定义日志处理器，将日志记录转发给 Qt 信号"""
    def __init__(self, log_signal):
        super().__init__()
        self.log_signal = log_signal

    def emit(self, record):
        if record.name.startswith("TB_Auto.telemetry"):
            return
        msg = self.format(record)
        self.log_signal.message_received.emit(msg)

class ServerLogHandler(logging.Handler):
    """自定义日志处理器，将日志异步上报到后台服务器"""
    _LOG_LEVEL_MAP = {
        logging.DEBUG: 'debug',
        logging.INFO: 'info',
        logging.WARNING: 'warning',
        logging.ERROR: 'error',
        logging.CRITICAL: 'error',
    }

    def emit(self, record):
        # 忽略 BackendClient 自身产生的日志，避免无限递归
        msg = self.format(record)
        if '[BackendClient]' in msg or '[Telemetry]' in msg:
            return
        try:
            from utils.backend_client import get_backend_client
            log_type = self._LOG_LEVEL_MAP.get(record.levelno, 'info')
            get_backend_client().report_log(msg, log_type)
        except Exception:
            pass

def setup_logger(name="TB_Auto"):
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    
    # 防止重复添加 handler
    if logger.handlers:
        return logger

    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')

    # 1. Console Handler
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(formatter)
    logger.addHandler(ch)

    # 2. File Handler (带自动轮转清理功能)
    log_dir = "data/logs"
    os.makedirs(log_dir, exist_ok=True)
    
    # 每天午夜轮转一次，保留 90 天的历史日志
    log_file_path = os.path.join(log_dir, "runtime.log")
    fh = TimedRotatingFileHandler(
        filename=log_file_path,
        when="midnight",       # 每天午夜切割
        interval=1,            # 间隔1天
        backupCount=90,        # 最多保留90个备份（约3个月），超过的自动删除
        encoding="utf-8"
    )
    fh.setFormatter(formatter)
    logger.addHandler(fh)

    # 3. Server Handler（异步上报日志到后台服务器）
    sh = ServerLogHandler()
    sh.setLevel(logging.INFO)
    sh.setFormatter(formatter)
    logger.addHandler(sh)

    return logger
