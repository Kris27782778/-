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


# ── 例外處理（docs/11 第 3 節）：AI 查得到應退金額與待顧客決定的修改，但沒有工具能處理 ──


async def test_orders_show_refund_due_after_shortage_cancel(env: McpEnv) -> None:
    from app.services.system2 import exception_service

    order = env.deposit_paid()
    exception_service.seller_cancel(env.db, env.seller, order.id, "官網缺貨")

    mine = data(await env.call("order", "get_my_orders", {"order_id": order.id}, as_user=env.an))
    assert mine["orders"][0]["refund_due_twd"] == order.deposit_twd > 0

    listed = data(
        await env.call(
            "order", "list_orders", {"payment_status": "refund_pending"}, as_user=env.seller
        )
    )
    [summary] = listed["orders"]
    assert summary["order_id"] == order.id
    assert summary["refund_due_twd"] == order.deposit_twd
    assert summary["price_twd"] != summary["refund_due_twd"]  # X5：不能把售價當成應退金額


async def test_orders_show_proposed_adjustment(env: McpEnv) -> None:
    from app.services.system2 import exception_service, payment_service
    from app.services.system2.pricing_service import LineInput

    draft = order_service.create_draft_order(
        env.db, env.an, [LineInput(env.v[0][0], 1), LineInput(env.v[0][1], 1)]
    )
    order_service.confirm_order(env.db, env.an, draft.id)
    order = order_service.accept_order(env.db, env.seller, draft.id)
    proof = payment_service.submit_proof(
        env.db,
        env.an,
        order.id,
        amount_twd=order.deposit_twd,
        account_last5="12345",
        file_path="x.png",
    )
    payment_service.approve_proof(env.db, env.seller, proof.id)
    adjustment = exception_service.propose_adjustment(
        env.db,
        env.seller,
        order.id,
        [exception_service.Removal(variant_id=env.v[0][1], qty=1)],
        "其中一個規格缺貨",
    )

    mine = data(await env.call("order", "get_my_orders", {"order_id": order.id}, as_user=env.an))
    [out] = mine["orders"][0]["adjustments"]
    assert out["status"] == "proposed" and out["after"]["price_twd"] < order.price_twd

    listed = data(await env.call("order", "list_orders", {}, as_user=env.seller))
    summary = next(o for o in listed["orders"] if o["order_id"] == order.id)
    assert [a["adjustment_id"] for a in summary["proposed_adjustments"]] == [adjustment.id]
