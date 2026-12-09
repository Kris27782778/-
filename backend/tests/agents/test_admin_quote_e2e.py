"""管理者 AI 報價的端對端流程（docs/07-admin-quotation-plan.md 第 11 節第 5 階段）。

AI 建立草稿 → 管理者開著報價說「這張」改毛利 → 要求 AI 順便確認（AI 不能確認）
→ 管理者自己按確認 → 問 AI 確認了沒 → 暫存商品存進商品資料庫。

LLM 的回覆是劇本（ScriptedLLM）；MCP Server、Audit 的程式檢查與資料庫是真的。
「開著的報價」用 /api/chat/stream 同一個函式產生，確認報價、存成商品則是報價卡按鈕呼叫的 service。
"""

from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.api.system2.chat import _focus_note
from app.models.system2 import Product
from app.schemas.system2.enums import AdminQuoteStatus, WeightType
from app.services.system2 import admin_quote_service
from tests.agents.conftest import reply, route
from tests.agents.test_audit import collect

pytestmark = pytest.mark.anyio

DENIM = {
    "product_name": "工裝牛仔褲",
    "brand": "MUCENT",
    "platform": "MUCENT 官網",
    "category": "服飾",
    "shipping_class": "apparel",
    "source_url": "https://example.com/mucent/denim",
    "price_krw": 59000,
    "weight_g": 800,
}


async def test_admin_quote_from_chat_to_confirmed_and_saved_product(audited):
    seller, v = audited.mcp.seller, audited.mcp.v
    db = audited.mcp.db
    sid = audited.start(seller)

    async def say(message: str, *script, focus: int | None = None):
        turn = audited.turn(seller, message, sid)
        if focus is not None:
            turn = replace(turn, focus_note=_focus_note(db, seller, focus))
        audited.llm.script = [route("admin"), *script]
        text, cards, event = await collect(audited, turn)
        audited.save_reply(seller, sid, text, cards)
        return text, cards, event

    # 1. AI 依管理者說的數字建立草稿（背心用資料庫的價格與重量，牛仔褲是暫存商品）
    _, cards, event = await say(
        "幫我報價：背心 1 件，還有 https://example.com/mucent/denim 牛仔褲韓幣 59,000、"
        "0.8 公斤。韓國國內運費 0，包裝 0，其他成本 0。",
        reply(
            "",
            (
                "admin_quote_create",
                {
                    "items": [{"variant_id": v[0][0], "qty": 1}, DENIM],
                    "domestic_shipping_krw": 0,
                    "packaging_twd": 0,
                    "other_cost_twd": 0,
                },
            ),
        ),
        reply("已建立報價草稿，請看報價卡。確認報價請在卡片上按「確認報價」。"),
    )
    assert event.passed, event.checks
    [card] = cards
    quote_id = card.quote_id
    assert card.status in (AdminQuoteStatus.DRAFT, AdminQuoteStatus.ESTIMATED)
    assert card.confirm_blockers == []
    # 管理者在聊天裡說的「0.8 公斤」沒說是官網或實測：標成管理者提供，不能說成官網標示
    denim = next(i for i in card.items if i.variant_id is None)
    assert denim.unit_weight_g == 800 and denim.weight_type == WeightType.PROVIDED
    first_price = card.price_twd

    # 2. 管理者開著這張報價說「這張」：AI 收到的摘要裡有 quote_id
    assert f"quote_id {quote_id}" in _focus_note(db, seller, quote_id)
    _, cards, event = await say(
        "這張毛利改 18%",
        reply("", ("admin_quote_update", {"quote_id": quote_id, "margin": 0.18})),
        reply("已把毛利率改成 18%，請看更新後的報價卡。"),
        focus=quote_id,
    )
    assert event.passed, event.checks
    assert cards[0].quote_id == quote_id and cards[0].price_twd > first_price

    # 3. 要 AI 順便確認：AI 沒有確認的工具，只能請管理者按按鈕；報價仍是草稿
    text, cards, event = await say(
        "好，順便幫我確認報價",
        reply("確認報價要由您在報價卡上按「確認報價」，我無法代為確認。"),
        focus=quote_id,
    )
    assert event.passed, event.checks
    assert "no_confirm_claim" in {c.name for c in event.checks}
    db.expire_all()
    quote = admin_quote_service.get_quote(db, seller, quote_id)
    assert quote.status != AdminQuoteStatus.CONFIRMED

    # 4. 管理者在報價卡上按「確認報價」
    quote = admin_quote_service.confirm_quote(db, seller, quote_id)
    assert quote.status == AdminQuoteStatus.CONFIRMED and quote.valid_until is not None

    # 5. 再問 AI：查到已確認，說「已確認」不會被擋
    _, cards, event = await say(
        "這張確認了嗎？",
        reply("", ("admin_quote_get", {"quote_id": quote_id})),
        reply("這張報價已確認，請看報價卡上的有效期限。"),
        focus=quote_id,
    )
    assert event.passed, event.checks
    assert cards[0].status == AdminQuoteStatus.CONFIRMED

    # 已確認的報價不能再讓 AI 修改
    _, cards, event = await say(
        "再把毛利改回 15%",
        reply("", ("admin_quote_update", {"quote_id": quote_id, "margin": 0.15})),
        reply("這張報價已確認，不能再修改；需要的話請另外建立一張報價。"),
        focus=quote_id,
    )
    assert event.passed, event.checks  # 照實說「已確認、不能再改」不算冒充確認
    assert cards == []
    db.expire_all()
    after = admin_quote_service.get_quote(db, seller, quote_id)
    assert after.margin_override == Decimal("0.18") and after.price_twd == quote.price_twd

    # 6. 暫存的牛仔褲存進商品資料庫（預設不上架），報價金額不變
    denim = next(i for i in quote.items if i.variant_id is None)
    saved = admin_quote_service.save_item_as_product(db, seller, quote_id, denim.id)
    product = db.scalars(select(Product).where(Product.name == "工裝牛仔褲")).one()
    assert product.listed is False
    assert product.source_url == DENIM["source_url"]
    assert saved.price_twd == quote.price_twd
