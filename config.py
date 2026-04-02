"""
配置管理模块
支持通过环境变量或配置文件加载配置。
"""

import os
import json
from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass
class PlatformConfig:
    """单个环境的日志平台配置"""
    base_url: str
    auth_url: Optional[str] = None  # 鉴权地址，为空则和 base_url 一致


@dataclass
class Settings:
    """全局配置"""

    # 日志平台类型: elasticsearch / loki / custom
    platform_type: str = "elasticsearch"

    # 各环境配置
    environments: Dict[str, PlatformConfig] = field(default_factory=dict)

    # 默认环境
    default_env: str = "PRD"

    # 超时配置 (秒)
    request_timeout: int = 30

    # 日志查询默认参数
    default_page_size: int = 100
    max_page_size: int = 500

    @classmethod
    def load(cls) -> "Settings":
        """从环境变量或配置文件加载配置"""

        # 优先从配置文件加载
        config_path = os.environ.get("LOG_DIAG_CONFIG", "")
        if config_path and os.path.exists(config_path):
            return cls._load_from_file(config_path)

        # 从环境变量加载
        platform_type = os.environ.get("LOG_PLATFORM_TYPE", "elasticsearch")

        environments = {}

        # 尝试从环境变量读取各环境配置
        for env_name in ["T1", "PRE", "PRD"]:
            base_url = os.environ.get(f"LOG_{env_name}_URL", "")
            auth_url = os.environ.get(f"LOG_{env_name}_AUTH_URL", "")
            if base_url:
                environments[env_name] = PlatformConfig(
                    base_url=base_url,
                    auth_url=auth_url or None,
                )

        # 如果没有任何环境变量配置，使用默认的演示配置
        if not environments:
            environments = {
                "T1": PlatformConfig(base_url="http://localhost:9200"),
                "PRE": PlatformConfig(base_url="http://localhost:9200"),
                "PRD": PlatformConfig(base_url="http://localhost:9200"),
            }

        return cls(
            platform_type=platform_type,
            environments=environments,
            default_env=os.environ.get("LOG_DEFAULT_ENV", "PRD"),
            request_timeout=int(os.environ.get("LOG_REQUEST_TIMEOUT", "30")),
        )

    @classmethod
    def _load_from_file(cls, path: str) -> "Settings":
        """从 JSON 配置文件加载"""
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        environments = {}
        for env_name, env_conf in data.get("environments", {}).items():
            environments[env_name] = PlatformConfig(
                base_url=env_conf["base_url"],
                auth_url=env_conf.get("auth_url"),
            )

        return cls(
            platform_type=data.get("platform_type", "elasticsearch"),
            environments=environments,
            default_env=data.get("default_env", "PRD"),
            request_timeout=data.get("request_timeout", 30),
        )

    def get_platform(self, environment: str) -> PlatformConfig:
        """获取指定环境的平台配置"""
        env = environment.upper()
        if env not in self.environments:
            env = self.default_env
        return self.environments.get(env, list(self.environments.values())[0])
