"""
日志平台适配器基类
定义所有适配器必须实现的统一接口。
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from config import Settings


class BaseLogAdapter(ABC):
    """日志平台适配器基类"""

    def __init__(self, settings: Settings):
        self.settings = settings

    @abstractmethod
    async def get_access_token(self, token_or_secret: str, environment: str) -> str:
        """获取访问 Token"""
        ...

    @abstractmethod
    async def query_logs(
        self,
        access_token: str,
        query_string: str,
        start_time: str,
        end_time: str,
        environment: str = "PRD",
        page_size: int = 100,
        page_num: int = 1,
        sort_order: str = "asc",
    ) -> Dict[str, Any]:
        """查询日志，返回 {"total": int, "logs": list, "page_info": dict}"""
        ...

    @abstractmethod
    async def count_logs(
        self,
        access_token: str,
        query_string: str,
        start_time: str,
        end_time: str,
        environment: str = "PRD",
    ) -> int:
        """统计日志数量"""
        ...

    @abstractmethod
    async def get_log_context(
        self,
        access_token: str,
        log_id: str,
        context_size: int = 20,
        environment: str = "PRD",
    ) -> Dict[str, Any]:
        """获取某条日志的上下文"""
        ...

    def parse_query_string(self, query_string: str) -> Dict[str, Any]:
        """
        解析通用查询语法为结构化查询条件。

        通用语法:
        - field=value      精确匹配
        - field~value      模糊匹配
        - AND / OR / NOT   逻辑连接
        - (expr)           括号分组

        返回解析后的结构化数据，由子类进一步转换为平台特定语法。
        """
        # 简化解析: 拆分为条件列表
        conditions = []
        # 按 AND/OR/NOT 分割
        parts = query_string.strip()

        # 基础解析 —— 提取 key=value 和 key~value
        import re
        tokens = re.split(r'\s+(AND|OR|NOT)\s+', parts)

        i = 0
        current_op = "AND"
        while i < len(tokens):
            token = tokens[i].strip()
            if token in ("AND", "OR", "NOT"):
                current_op = token
                i += 1
                continue

            # 去除括号
            token = token.strip("()")

            if "=" in token and "~" not in token:
                key, value = token.split("=", 1)
                conditions.append({
                    "field": key.strip(),
                    "value": value.strip(),
                    "match_type": "exact",
                    "operator": current_op,
                })
            elif "~" in token:
                key, value = token.split("~", 1)
                conditions.append({
                    "field": key.strip(),
                    "value": value.strip(),
                    "match_type": "fuzzy",
                    "operator": current_op,
                })
            elif token:
                # 全文搜索
                conditions.append({
                    "field": "_all",
                    "value": token,
                    "match_type": "fuzzy",
                    "operator": current_op,
                })

            current_op = "AND"
            i += 1

        return {"conditions": conditions, "raw": query_string}
