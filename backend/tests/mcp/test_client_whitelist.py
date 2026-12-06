"""mcp_client.py：工具白名單（憲法第三條第 2 款）與身分注入（第三條第 1 款）。"""

import pytest

from app.mcp_client import (
    AGENT_TOOLS,
    CUSTOMER_FORBIDDEN_TOOLS,
    SELLER_ONLY_AGENTS,
    TOOL_SERVER,
    AgentName,
    McpToolbox,
    ToolNotAllowed,
)
from tests.mcp.conftest import BUILDERS, McpEnv

pytestmark = pytest.mark.anyio


# ── 白名單本身 ──


def test_customer_agents_have_no_state_changing_tools() -> None:
    """顧客端的 Agent 拿不到改訂單狀態、列出所有訂單的工具（C11、C12）。"""
    for agent, tools in AGENT_TOOLS.items():
        if agent in SELLER_ONLY_AGENTS:
            continue
        assert not tools & CUSTOMER_FORBIDDEN_TOOLS, agent


def test_no_agent_can_update_logistics() -> None:
    """憲法第一條第 2 款：改訂單、物流狀態要管理者在介面上按，不交給 LLM。"""
    assert all("update_logistics" not in tools for tools in AGENT_TOOLS.values())
    assert all("complete_order" not in tools for tools in AGENT_TOOLS.values())


def test_rules_agent_cannot_see_orders() -> None:
    assert not {t for t in AGENT_TOOLS[AgentName.RULES] if TOOL_SERVER[t] == "order"}


def test_every_whitelisted_tool_exists() -> None:
    for tools in AGENT_TOOLS.values():
        assert tools <= set(TOOL_SERVER)


async def test_tool_server_map_matches_real_servers(env: McpEnv) -> None:
    """TOOL_SERVER 寫的工具都真的存在對應的 Server 上。"""
    for name, build in BUILDERS.items():
        listed = {t.name for t in await build(env.deps()).list_tools()}
        declared = {t for t, s in TOOL_SERVER.items() if s == name}
        assert declared == listed, name


async def test_no_tool_accepts_identity_arguments(env: McpEnv) -> None:
    """沒有任何工具讓 LLM 填 user_id 或角色。"""
    for build in BUILDERS.values():
        for tool in await build(env.deps()).list_tools():
            params = set(tool.input_schema.get("properties", {}))
            assert not params & {"user_id", "role", "actor", "customer_id"}, tool.name


# ── 透過 McpToolbox 呼叫 ──


async def test_call_allowed_tool(env: McpEnv) -> None:
    result = await env.toolbox().call_tool(
        AgentName.QUERY, "search_products", {"query": "MUCENT 背心"}, actor=env.an
    )
    assert result.ok
    assert result.data["found"] is True


async def test_call_tool_not_in_whitelist_is_refused(env: McpEnv) -> None:
    with pytest.raises(ToolNotAllowed):
        await env.toolbox().call_tool(AgentName.RULES, "get_my_orders", {}, actor=env.an)
    with pytest.raises(ToolNotAllowed):
        await env.toolbox().call_tool(
            AgentName.QUERY,
            "update_logistics",
            {"order_id": 1, "to_status": "picked_up"},
            actor=env.an,
        )


async def test_customer_cannot_use_admin_agent(env: McpEnv) -> None:
    with pytest.raises(ToolNotAllowed):
        await env.toolbox().call_tool(AgentName.ADMIN, "list_orders", {}, actor=env.an)


async def test_admin_agent_for_seller(env: McpEnv) -> None:
    env.pending(env.an)
    result = await env.toolbox().call_tool(AgentName.ADMIN, "list_orders", {}, actor=env.seller)
    assert result.ok
    assert result.data["total"] == 1


async def test_business_error_becomes_failed_result(env: McpEnv) -> None:
    result = await env.toolbox().call_tool(
        AgentName.QUERY, "get_variants", {"product_id": 999}, actor=env.an
    )
    assert not result.ok
    assert "not_found" in result.error


async def test_identity_comes_from_actor(env: McpEnv) -> None:
    mine = env.pending(env.an)
    env.pending(env.ming)
    result = await env.toolbox().call_tool(AgentName.QUERY, "get_my_orders", {}, actor=env.an)
    assert [o["card"]["order_id"] for o in result.data["orders"]] == [mine.id]


async def test_list_tools_only_returns_whitelisted(env: McpEnv) -> None:
    specs = await env.toolbox().list_tools(AgentName.QUOTE)
    names = {s.name for s in specs}
    assert names == AGENT_TOOLS[AgentName.QUOTE]
    assert all(s.description and s.input_schema for s in specs)


async def test_list_tools_skips_server_not_configured(env: McpEnv) -> None:
    """某個 Server 沒設定（例如 rules-rag-mcp 沒啟動）時，其他工具照常列出。"""
    servers = {n: b(env.deps()) for n, b in BUILDERS.items() if n != "rules"}
    specs = await McpToolbox(env.settings, servers=servers).list_tools(AgentName.RULES)
    assert {s.name for s in specs} == {"get_payment_info"}


async def test_rules_agent_gets_search_rules(env: McpEnv) -> None:
    specs = await env.toolbox().list_tools(AgentName.RULES)
    assert {s.name for s in specs} == {"search_rules", "get_payment_info"}
