

"""
文件功能概述：提供全局配置管理单例类
详细简介：
基于单例模式读取 config.yaml，并提供链式键值的便捷访问方法，
保证整个自动化项目中配置读取的一致性与高效性。
作者：余越
开发日期：2026-03-18
"""


import yaml
import os

class Settings:
    _instance = None
    _config = {}

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(Settings, cls).__new__(cls)
            cls._instance._load_config()
        return cls._instance

    def _load_config(self):
        config_path = os.path.join("config", "config.yaml")
        if os.path.exists(config_path):
            with open(config_path, "r", encoding="utf-8") as f:
                self._config = yaml.safe_load(f)
        else:
            print(f"Config file not found at {config_path}")

    @property
    def config(self):
        return self._config

    def get(self, key, default=None):
        keys = key.split('.')
        value = self._config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
            else:
                return default
        return value if value is not None else default

    def set(self, key, value):
        keys = key.split('.')
        config_node = self._config
        for k in keys[:-1]:
            if k not in config_node or not isinstance(config_node[k], dict):
                config_node[k] = {}
            config_node = config_node[k]
        config_node[keys[-1]] = value
        self._save_config()

    def _save_config(self):
        config_path = os.path.join("config", "config.yaml")
        if not os.path.exists("config"):
            os.makedirs("config")
        with open(config_path, "w", encoding="utf-8") as f:
            yaml.dump(self._config, f, allow_unicode=True, default_flow_style=False)

settings = Settings()
