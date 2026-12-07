"""超重補款的 MCP 工具（docs/10 第 6 節）：pricing-mcp 試算、verify-mcp 重算、order-mcp 輸出。"""

import math
from decimal import Decimal

import pytest

from app.models.system2 import Order, OrderCharge
from app.schemas.system2.enums import FreightCurrency, LogisticsStatus
from app.services.system2 import charge_service, fx_service, order_service
from tests.mcp.conftest import McpEnv, data, error

pytestmark = pytest.mark.anyio

L = LogisticsStatus


def failed(result: dict) -> set[str]:
    return {c["name"] for c in result["checks"] if not c["passed"]}


def weighed_order(env: McpEnv, *, grams_over: int = 460, confirm: bool = False) -> Order:
    """有補款條件（每件 1000 g、NT$200/kg）、已記錄超重的實際重量的訂單。"""
    order = env.deposit_paid()
    for line in order.quote.items:
        line.surcharge_threshold_g = 1000
        line.surcharge_currency = FreightCurrency.TWD
        line.surcharge_rate = Decimal("200")
        line.surcharge_note = ""
    env.db.commit()
    order_service.update_logistics(env.db, env.seller, order.id, L.KR_RECEIVED)
    order = order_service.load_order(env.db, order.id)
    item = order.items[0]
    _order, charge = charge_service.record_actual_weight(
        env.db, env.seller, order.id, item.id, 1000 * item.qty + grams_over
    )
    if confirm and charge is not None:
        charge_service.confirm_charge(env.db, env.seller, charge.id)
    return order_service.load_order(env.db, order.id)


# ── pricing-mcp.calculate_overweight_surcharge ──


async def test_surcharge_preview_twd(env: McpEnv) -> None:
    args = {
        "threshold_per_unit_g": 1000,
        "qty": 2,
        "actual_weight_g": 2460,
        "currency": "TWD",
        "rate": "200",
    }
    result = data(
        await env.call("pricing", "calculate_overweight_surcharge", args, as_user=env.seller)
    )
    assert result["preview_only"] is True
    assert result["threshold_g"] == 2000 and result["excess_g"] == 460
    assert result["amount_twd"] == 100  # NT$92 → 無條件進位到 NT$100
    assert result["divisor"] is None


async def test_surcharge_preview_krw_uses_latest_divisor(env: McpEnv) -> None:
    latest = fx_service.require_latest_divisor(env.db).value
    args = {
        "threshold_per_unit_g": 1000,
        "qty": 1,
        "actual_weight_g": 1500,
        "currency": "KRW",
        "rate": "6880",
    }
    result = data(
        await env.call("pricing", "calculate_overweight_surcharge", args, as_user=env.seller)
    )
    assert result["divisor"] == str(latest)
    raw = Decimal(500) / 1000 * 6880 / latest
    assert result["amount_twd"] == math.ceil(raw / 10) * 10

    given = data(
        await env.call(
            "pricing",
            "calculate_overweight_surcharge",
            {**args, "divisor": "40"},
            as_user=env.seller,
        )
    )
    assert given["divisor"] == "40" and given["amount_twd"] == 90  # 3440 ÷ 40 = 86 → 90


async def test_surcharge_preview_is_seller_only(env: McpEnv) -> None:
    args = {
        "threshold_per_unit_g": 1000,
        "qty": 1,
        "actual_weight_g": 1500,
        "currency": "TWD",
        "rate": "200",
    }
    result = await env.call("pricing", "calculate_overweight_surcharge", args, as_user=env.an)
    assert result.is_error
    assert "權限" in error(result) or "管理者" in error(result)


async def test_surcharge_preview_is_only_for_admin_agent(env: McpEnv) -> None:
    from app.mcp_client import AGENT_TOOLS, AgentName

    owners = [a for a, tools in AGENT_TOOLS.items() if "calculate_overweight_surcharge" in tools]
    assert owners == [AgentName.ADMIN]
    assert "verify_surcharge" in AGENT_TOOLS[AgentName.AUDIT]


# ── verify-mcp.verify_surcharge ──


async def test_verify_surcharge_passes(env: McpEnv) -> None:
    order = weighed_order(env)
    [charge] = order.charges
    result = data(
        await env.call(
            "verify",
            "verify_surcharge",
            {"charge_id": charge.id, "claimed_amount_twd": 100},
            as_user=env.an,
        )
    )
    assert result["passed"] is True, result["checks"]
    assert result["expected_amount_twd"] == 100
    assert {c["name"] for c in result["checks"]} >= {
        "surcharge_terms_agreed",
        "surcharge_weight",
        "surcharge_recomputed",
        "claimed_amount_twd",
    }


async def test_verify_surcharge_catches_tampering(env: McpEnv) -> None:
    order = weighed_order(env)
    charge = env.db.get(OrderCharge, order.charges[0].id)
    charge.amount_twd = 500
    charge.basis = {**charge.basis, "rate": "999"}
    env.db.commit()
    result = data(
        await env.call(
            "verify",
            "verify_surcharge",
            {"charge_id": charge.id, "claimed_amount_twd": 100},
            as_user=env.seller,
        )
    )
    assert result["passed"] is False
    assert failed(result) == {
        "surcharge_terms_agreed",
        "surcharge_recomputed",
        "claimed_amount_twd",
    }


async def test_verify_surcharge_checks_owner(env: McpEnv) -> None:
    order = weighed_order(env)
    result = await env.call(
        "verify", "verify_surcharge", {"charge_id": order.charges[0].id}, as_user=env.ming
    )
    assert result.is_error
    missing = await env.call("verify", "verify_surcharge", {"charge_id": 9999}, as_user=env.an)
    assert missing.is_error


async def test_verify_quote_includes_confirmed_surcharge(env: McpEnv) -> None:
    order = weighed_order(env, confirm=True)
    payment = order_service.order_payment(env.db, order)
    assert payment.surcharge_twd == 100
    result = data(
        await env.call(
            "verify",
            "verify_quote",
            {"quote_id": order.quote_id, "claimed_cod_twd": payment.cod_twd},
            as_user=env.an,
        )
    )
    assert result["passed"] is True, result["checks"]
    assert result["expected_payment"]["surcharge_twd"] == 100
    assert "surcharge_consistent" in {c["name"] for c in result["checks"]}

    # 回覆寫的取貨付款沒含補款 → 抓得到
    wrong = data(
        await env.call(
            "verify",
            "verify_quote",
            {"quote_id": order.quote_id, "claimed_cod_twd": payment.cod_twd - 100},
            as_user=env.an,
        )
    )
    assert failed(wrong) == {"claimed_cod_twd"}


# ── order-mcp ──


async def test_get_my_orders_shows_weights_and_customer_charges(env: McpEnv) -> None:
    proposed = weighed_order(env)
    result = data(
        await env.call("order", "get_my_orders", {"order_id": proposed.id}, as_user=env.an)
    )
    [out] = result["orders"]
    [item] = out["items"]
    assert item["actual_weight_g"] == proposed.items[0].actual_weight_g
    assert item["surcharge_terms"]["threshold_per_unit_g"] == 1000
    assert out["charges"] == []  # 待確認的補款顧客看不到

    charge_service.confirm_charge(env.db, env.seller, proposed.charges[0].id)
    result = data(
        await env.call("order", "get_my_orders", {"order_id": proposed.id}, as_user=env.an)
    )
    [charge] = result["orders"][0]["charges"]
    assert charge["status"] == "confirmed" and charge["amount_twd"] == 100
    assert "basis" not in charge and "divisor" not in str(charge)
    assert result["orders"][0]["card"]["payment"]["surcharge_twd"] == 100


async def test_list_orders_summary_has_surcharge_fields(env: McpEnv) -> None:
    order = weighed_order(env)
    result = data(await env.call("order", "list_orders", {}, as_user=env.seller))
    summary = next(o for o in result["orders"] if o["order_id"] == order.id)
    assert summary["actual_weights"][0]["has_surcharge_terms"] is True
    assert summary["confirmed_surcharge_twd"] == 0
    assert summary["pending_surcharges"] == [
        {"charge_id": order.charges[0].id, "item_id": order.items[0].id, "amount_twd": 100}
    ]
    assert summary["surcharge_blockers"]


# ── pricing-mcp.allocate_batch_shipping（docs/11 第 4.4 節）──


async def test_allocate_batch_shipping_is_read_only_admin_tool(env: McpEnv) -> None:
    from app.mcp_client import AGENT_TOOLS, AgentName
    from app.models.system2 import ShippingBatch
    from app.services.system2 import batch_service

    owners = [a for a, tools in AGENT_TOOLS.items() if "allocate_batch_shipping" in tools]
    assert owners == [AgentName.ADMIN]

    order = env.deposit_paid()
    order_service.update_logistics(env.db, env.seller, order.id, L.KR_RECEIVED)
    order = order_service.load_order(env.db, order.id)
    charge_service.record_actual_weight(env.db, env.seller, order.id, order.items[0].id, 1500)
    batch = batch_service.create_batch(env.db, env.seller, [order.id])
    batch_service.ship_batch(env.db, env.seller, batch.id)

    result = data(
        await env.call(
            "pricing", "allocate_batch_shipping", {"batch_id": batch.id}, as_user=env.seller
        )
    )
    assert result["preview_only"] is True
    assert result["chargeable_kg"] == 2
    assert sum(a["cost_krw"] for a in result["allocations"]) == result["expected_cost_krw"]
    env.db.expire_all()
    assert env.db.get(ShippingBatch, batch.id).status == "shipped"  # 沒有寫入

    denied = await env.call(
        "pricing", "allocate_batch_shipping", {"batch_id": batch.id}, as_user=env.an
    )
    assert denied.is_error
