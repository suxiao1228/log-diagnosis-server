"""
Log Diagnosis MCP Server
通用日志诊断 MCP 服务器 —— 让 AI 自动完成「查日志 → 还原调用链 → 定位 BUG 根因」的完整闭环。

支持对接多种日志平台（Elasticsearch/Loki/自定义 API），
通过 MCP 协议将日志查询能力暴露给 AI Agent。
"""

import os
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from mcp.server.fastmcp import FastMCP

from adapters import get_adapter
from config import Settings

# ========== 日志配置 ==========
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# ========== 加载配置 ==========
settings = Settings.load()

# ========== 初始化 MCP Server ==========
mcp = FastMCP(
    "log-diagnosis-server",
    instructions=(
        "通用日志诊断 MCP Server：接入日志平台（Elasticsearch / Loki / 自定义 API），"
        "让 AI 自动完成「查日志 → 还原调用链 → 扫描代码 → 定位 BUG 根因」的完整闭环。"
        "支持 TraceId 追踪、分页全量拉取、跨服务链路分析。"
    ),
)

# ========== 获取适配器 ==========
adapter = get_adapter(settings)


# ======================================================================
# Tool 1: 获取 Access Token
# ======================================================================
@mcp.tool()
async def get_access_token(
    token_or_secret: str,
    environment: str = "PRD",
) -> str:
    """用密钥 / API Key 获取日志平台的 Access Token。

    不同日志平台鉴权方式不同：
    - Elasticsearch: 可直接使用 API Key 或 Basic Auth
    - Loki: 通常使用 Bearer Token
    - 自定义平台: 用 secretKey 换取短期 accessToken

    Args:
        token_or_secret: API Key / Secret Key / Bearer Token（取决于平台类型）
        environment: 环境标识，如 T1(测试) / PRE(预发) / PRD(生产)，默认 PRD
    Returns:
        可用的 Access Token 字符串
    """
    try:
        token = await adapter.get_access_token(token_or_secret, environment)
        return json.dumps({"success": True, "token": token, "environment": environment})
    except Exception as e:
        logger.error(f"获取 Token 失败: {e}")
        return json.dumps({"success": False, "error": str(e)})


# ======================================================================
# Tool 2: 通用日志查询
# ======================================================================
@mcp.tool()
async def query_logs(
    access_token: str,
    query_string: str,
    start_time: str,
    end_time: str,
    environment: str = "PRD",
    page_size: int = 100,
    page_num: int = 1,
    sort_order: str = "asc",
) -> str:
    """查询日志平台的日志数据。

    查询语法规则（通用格式，会被自动转换为目标平台语法）：
    - 精确匹配:  field=value        例: service=order-service
    - 模糊匹配:  field~value        例: message~timeout
    - 逻辑连接:  AND / OR / NOT     例: service=order-service AND level=ERROR
    - 括号分组:  (A OR B) AND C

    常用查询示例：
    - "service=order-service AND level=ERROR"
    - "traceId=a1b2c3d4e5f67890 AND service=payment-service"
    - "message~NullPointerException AND level=ERROR"

    Args:
        access_token: 鉴权 Token（通过 get_access_token 获取）
        query_string: 查询语句（使用上述通用语法）
        start_time: 开始时间，ISO 8601 格式，如 "2026-04-02T10:00:00+08:00"
        end_time: 结束时间，ISO 8601 格式，如 "2026-04-02T11:00:00+08:00"
        environment: 环境标识 T1/PRE/PRD，默认 PRD
        page_size: 每页条数，默认 100，最大 500
        page_num: 页码，从 1 开始
        sort_order: 排序方式，asc（时间升序）或 desc（时间降序），默认 asc
    Returns:
        JSON 格式的日志列表，包含 total（总数）、logs（日志数组）、page_info（分页信息）
    """
    try:
        result = await adapter.query_logs(
            access_token=access_token,
            query_string=query_string,
            start_time=start_time,
            end_time=end_time,
            environment=environment,
            page_size=min(page_size, 500),
            page_num=page_num,
            sort_order=sort_order,
        )
        return json.dumps(result, ensure_ascii=False, default=str)
    except Exception as e:
        logger.error(f"查询日志失败: {e}")
        return json.dumps({"success": False, "error": str(e)})


# ======================================================================
# Tool 3: 日志计数
# ======================================================================
@mcp.tool()
async def count_logs(
    access_token: str,
    query_string: str,
    start_time: str,
    end_time: str,
    environment: str = "PRD",
) -> str:
    """统计符合条件的日志总数。用于评估数据量大小、决定分页策略。

    Args:
        access_token: 鉴权 Token
        query_string: 查询语句（语法同 query_logs）
        start_time: 开始时间 ISO 8601
        end_time: 结束时间 ISO 8601
        environment: 环境标识 T1/PRE/PRD
    Returns:
        JSON，包含 total 字段
    """
    try:
        count = await adapter.count_logs(
            access_token=access_token,
            query_string=query_string,
            start_time=start_time,
            end_time=end_time,
            environment=environment,
        )
        return json.dumps({"success": True, "total": count})
    except Exception as e:
        logger.error(f"日志计数失败: {e}")
        return json.dumps({"success": False, "error": str(e)})


# ======================================================================
# Tool 4: TraceId 链路查询（核心亮点）
# ======================================================================
@mcp.tool()
async def query_logs_by_trace_id(
    access_token: str,
    trace_id: str,
    environment: str = "PRD",
    time_range_minutes: int = 30,
) -> str:
    """根据 TraceId 拉取完整调用链路的全部日志。

    这是诊断问题的核心工具。会自动完成：
    1. 以当前时间为基准，向前扩展 time_range_minutes 分钟作为查询范围
    2. 先计数，再分页拉取全量日志（确保不遗漏任何一条）
    3. 按时间戳排序，还原完整的微服务调用链

    返回的日志会按时间升序排列，AI 可以据此：
    - 还原请求的完整调用链路（A → B → C → D 服务）
    - 定位异常发生的精确位置
    - 提取关键参数（SQL、HTTP 请求体、返回值等）
    - 发现调用耗时异常的节点

    Args:
        access_token: 鉴权 Token
        trace_id: TraceId（通常为 32 位十六进制字符串）
        environment: 环境标识 T1/PRE/PRD
        time_range_minutes: 查询时间范围（分钟），默认向前 30 分钟
    Returns:
        JSON，包含 total、logs（全量日志列表，按时间升序）、trace_summary（链路摘要）
    """
    try:
        # 计算时间范围
        now = datetime.now(timezone.utc)
        start_time = (now - timedelta(minutes=time_range_minutes)).isoformat()
        end_time = now.isoformat()

        query_string = f"traceId={trace_id}"

        # 先计数
        total = await adapter.count_logs(
            access_token=access_token,
            query_string=query_string,
            start_time=start_time,
            end_time=end_time,
            environment=environment,
        )

        # 分页拉取全量
        all_logs = []
        page_size = 200
        total_pages = max(1, (total + page_size - 1) // page_size)

        for page in range(1, total_pages + 1):
            result = await adapter.query_logs(
                access_token=access_token,
                query_string=query_string,
                start_time=start_time,
                end_time=end_time,
                environment=environment,
                page_size=page_size,
                page_num=page,
                sort_order="asc",
            )
            logs = result.get("logs", [])
            all_logs.extend(logs)
            if len(logs) < page_size:
                break

        # 生成链路摘要
        services = set()
        error_count = 0
        for log in all_logs:
            svc = log.get("service") or log.get("serviceName") or log.get("app", "unknown")
            services.add(svc)
            level = (log.get("level") or log.get("severity") or "").upper()
            if level in ("ERROR", "FATAL", "CRITICAL"):
                error_count += 1

        trace_summary = {
            "trace_id": trace_id,
            "total_logs": len(all_logs),
            "services_involved": sorted(services),
            "error_count": error_count,
            "time_range": f"{start_time} ~ {end_time}",
        }

        return json.dumps(
            {"success": True, "total": len(all_logs), "trace_summary": trace_summary, "logs": all_logs},
            ensure_ascii=False,
            default=str,
        )
    except Exception as e:
        logger.error(f"TraceId 查询失败: {e}")
        return json.dumps({"success": False, "error": str(e)})


# ======================================================================
# Tool 5: 日志上下文
# ======================================================================
@mcp.tool()
async def get_log_context(
    access_token: str,
    log_id: str,
    context_size: int = 20,
    environment: str = "PRD",
) -> str:
    """获取某条日志的前后上下文，便于理解日志发生时的完整场景。

    当 AI 在链路中发现一条可疑日志时，可以调用此工具获取该日志
    前后各 context_size 条的日志，帮助理解：
    - 这条日志之前发生了什么（前因）
    - 这条日志之后发生了什么（后果）
    - 是否有相关的警告 / 异常被忽略

    Args:
        access_token: 鉴权 Token
        log_id: 日志唯一 ID（从 query_logs 或 query_logs_by_trace_id 的结果中获取）
        context_size: 前后各取多少条日志，默认 20
        environment: 环境标识 T1/PRE/PRD
    Returns:
        JSON，包含 before（前文日志）、current（当前日志）、after（后文日志）
    """
    try:
        result = await adapter.get_log_context(
            access_token=access_token,
            log_id=log_id,
            context_size=context_size,
            environment=environment,
        )
        return json.dumps(result, ensure_ascii=False, default=str)
    except Exception as e:
        logger.error(f"获取日志上下文失败: {e}")
        return json.dumps({"success": False, "error": str(e)})


# ======================================================================
# 启动入口
# ======================================================================
if __name__ == "__main__":
    transport = os.environ.get("MCP_TRANSPORT", "stdio")
    logger.info(f"Starting log-diagnosis-server with transport={transport}")

    if transport == "sse":
        port = int(os.environ.get("MCP_PORT", "8080"))
        mcp.settings.host = "0.0.0.0"
        mcp.settings.port = port
        mcp.run(transport="sse")
    else:
        mcp.run(transport="stdio")
