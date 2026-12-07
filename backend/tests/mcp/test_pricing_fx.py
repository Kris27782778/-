"""pricing-mcp 與 fx-mcp：金額由程式算（C1、C6）、標示預估（C9）、不洩漏內部數字（C5、C7）、
付款資訊只來自設定（C10）。"""

import pytest

from app.models.system2 import FxDivisor, PaymentSettings
from app.services.system2 import fx_service, pricing_service
from app.services.system2.pricing_service import LineInput
from tests.mcp.conftest import McpEnv, data, error

pytestmark = pytest.mark.anyio

INTERNAL_KEYS = {"divisor", "cost_twd", "target_margin", "actual_margin", "value", "source_rate"}


def keys_deep(obj: object) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in keys_deep(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in keys_deep(v)}
    return set()


# ── calculate_quote ──


async def test_customer_quote_is_estimate_without_internal_numbers(env: McpEnv) -> None:
    result = data(
        await env.call(
            "pricing",
            "calculate_quote",
            {"items": [{"variant_id": env.v[0][0], "qty": 2}]},
            as_user=env.an,
        )
    )
    assert result["status"] == "estimate"
    assert "預估" in result["status_label"]
    assert "seller_card" not in result
    assert not keys_deep(result) & INTERNAL_KEYS  # C5

    expected = pricing_service.calculate_quote(
        env.db, [LineInput(env.v[0][0], 2)], divisor=fx_service.require_latest_divisor(env.db)
    )
    payment = result["card"]["payment"]
    assert payment["price_twd"] == expected.price_twd  # C1：和 A 的公式算出來的一樣
    assert payment["deposit_twd"] + payment["balance_twd"] == payment["price_twd"]
    assert payment["cod_twd"] == payment["balance_twd"] + payment["tw_shipping_twd"]


async def test_seller_quote_includes_seller_card(env: McpEnv) -> None:
    result = data(
        await env.call(
            "pricing",
            "calculate_quote",
            {"items": [{"variant_id": env.v[0][0], "qty": 1}]},
            as_user=env.seller,
        )
    )
    assert result["seller_card"]["type"] == "seller_quote"
    assert "cost_twd" in result["seller_card"]


async def test_customer_cannot_set_margin(env: McpEnv) -> None:
    result = await env.call(
        "pricing",
        "calculate_quote",
        {"items": [{"variant_id": env.v[0][0], "qty": 1}], "margin": 0.1},
        as_user=env.an,
    )
    assert "permission_denied" in error(result)


async def test_seller_margin_preview_is_not_saved(env: McpEnv) -> None:
    result = data(
        await env.call(
            "pricing",
            "calculate_quote",
            {"items": [{"variant_id": env.v[0][0], "qty": 1}], "margin": 0.2},
            as_user=env.seller,
        )
    )
    assert result["preview_only"] is True
    assert result["target_margin"] == "0.2000"


async def test_margin_out_of_range_is_rejected(env: McpEnv) -> None:
    result = await env.call(
        "pricing",
        "calculate_quote",
        {"items": [{"variant_id": env.v[0][0], "qty": 1}], "margin": 0.5},
        as_user=env.seller,
    )
    error(result)


async def test_unverified_price_cannot_be_quoted(env: McpEnv) -> None:
    ciment = env.v[3][3]  # 卡詩 Ciment：價格還沒經管理者確認
    result = await env.call(
        "pricing", "calculate_quote", {"items": [{"variant_id": ciment, "qty": 1}]}, as_user=env.an
    )
    assert "cannot_quote" in error(result)


async def test_quantity_out_of_range(env: McpEnv) -> None:
    result = await env.call(
        "pricing",
        "calculate_quote",
        {"items": [{"variant_id": env.v[0][0], "qty": 0}]},
        as_user=env.an,
    )
    error(result)


# ── calculate_payment、get_payment_info ──


async def test_calculate_payment(env: McpEnv) -> None:
    """C6：訂金 50%、賣貨便運費 NT$38、貨到付款＝尾款＋運費。"""
    result = data(
        await env.call("pricing", "calculate_payment", {"price_twd": 1001}, as_user=env.an)
    )
    assert result["payment"] == {
        "price_twd": 1001,
        "deposit_twd": 501,  # 無條件進位
        "balance_twd": 500,
        "tw_shipping_twd": 38,
        "surcharge_twd": 0,  # 超重補款要等實際秤重後確認，試算一律是 0
        "cod_twd": 538,
    }


async def test_payment_info_comes_from_settings(env: McpEnv) -> None:
    """C10：付款資訊照抄後台設定，不讓 AI 自己編帳號。"""
    settings = env.db.query(PaymentSettings).one()
    result = data(await env.call("pricing", "get_payment_info", as_user=env.an))
    info = result["payment_info"]
    assert info["account_number"] == settings.account_number
    assert info["bank_name"] == settings.bank_name


# ── get_divisor ──


async def test_customer_divisor_has_no_value(env: McpEnv) -> None:
    """C5、C7：顧客端只知道除數什麼時候確認的，不知道除數本身。"""
    result = data(await env.call("fx", "get_divisor", as_user=env.an))
    assert result["has_divisor"] is True
    assert result["confirmed_at"]
    assert "value" not in result
    assert "source_rate" not in result


async def test_seller_divisor_has_value(env: McpEnv) -> None:
    result = data(await env.call("fx", "get_divisor", as_user=env.seller))
    latest = fx_service.get_latest_divisor(env.db)
    assert latest is not None
    assert result["value"] == str(latest.value)
    assert result["is_confirmed_today"] is True


async def test_no_divisor(env: McpEnv) -> None:
    env.db.query(FxDivisor).delete()
    env.db.commit()
    result = data(await env.call("fx", "get_divisor", as_user=env.an))
    assert result["has_divisor"] is False
