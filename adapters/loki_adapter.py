"""
Grafana Loki 日志平台适配器
对接 Loki 作为日志存储后端。
"""

import logging
from datetime import datetime
from typing import Any, Dict

import httpx

from adapters.base import BaseLogAdapter
from config import Settings

logger = logging.getLogger(__name__)


class LokiAdapter(BaseLogAdapter):
    """Grafana Loki 适配器"""

    def __init__(self, settings: Settings):
        super().__init__(settings)

    async def get_access_token(self, token_or_secret: str, environment: str) -> str:
        """Loki 通常使用 Bearer Token 或 Basic Auth，直接返回"""
        return token_or_secret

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
        """通过 Loki query_range API 查询日志"""
        platform = self.settings.get_platform(environment)
        logql = self._to_logql(query_string)

        # Loki 使用纳秒时间戳
        start_ns = self._to_nano_timestamp(start_time)
        end_ns = self._to_nano_timestamp(end_time)

        direction = "forward" if sort_order == "asc" else "backward"

        url = f"{platform.base_url}/loki/api/v1/query_range"
        params = {
            "query": logql,
            "start": start_ns,
            "end": end_ns,
            "limit": page_size,
            "direction": direction,
        }
        headers = self._build_headers(access_token)

        async with httpx.AsyncClient(timeout=self.settings.request_timeout) as client:
            resp = await client.get(url, params=params, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        # 解析 Loki 响应
        logs = []
        results = data.get("data", {}).get("result", [])
        for stream in results:
            labels = stream.get("stream", {})
            for ts, line in stream.get("values", []):
                log_entry = {
                    "timestamp": ts,
                    "message": line,
                    "_id": f"{ts}_{hash(line) % 10000:04d}",
                    **labels,
                }
                logs.append(log_entry)

        # 按时间排序
        logs.sort(key=lambda x: x["timestamp"], reverse=(sort_order == "desc"))

        return {
            "success": True,
            "total": len(logs),
            "logs": logs,
            "page_info": {
                "page_num": page_num,
                "page_size": page_size,
                "total_pages": 1,  # Loki 不直接支持分页计数
            },
        }

    async def count_logs(
        self,
        access_token: str,
        query_string: str,
        start_time: str,
        end_time: str,
        environment: str = "PRD",
    ) -> int:
        """通过 Loki 查询估算日志数量"""
        # Loki 没有专门的 count API, 用 stats 或直接查询
        result = await self.query_logs(
            access_token=access_token,
            query_string=query_string,
            start_time=start_time,
            end_time=end_time,
            environment=environment,
            page_size=1,
        )
        return result.get("total", 0)

    async def get_log_context(
        self,
        access_token: str,
        log_id: str,
        context_size: int = 20,
        environment: str = "PRD",
    ) -> Dict[str, Any]:
        """Loki 不直接支持按 ID 获取上下文，返回提示信息"""
        return {
            "success": False,
            "error": "Loki 不支持按日志 ID 获取上下文。建议使用 query_logs 指定时间范围查询。",
            "suggestion": "请使用 query_logs 工具，缩小时间范围来查看上下文日志。",
        }

    # ==================== 内部方法 ====================

    def _build_headers(self, access_token: str) -> dict:
        """构建请求头"""
        headers = {}
        if access_token:
            if access_token.startswith("Basic "):
                headers["Authorization"] = access_token
            else:
                headers["Authorization"] = f"Bearer {access_token}"
        return headers

    def _to_logql(self, query_string: str) -> str:
        """将通用查询语法转换为 LogQL"""
        parsed = self.parse_query_string(query_string)

        label_matchers = []
        line_filters = []

        for cond in parsed["conditions"]:
            field = cond["field"]
            value = cond["value"]

            if cond["match_type"] == "exact" and field != "_all":
                # 精确匹配 → 标签选择器
                if cond["operator"] == "NOT":
                    label_matchers.append(f'{field}!="{value}"')
                else:
                    label_matchers.append(f'{field}="{value}"')
            else:
                # 模糊匹配 → 行过滤器
                if cond["operator"] == "NOT":
                    line_filters.append(f"!~ `{value}`")
                else:
                    line_filters.append(f"|~ `{value}`")

        # 组装 LogQL
        if not label_matchers:
            label_matchers = ['job=~".+"']  # 匹配所有

        logql = "{" + ", ".join(label_matchers) + "}"
        for lf in line_filters:
            logql += f" {lf}"

        return logql

    def _to_nano_timestamp(self, iso_time: str) -> str:
        """将 ISO 8601 时间转为纳秒时间戳"""
        try:
            dt = datetime.fromisoformat(iso_time.replace("Z", "+00:00"))
            return str(int(dt.timestamp() * 1e9))
        except Exception:
            return iso_time
