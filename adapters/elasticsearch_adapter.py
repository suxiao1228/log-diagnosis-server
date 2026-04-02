"""
Elasticsearch 日志平台适配器
对接 Elasticsearch / OpenSearch 作为日志存储后端。
"""

import logging
from typing import Any, Dict

import httpx

from adapters.base import BaseLogAdapter
from config import Settings

logger = logging.getLogger(__name__)


class ElasticsearchAdapter(BaseLogAdapter):
    """Elasticsearch / OpenSearch 适配器"""

    def __init__(self, settings: Settings):
        super().__init__(settings)
        self.index_pattern = "app-logs-*"  # 默认索引模式

    async def get_access_token(self, token_or_secret: str, environment: str) -> str:
        """ES 使用 API Key 或 Basic Auth，直接返回传入的凭证"""
        # 对于 ES，token 可以直接是 API Key 或 base64(user:pass)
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
        """通过 ES _search API 查询日志"""
        platform = self.settings.get_platform(environment)
        es_query = self._build_es_query(query_string, start_time, end_time, page_size, page_num, sort_order)

        url = f"{platform.base_url}/{self.index_pattern}/_search"
        headers = self._build_headers(access_token)

        async with httpx.AsyncClient(timeout=self.settings.request_timeout) as client:
            resp = await client.post(url, json=es_query, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        hits = data.get("hits", {})
        total = hits.get("total", {})
        total_count = total.get("value", 0) if isinstance(total, dict) else total

        logs = []
        for hit in hits.get("hits", []):
            source = hit.get("_source", {})
            source["_id"] = hit.get("_id", "")
            source["_index"] = hit.get("_index", "")
            logs.append(source)

        return {
            "success": True,
            "total": total_count,
            "logs": logs,
            "page_info": {
                "page_num": page_num,
                "page_size": page_size,
                "total_pages": max(1, (total_count + page_size - 1) // page_size),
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
        """通过 ES _count API 统计日志数量"""
        platform = self.settings.get_platform(environment)
        es_query = self._build_es_query(query_string, start_time, end_time)

        url = f"{platform.base_url}/{self.index_pattern}/_count"
        headers = self._build_headers(access_token)

        async with httpx.AsyncClient(timeout=self.settings.request_timeout) as client:
            resp = await client.post(url, json={"query": es_query.get("query", {})}, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        return data.get("count", 0)

    async def get_log_context(
        self,
        access_token: str,
        log_id: str,
        context_size: int = 20,
        environment: str = "PRD",
    ) -> Dict[str, Any]:
        """获取日志上下文 —— 先取目标日志的时间戳，再查前后日志"""
        platform = self.settings.get_platform(environment)
        headers = self._build_headers(access_token)

        async with httpx.AsyncClient(timeout=self.settings.request_timeout) as client:
            # 获取目标日志
            doc_url = f"{platform.base_url}/{self.index_pattern}/_doc/{log_id}"
            resp = await client.get(doc_url, headers=headers)
            resp.raise_for_status()
            doc = resp.json()

            current_log = doc.get("_source", {})
            current_log["_id"] = doc.get("_id", "")
            timestamp = current_log.get("@timestamp") or current_log.get("timestamp", "")

            if not timestamp:
                return {"success": True, "before": [], "current": current_log, "after": []}

            # 查询前文
            before_query = {
                "query": {"range": {"@timestamp": {"lt": timestamp}}},
                "sort": [{"@timestamp": {"order": "desc"}}],
                "size": context_size,
            }
            resp_before = await client.post(
                f"{platform.base_url}/{self.index_pattern}/_search",
                json=before_query,
                headers=headers,
            )
            before_logs = [h["_source"] for h in resp_before.json().get("hits", {}).get("hits", [])]
            before_logs.reverse()

            # 查询后文
            after_query = {
                "query": {"range": {"@timestamp": {"gt": timestamp}}},
                "sort": [{"@timestamp": {"order": "asc"}}],
                "size": context_size,
            }
            resp_after = await client.post(
                f"{platform.base_url}/{self.index_pattern}/_search",
                json=after_query,
                headers=headers,
            )
            after_logs = [h["_source"] for h in resp_after.json().get("hits", {}).get("hits", [])]

        return {
            "success": True,
            "before": before_logs,
            "current": current_log,
            "after": after_logs,
        }

    # ==================== 内部方法 ====================

    def _build_headers(self, access_token: str) -> dict:
        """构建请求头"""
        headers = {"Content-Type": "application/json"}
        if access_token:
            # 支持 API Key 和 Bearer Token 两种格式
            if access_token.startswith("ApiKey ") or access_token.startswith("Basic "):
                headers["Authorization"] = access_token
            else:
                headers["Authorization"] = f"Bearer {access_token}"
        return headers

    def _build_es_query(
        self,
        query_string: str,
        start_time: str,
        end_time: str,
        page_size: int = 100,
        page_num: int = 1,
        sort_order: str = "asc",
    ) -> dict:
        """将通用查询语法转换为 ES Query DSL"""
        parsed = self.parse_query_string(query_string)

        must_clauses = []
        should_clauses = []
        must_not_clauses = []

        for cond in parsed["conditions"]:
            if cond["match_type"] == "exact":
                clause = {"term": {cond["field"]: cond["value"]}}
            else:
                clause = {"match": {cond["field"]: cond["value"]}}

            if cond["operator"] == "NOT":
                must_not_clauses.append(clause)
            elif cond["operator"] == "OR":
                should_clauses.append(clause)
            else:
                must_clauses.append(clause)

        # 添加时间范围
        must_clauses.append({
            "range": {
                "@timestamp": {
                    "gte": start_time,
                    "lte": end_time,
                }
            }
        })

        bool_query = {}
        if must_clauses:
            bool_query["must"] = must_clauses
        if should_clauses:
            bool_query["should"] = should_clauses
            bool_query["minimum_should_match"] = 1
        if must_not_clauses:
            bool_query["must_not"] = must_not_clauses

        es_query = {
            "query": {"bool": bool_query},
            "sort": [{"@timestamp": {"order": sort_order}}],
            "from": (page_num - 1) * page_size,
            "size": page_size,
        }

        return es_query
