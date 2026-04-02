"""
自定义日志平台适配器
对接公司内部或其他自定义 REST API 日志平台。

API 协议约定（标准化接口）：
- POST /api/auth/token          获取 Token
- POST /api/logs/query          查询日志
- POST /api/logs/count          统计数量
- POST /api/logs/context/{id}   获取上下文
"""

import logging
from typing import Any, Dict

import httpx

from adapters.base import BaseLogAdapter
from config import Settings

logger = logging.getLogger(__name__)


class CustomApiAdapter(BaseLogAdapter):
    """通用自定义 API 适配器"""

    def __init__(self, settings: Settings):
        super().__init__(settings)

    async def get_access_token(self, token_or_secret: str, environment: str) -> str:
        """通过 secretKey 换取 accessToken"""
        platform = self.settings.get_platform(environment)
        auth_url = platform.auth_url or platform.base_url

        async with httpx.AsyncClient(timeout=self.settings.request_timeout) as client:
            resp = await client.post(
                f"{auth_url}/api/auth/token",
                json={"secretKey": token_or_secret},
            )
            resp.raise_for_status()
            data = resp.json()

        token = data.get("accessToken") or data.get("access_token") or data.get("token", "")
        if not token:
            raise ValueError(f"鉴权响应中未找到 Token: {data}")
        return token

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
        """查询自定义日志平台"""
        platform = self.settings.get_platform(environment)
        headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}

        payload = {
            "queryString": query_string,
            "startTime": start_time,
            "endTime": end_time,
            "pageSize": page_size,
            "pageNum": page_num,
            "sortOrder": sort_order,
        }

        async with httpx.AsyncClient(timeout=self.settings.request_timeout) as client:
            resp = await client.post(
                f"{platform.base_url}/api/logs/query",
                json=payload,
                headers=headers,
            )
            resp.raise_for_status()
            data = resp.json()

        # 标准化响应
        logs = data.get("logs") or data.get("data", {}).get("logs", [])
        total = data.get("total") or data.get("data", {}).get("total", len(logs))

        return {
            "success": True,
            "total": total,
            "logs": logs,
            "page_info": {
                "page_num": page_num,
                "page_size": page_size,
                "total_pages": max(1, (total + page_size - 1) // page_size),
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
        """统计日志数量"""
        platform = self.settings.get_platform(environment)
        headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}

        payload = {
            "queryString": query_string,
            "startTime": start_time,
            "endTime": end_time,
        }

        async with httpx.AsyncClient(timeout=self.settings.request_timeout) as client:
            resp = await client.post(
                f"{platform.base_url}/api/logs/count",
                json=payload,
                headers=headers,
            )
            resp.raise_for_status()
            data = resp.json()

        return data.get("total") or data.get("count", 0)

    async def get_log_context(
        self,
        access_token: str,
        log_id: str,
        context_size: int = 20,
        environment: str = "PRD",
    ) -> Dict[str, Any]:
        """获取日志上下文"""
        platform = self.settings.get_platform(environment)
        headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}

        async with httpx.AsyncClient(timeout=self.settings.request_timeout) as client:
            resp = await client.post(
                f"{platform.base_url}/api/logs/context/{log_id}",
                json={"contextSize": context_size},
                headers=headers,
            )
            resp.raise_for_status()
            data = resp.json()

        return {
            "success": True,
            "before": data.get("before", []),
            "current": data.get("current", {}),
            "after": data.get("after", []),
        }
