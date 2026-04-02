"""
日志平台适配器工厂模块
根据配置自动选择对应的日志平台适配器。
"""

from config import Settings
from adapters.base import BaseLogAdapter
from adapters.elasticsearch_adapter import ElasticsearchAdapter
from adapters.loki_adapter import LokiAdapter
from adapters.custom_adapter import CustomApiAdapter


def get_adapter(settings: Settings) -> BaseLogAdapter:
    """根据配置获取对应的日志平台适配器"""
    adapters_map = {
        "elasticsearch": ElasticsearchAdapter,
        "es": ElasticsearchAdapter,
        "loki": LokiAdapter,
        "custom": CustomApiAdapter,
    }

    adapter_cls = adapters_map.get(settings.platform_type.lower(), ElasticsearchAdapter)
    return adapter_cls(settings)
