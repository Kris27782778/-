"""MCP Client 與工具白名單（System 2，工作包 C）。

Agent（工作包 D）呼叫工具都要經過這裡，不要直接連 MCP Server：

    toolbox = McpToolbox()
    specs = await toolbox.list_tools(AgentName.QUOTE)              # 交給 LLM 的工具定義
    result = await toolbox.call_tool(
        AgentName.QUOTE, "search_products", {"query": "MUCENT 背心"}, actor=user, session_id=sid
    )
    if result.ok:
        result.data  # 工具回傳的 dict

這裡做三件事：
1. 工具白名單（憲法第三條第 2 款）：每個 Agent 只能用 AGENT_TOOLS 裡列的工具，其他一律
   丟出 ToolNotAllowed。顧客端的 Agent 沒有任何修改訂單狀態或匯率的工具。
2. 身分（憲法第三條第 1 款）：actor 由後端從登入資訊取得後傳進來，這裡簽成通行證放在
   `_meta`，LLM 給的參數裡不會有、也不能有 user_id。
3. 連線：每個工具對應到一個 MCP Server（streamable HTTP，port 8101～8106）。
   測試時可以傳入 MCPServer 物件，在同一個行程裡連線。

Resource（read_resource）：後端 REST API 讀取整份資料用，例如購物規則頁讀
`rules://documents/rules`。Resource 不交給 LLM、不在 Agent 白名單裡；同樣帶簽好的通行證，
由 MCP Server 依角色過濾內容。
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from mcp.client import Client
from mcp.server.mcpserver import MCPServer
from mcp.shared.exceptions import MCPError

from app.core.config import Settings, get_settings
from app.core.mcp_auth import ACTOR_META_KEY, mint_actor_token, secret_from
from app.schemas.system2.enums import Role
from app.services.system2.permission_service import Actor


class AgentName(StrEnum):
    """會呼叫工具的 Agent。Coordinator 只負責分派，不拿任何工具。"""

    QUOTE = "quote"  # 報價 Agent
    ORDER = "order"  # 下單 Agent（只建草稿）
    QUERY = "query"  # 查詢 Agent：查商品與本人訂單
    RULES = "rules"  # 規則 Agent
    ADMIN = "admin"  # 管理 AI（僅管理者，應做）
    AUDIT = "audit"  # Audit Agent


# 工具 → 所在的 MCP Server
TOOL_SERVER: dict[str, str] = {
    "search_products": "product",
    "get_variants": "product",
    "check_variant": "product",
    "parse_url": "product",
    "calculate_quote": "pricing",
    "calculate_payment": "pricing",
    "calculate_overweight_surcharge": "pricing",
    "allocate_batch_shipping": "pricing",
    "get_payment_info": "pricing",
    "get_divisor": "fx",
    "get_divisor_history": "fx",
    "admin_quote_create": "pricing",
    "admin_quote_update": "pricing",
    "admin_quote_get": "pricing",
    "verify_admin_quote": "verify",
    "verify_surcharge": "verify",
    "create_draft_order": "order",
    "get_my_orders": "order",
    "list_orders": "order",
    "update_logistics": "order",
    "search_rules": "rules",
    "verify_quote": "verify",
    "check_permission": "verify",
    "check_state_transition": "verify",
    "write_audit_log": "verify",
}

# parse_url 只解析網址字串、查資料庫，不連到外部網站
_PRODUCT_READ = frozenset({"search_products", "get_variants", "check_variant", "parse_url"})

# 工具白名單。update_logistics 是管理者工具，但憲法第一條第 2 款規定改訂單狀態要由管理者在
# 介面上確認、不能由 LLM 寫入，所以目前不給任何 Agent；後台按鈕走 REST API。
AGENT_TOOLS: dict[AgentName, frozenset[str]] = {
    # get_my_orders：顧客常一句話同時問價錢和自己的訂單（C12）；只讀、只回本人的訂單
    AgentName.QUOTE: _PRODUCT_READ
    | {"calculate_quote", "calculate_payment", "get_payment_info", "get_divisor", "get_my_orders"},
    AgentName.ORDER: _PRODUCT_READ
    | {"create_draft_order", "calculate_payment", "get_payment_info"},
    AgentName.QUERY: _PRODUCT_READ | {"get_my_orders", "get_payment_info"},
    AgentName.RULES: frozenset({"search_rules", "get_payment_info"}),
    # 管理者報價：只能建立與修改草稿；確認報價、存進商品資料庫、確認除數都只走後台按鈕
    AgentName.ADMIN: _PRODUCT_READ
    | {
        "list_orders",
        "get_divisor",
        "get_divisor_history",
        "calculate_quote",
        "calculate_overweight_surcharge",
        "allocate_batch_shipping",  # 只算不寫（docs/11 第 4.4 節）
        "admin_quote_create",
        "admin_quote_update",
        "admin_quote_get",
    },
    AgentName.AUDIT: frozenset(
        {
            "verify_quote",
            "verify_admin_quote",
            "verify_surcharge",
            "check_permission",
            "check_state_transition",
            "write_audit_log",
            "check_variant",
            "get_divisor",
        }
    ),
}

# Resource 網址的開頭 → 所在的 MCP Server
RESOURCE_SERVER: dict[str, str] = {
    "rules://": "rules",
}

# 只有管理者登入時才能使用的 Agent
SELLER_ONLY_AGENTS = frozenset({AgentName.ADMIN})

# 顧客對話會用到的 Agent 絕對不能有的工具（測試會檢查）
CUSTOMER_FORBIDDEN_TOOLS = frozenset(
    {
        "update_logistics",
        "list_orders",
        "get_divisor_history",
        "admin_quote_create",
        "admin_quote_update",
        "admin_quote_get",
    }
)
# verify_admin_quote 不在上面：它是 Audit Agent 的唯讀檢查（Audit 也服務顧客對話），
# 而且 verify-mcp 會以權限拒絕非管理者呼叫；只有出現管理者報價卡時才會用到。

# 寫入管理者報價的工具：參數裡的數字必須出自管理者的訊息（app/agents/system2/grounding.py）
ADMIN_WRITE_TOOLS = frozenset({"admin_quote_create", "admin_quote_update"})


class ToolNotAllowed(Exception):
    """Agent 要呼叫不在白名單上的工具，或角色不能使用這個 Agent。"""


class ResourceReadError(Exception):
    """MCP Server 拒絕讀取 Resource（沒有這份資料、沒有權限），訊息是「[代碼] 中文說明」。"""


@dataclass(frozen=True)
class ToolSpec:
    """交給 LLM 的工具定義。"""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error: str = ""  # ok 為 False 時的說明，例如「[permission_denied] 這個操作只有管理者可以執行」


def server_urls(settings: Settings) -> dict[str, str]:
    host = settings.mcp_host
    ports = {
        "product": settings.mcp_product_port,
        "pricing": settings.mcp_pricing_port,
        "fx": settings.mcp_fx_port,
        "order": settings.mcp_order_port,
        "rules": settings.mcp_rules_port,
        "verify": settings.mcp_verify_port,
    }
    return {name: f"http://{host}:{port}/mcp" for name, port in ports.items()}


def _text_of(result: Any) -> str:
    return "\n".join(getattr(block, "text", "") for block in result.content).strip()


class McpToolbox:
    def __init__(
        self,
        settings: Settings | None = None,
        servers: Mapping[str, MCPServer | str] | None = None,
    ) -> None:
        """servers 不給時連到設定裡的網址；測試時傳 {"product": build_server(...)}。"""
        self._settings = settings or get_settings()
        self._secret = secret_from(self._settings)
        self._servers: Mapping[str, MCPServer | str] = servers or server_urls(self._settings)

    @staticmethod
    def allowed_tools(agent: AgentName) -> frozenset[str]:
        return AGENT_TOOLS[agent]

    def _check_allowed(self, agent: AgentName, tool: str, actor: Actor | None) -> str:
        if actor is not None and agent in SELLER_ONLY_AGENTS and actor.role != Role.SELLER:
            raise ToolNotAllowed(f"{agent} 只有管理者可以使用")
        if tool not in AGENT_TOOLS[agent]:
            raise ToolNotAllowed(f"{agent} 不能使用工具 {tool}")
        server = TOOL_SERVER[tool]
        if server not in self._servers:
            raise ToolNotAllowed(f"工具 {tool} 所在的 {server}-mcp 沒有連線設定")
        return server

    async def list_tools(self, agent: AgentName) -> list[ToolSpec]:
        """列出這個 Agent 可以用的工具定義（名稱、說明、參數格式），交給 LLM。"""
        wanted = AGENT_TOOLS[agent]
        specs: list[ToolSpec] = []
        for server in sorted({TOOL_SERVER[t] for t in wanted}):
            if server not in self._servers:
                continue  # 例如 rules-rag 還沒啟動，先略過
            async with Client(self._servers[server]) as client:
                listed = await client.list_tools()
            specs.extend(
                ToolSpec(t.name, t.description or "", t.input_schema)
                for t in listed.tools
                if t.name in wanted
            )
        return specs

    async def call_tool(
        self,
        agent: AgentName,
        tool: str,
        arguments: Mapping[str, Any] | None,
        *,
        actor: Actor,
        session_id: str | None = None,
    ) -> ToolResult:
        """以 actor 的身分呼叫工具。不在白名單上會丟出 ToolNotAllowed，不會送出請求。"""
        server = self._check_allowed(agent, tool, actor)
        token = mint_actor_token(
            actor.id, self._secret, self._settings.mcp_token_ttl_seconds, session_id
        )
        async with Client(self._servers[server]) as client:
            result = await client.call_tool(
                tool, dict(arguments or {}), meta={ACTOR_META_KEY: token}
            )
        if result.is_error:
            return ToolResult(ok=False, error=_text_of(result))
        if isinstance(result.structured_content, dict):
            return ToolResult(ok=True, data=result.structured_content)
        text = _text_of(result)
        try:
            data = json.loads(text) if text else {}
        except json.JSONDecodeError:
            data = {"text": text}
        return ToolResult(ok=True, data=data if isinstance(data, dict) else {"result": data})

    async def read_resource(self, uri: str, *, actor: Actor) -> dict[str, Any]:
        """以 actor 的身分讀取 JSON 格式的 Resource。Server 拒絕時丟出 ResourceReadError。"""
        server = next((v for k, v in RESOURCE_SERVER.items() if uri.startswith(k)), None)
        if server is None or server not in self._servers:
            raise ResourceReadError(f"[not_found] 沒有提供這個 Resource 的 MCP Server：{uri}")
        token = mint_actor_token(actor.id, self._secret, self._settings.mcp_token_ttl_seconds)
        failure: MCPError | None = None
        async with Client(self._servers[server]) as client:
            try:
                result = await client.read_resource(uri, meta={ACTOR_META_KEY: token})
            except MCPError as exc:  # 在連線裡接住，離開時才不會被包成 ExceptionGroup
                failure = exc
        if failure is not None:
            raise ResourceReadError(str(failure)) from failure
        text = "".join(getattr(block, "text", "") for block in result.contents)
        data = json.loads(text) if text else {}
        if not isinstance(data, dict):
            raise ResourceReadError(f"[invalid_resource] {uri} 不是 JSON 物件")
        return data
