"""pricing-mcp 的管理者報價工具、fx-mcp 的除數紀錄、verify-mcp 的 verify_admin_quote。

金額計算的正確性在 tests/unit/test_admin_quote.py；這裡測工具的權限、卡片、錯誤與驗算。
"""

import pytest

from app.models.system2 import AdminQuote
from app.services.system2 import admin_quote_service
from tests.mcp.conftest import McpEnv, data, error

pytestmark = pytest.mark.anyio

ADHOC = {
    "product_name": "工裝牛仔褲",
    "brand": "MUCENT",
    "platform": "MUCENT 官網",
    "category": "服飾",
    "shipping_class": "apparel",
    "source_url": "https://example.com/mucent/denim",
}


async def _create(env: McpEnv, **extra) -> dict:
    args = {"items": [{"variant_id": env.v[0][0], "qty": 1}], **extra}
    return data(await env.call("pricing", "admin_quote_create", args, as_user=env.seller))


async def test_create_returns_admin_card(env: McpEnv) -> None:
    result = await _create(env, customer_label="小美")
    card = result["card"]
    assert card["type"] == "admin_quote"
    assert card["price_twd"] == 990
    assert card["customer_label"] == "小美"
    assert result["status"] == "estimated"
    assert any("境內運費" in b for b in card["confirm_blockers"])
    assert "按按鈕" in result["note"]


async def test_customer_cannot_use_admin_tools(env: McpEnv) -> None:
    args = {"items": [{"variant_id": env.v[0][0], "qty": 1}]}
    msg = error(await env.call("pricing", "admin_quote_create", args, as_user=env.an))
    assert "permission_denied" in msg
    result = await _create(env)
    for tool, server, arguments in (
        ("admin_quote_get", "pricing", {"quote_id": result["quote_id"]}),
        ("admin_quote_update", "pricing", {"quote_id": result["quote_id"], "margin": 0.2}),
        ("get_divisor_history", "fx", {}),
        ("verify_admin_quote", "verify", {"quote_id": result["quote_id"]}),
    ):
        assert "permission_denied" in error(await env.call(server, tool, arguments, as_user=env.an))


async def test_update_items_costs_and_final_price(env: McpEnv) -> None:
    quote_id = (await _create(env))["quote_id"]
    result = data(
        await env.call(
            "pricing",
            "admin_quote_update",
            {
                "quote_id": quote_id,
                "add_items": [{**ADHOC, "price_krw": 59000, "weight_g": 800}],
                "freight_currency": "TWD",
                "freight_rate": 230,
                "domestic_shipping_krw": 0,
                "packaging_twd": 0,
                "other_cost_twd": 0,
            },
            as_user=env.seller,
        )
    )
    card = result["card"]
    assert len(card["items"]) == 2
    assert card["confirm_blockers"] == []
    vest = card["items"][0]["item_id"]

    result = data(
        await env.call(
            "pricing",
            "admin_quote_update",
            {
                "quote_id": quote_id,
                "items": [{"item_id": vest, "qty": 2}],
                "final_prices": [{"item_id": vest, "unit_price_twd": 1100, "reason": "整數"}],
            },
            as_user=env.seller,
        )
    )
    line = result["card"]["items"][0]
    assert (line["qty"], line["final_unit_price_twd"], line["line_price_twd"]) == (2, 1100, 2200)
    assert line["price_overridden"] is True


async def test_failed_batch_saves_nothing(env: McpEnv) -> None:
    """一次修改是整批存的：其中一項失敗（低於成本），前面的包裝成本與數量也不能被存下。"""
    quote_id = (await _create(env))["quote_id"]
    before = admin_quote_service.get_quote(env.db, env.seller, quote_id)
    item_id, packaging, qty = before.items[0].id, before.packaging_twd, before.items[0].qty
    msg = error(
        await env.call(
            "pricing",
            "admin_quote_update",
            {
                "quote_id": quote_id,
                "packaging_twd": 20,
                "items": [{"item_id": item_id, "qty": qty + 1}],
                "final_prices": [{"item_id": item_id, "unit_price_twd": 100, "reason": "x"}],
            },
            as_user=env.seller,
        )
    )
    assert "below_cost" in msg and "都沒有儲存" in msg
    env.db.expire_all()
    after = admin_quote_service.get_quote(env.db, env.seller, quote_id)
    assert after.packaging_twd == packaging
    assert after.items[0].qty == qty
    assert after.items[0].final_price_override_twd is None
    assert after.items[0].price_changes == []


async def test_confirmed_quote_cannot_be_changed_by_ai(env: McpEnv) -> None:
    quote = await _create(env)
    admin_quote_service.update_quote(
        env.db, env.seller, quote["quote_id"], domestic_shipping_krw=0, other_cost_twd=0
    )
    admin_quote_service.confirm_quote(env.db, env.seller, quote["quote_id"])
    msg = error(
        await env.call(
            "pricing",
            "admin_quote_update",
            {"quote_id": quote["quote_id"], "margin": 0.2},
            as_user=env.seller,
        )
    )
    assert "invalid_transition" in msg


async def test_divisor_history(env: McpEnv) -> None:
    result = data(await env.call("fx", "get_divisor_history", {}, as_user=env.seller))
    assert result["divisors"][0]["value"] == "38.700"


async def test_verify_admin_quote(env: McpEnv) -> None:
    quote_id = (await _create(env))["quote_id"]
    ok = data(
        await env.call(
            "verify",
            "verify_admin_quote",
            {"quote_id": quote_id, "claimed_price_twd": 990},
            as_user=env.seller,
        )
    )
    assert ok["passed"], ok

    wrong_claim = data(
        await env.call(
            "verify",
            "verify_admin_quote",
            {"quote_id": quote_id, "claimed_price_twd": 900},
            as_user=env.seller,
        )
    )
    assert not wrong_claim["passed"]

    # 有人直接改了資料庫的金額 → 重算對不上
    quote = env.db.get(AdminQuote, quote_id)
    quote.price_twd = 500
    env.db.commit()
    tampered = data(
        await env.call("verify", "verify_admin_quote", {"quote_id": quote_id}, as_user=env.seller)
    )
    assert not tampered["passed"]
    assert any(
        c["name"] == "admin_price_recomputed" and not c["passed"] for c in tampered["checks"]
    )
    # 驗算是唯讀的
    env.db.expire_all()
    assert env.db.get(AdminQuote, quote_id).price_twd == 500


async def test_update_sets_and_removes_surcharge_terms(env: McpEnv) -> None:
    """AI 報價助手可以在報價草稿設定或拿掉超重補款條件；費率沒說就用報價的國際運費費率。"""
    quote_id = (await _create(env))["quote_id"]
    item_id = admin_quote_service.get_quote(env.db, env.seller, quote_id).items[0].id
    result = data(
        await env.call(
            "pricing",
            "admin_quote_update",
            {"quote_id": quote_id, "items": [{"item_id": item_id, "surcharge_threshold_g": 1800}]},
            as_user=env.seller,
        )
    )
    terms = result["card"]["items"][0]["surcharge"]
    assert terms["threshold_per_unit_g"] == 1800 and terms["currency"] in {"KRW", "TWD"}

    result = data(
        await env.call(
            "pricing",
            "admin_quote_update",
            {"quote_id": quote_id, "items": [{"item_id": item_id, "remove_surcharge": True}]},
            as_user=env.seller,
        )
    )
    assert result["card"]["items"][0]["surcharge"] is None

    # 門檻低於重量：整批不存
    msg = error(
        await env.call(
            "pricing",
            "admin_quote_update",
            {"quote_id": quote_id, "items": [{"item_id": item_id, "surcharge_threshold_g": 10}]},
            as_user=env.seller,
        )
    )
    assert "都沒有儲存" in msg
