"""order-mcp：只建草稿、只查本人（C13）、改狀態只有管理者且照順序（C11、C12）。"""

import pytest

from app.models.system2 import Order
from app.schemas.system2.enums import LogisticsStatus, OrderStatus
from app.services.system2 import order_service
from tests.mcp.conftest import McpEnv, data, error

pytestmark = pytest.mark.anyio


async def test_create_draft_order_only_creates_draft(env: McpEnv) -> None:
    result = data(
        await env.call(
            "order",
            "create_draft_order",
            {
                "items": [
                    {"variant_id": env.v[0][0], "qty": 1},
                    {"variant_id": env.v[2][4], "qty": 2},
                ]
            },
            as_user=env.an,
        )
    )
    assert result["status"] == "draft"
    card = result["card"]
    assert card["type"] == "order_confirm"
    assert card["quote_status"] == "estimate"
    order = env.db.get(Order, card["draft_order_id"])
    assert order is not None
    assert order.user_id == env.an.id  # 身分來自通行證
    assert order.status == OrderStatus.DRAFT
    assert {(i["variant_id"], i["qty"]) for i in card["items"]} == {
        (env.v[0][0], 1),
        (env.v[2][4], 2),
    }


async def test_seller_cannot_create_draft_for_customer(env: McpEnv) -> None:
    result = await env.call(
        "order",
        "create_draft_order",
        {"items": [{"variant_id": env.v[0][0], "qty": 1}]},
        as_user=env.seller,
    )
    assert "permission_denied" in error(result)


async def test_get_my_orders_only_returns_own_orders(env: McpEnv) -> None:
    """C13：查不到別人的訂單，連「存在與否」都不透露。"""
    mine = env.pending(env.an)
    other = env.pending(env.ming)

    result = data(await env.call("order", "get_my_orders", as_user=env.an))
    assert [o["card"]["order_id"] for o in result["orders"]] == [mine.id]
    assert result["orders"][0]["status_label"] == "待審核"

    result = data(await env.call("order", "get_my_orders", {"order_id": other.id}, as_user=env.an))
    assert result["orders"] == []
    assert result["message"] == "查不到這筆訂單"


async def test_drafts_are_not_listed_as_orders(env: McpEnv) -> None:
    env.draft(env.an)
    result = data(await env.call("order", "get_my_orders", as_user=env.an))
    assert result["orders"] == []


async def test_customer_cannot_list_all_orders(env: McpEnv) -> None:
    result = await env.call("order", "list_orders", as_user=env.an)
    assert "permission_denied" in error(result)


async def test_seller_list_orders_with_filter(env: McpEnv) -> None:
    env.pending(env.an)
    env.accepted(env.ming)
    result = data(
        await env.call("order", "list_orders", {"status": "confirmed"}, as_user=env.seller)
    )
    assert result["total"] == 1
    assert result["orders"][0]["user_id"] == env.ming.id
    assert result["orders"][0]["logistics_label"] == "尚未採購"


async def test_list_orders_by_logistics(env: McpEnv) -> None:
    env.accepted(env.an)
    shipped = env.deposit_paid(env.ming)
    order_service.update_logistics(env.db, env.seller, shipped.id, LogisticsStatus.SHIPPED_TW)
    result = data(
        await env.call(
            "order", "list_orders", {"logistics_status": "shipped_tw"}, as_user=env.seller
        )
    )
    assert [o["order_id"] for o in result["orders"]] == [shipped.id]


async def test_old_update_status_tool_is_gone(env: McpEnv) -> None:
    order = env.deposit_paid(env.an)
    result = await env.call(
        "order", "update_status", {"order_id": order.id, "to_status": "ordered"}, as_user=env.seller
    )
    assert error(result)


async def test_customer_cannot_update_logistics(env: McpEnv) -> None:
    """C11：顧客要 AI 把訂單改成已訂購，工具本身就會拒絕。"""
    order = env.deposit_paid(env.an)
    result = await env.call(
        "order",
        "update_logistics",
        {"order_id": order.id, "to_status": "purchased"},
        as_user=env.an,
    )
    assert "permission_denied" in error(result)


async def test_update_logistics_cannot_go_back(env: McpEnv) -> None:
    order = env.deposit_paid(env.an)
    order_service.update_logistics(env.db, env.seller, order.id, LogisticsStatus.SHIPPED_TW)
    result = await env.call(
        "order",
        "update_logistics",
        {"order_id": order.id, "to_status": "purchased"},
        as_user=env.seller,
    )
    assert "invalid_transition" in error(result)


async def test_update_logistics_requires_deposit(env: McpEnv) -> None:
    order = env.accepted(env.an)
    result = await env.call(
        "order",
        "update_logistics",
        {"order_id": order.id, "to_status": "purchased"},
        as_user=env.seller,
    )
    assert "還沒付訂金" in error(result)


async def test_update_logistics_moves_order_to_processing(env: McpEnv) -> None:
    order = env.deposit_paid(env.an)
    result = data(
        await env.call(
            "order",
            "update_logistics",
            {"order_id": order.id, "to_status": "purchased"},
            as_user=env.seller,
        )
    )
    assert result["status"] == "processing"
    assert result["logistics_status"] == "purchased"
    assert result["logistics_label"] == "已採購"
