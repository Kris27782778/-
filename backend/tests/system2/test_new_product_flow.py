"""新商品流程（docs/06 第 9 節）：資料庫沒有的商品，從詢價到可以報價、下單。

顧客查不到商品 → 送出詢價 → 管理者在待處理清單看到、建檔（官網沒有重量，用備用重量表）
→ 詢價變成已處理、顧客收到通知 → 價格還沒確認時不能報價 → 管理者確認價格
→ 顧客查得到、可以報價、建立草稿並確認下單 → 管理者審核清單看得到這筆訂單。

管理者與顧客的操作都走 REST API；查商品、報價、建立草稿在正式系統是 AI 在聊天中呼叫
MCP 工具，這裡在同一個行程裡連線同一批 MCP Server，並經過工具白名單（McpToolbox），
只是不呼叫 LLM。
"""

from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.mcp_client import AgentName, McpToolbox
from mcp_servers import order_server, pricing_server, product_server
from mcp_servers.common import ToolDeps

MCP_SECRET = "mcp-test-secret-only-for-pytest-0000"
QUERY = "Torriden 玻尿酸精華"
URL = "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo=A000000999999"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _keys(value: Any) -> set[str]:
    """巢狀 dict／list 裡所有的欄位名稱。"""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def _toolbox(api) -> McpToolbox:
    deps = ToolDeps(
        session_factory=lambda: Session(bind=api.engine, expire_on_commit=False),
        secret=MCP_SECRET,
    )
    servers = {
        "product": product_server.build_server(deps),
        "pricing": pricing_server.build_server(deps),
        "order": order_server.build_server(deps),
    }
    return McpToolbox(Settings(_env_file=None, mcp_internal_secret=MCP_SECRET), servers=servers)


@pytest.mark.anyio
async def test_new_product_from_request_to_order(api):
    customer = api.client("customer1")
    seller = api.client("admin")
    tools = _toolbox(api)

    async def call(agent: AgentName, tool: str, arguments: dict):
        return await tools.call_tool(agent, tool, arguments, actor=api.an)

    # 1. 顧客問的商品還沒建檔：AI 查不到，不能編造
    searched = await call(AgentName.QUERY, "search_products", {"query": QUERY})
    assert searched.ok and searched.data["found"] is False

    # 2. 顧客按詢價卡的「送出詢價」
    res = customer.post("/api/product-requests", json={"query_text": QUERY, "url": URL})
    assert res.status_code == 201, res.text
    request_id = res.json()["id"]
    assert res.json()["status"] == "open"

    # 3. 管理者在待處理清單看到顧客的說法與網址
    [pending] = seller.get("/api/product-requests", params={"status": "open"}).json()
    assert (pending["id"], pending["query_text"], pending["url"]) == (request_id, QUERY, URL)
    assert pending["customer_name"] == api.an.name

    # 4. 管理者建檔：官網沒有重量，從備用重量表選品項；價格先不勾確認
    estimate = seller.get("/api/weight-estimates").json()[0]
    res = seller.post(
        f"/api/product-requests/{request_id}/fulfill",
        json={
            "product": {
                "name": "玻尿酸精華 50ml",
                "brand": "Torriden",
                "platform": "Olive Young",
                "category": "美妝",
                "shipping_class": "beauty",
                "source_url": URL,
                "checked_at": "2026-12-05T10:00:00+08:00",
                "variants": [
                    {"spec": "50ml", "price_krw": 21000, "weight_estimate_id": estimate["id"]}
                ],
            }
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "fulfilled"
    product_id = res.json()["product_id"]

    # 5. 顧客看到詢價已處理，也收到通知；待處理清單清空
    [mine] = customer.get("/api/product-requests/me").json()
    assert mine["status"] == "fulfilled"
    assert mine["product_name"] == "玻尿酸精華 50ml"
    notices = customer.get("/api/notifications/me").json()
    assert notices["unread_count"] >= 1
    assert "已建檔" in notices["items"][0]["message"]
    assert seller.get("/api/product-requests", params={"status": "open"}).json() == []

    # 6. AI 查得到新商品，但價格還沒經管理者確認，不能報價
    searched = await call(AgentName.QUERY, "search_products", {"query": QUERY})
    assert searched.ok and searched.data["found"] is True
    assert searched.data["products"][0]["product_id"] == product_id
    checked = await call(
        AgentName.QUOTE, "check_variant", {"product_id": product_id, "variant": "50ml"}
    )
    assert checked.ok and checked.data["exists"] is True
    variant_id = checked.data["variant_id"]
    blocked = await call(
        AgentName.QUOTE, "calculate_quote", {"items": [{"variant_id": variant_id, "qty": 1}]}
    )
    assert not blocked.ok
    assert "價格尚待管理者確認" in blocked.error

    # 7. 管理者確認價格
    res = seller.patch(f"/api/products/variants/{variant_id}", json={"price_verified": True})
    assert res.status_code == 200, res.text
    assert res.json()["price_verified"] is True

    # 8. 可以報價：預估價、標示重量是估算，顧客看的卡片不含除數、成本、毛利
    quoted = await call(
        AgentName.QUOTE, "calculate_quote", {"items": [{"variant_id": variant_id, "qty": 2}]}
    )
    assert quoted.ok, quoted.error
    card = quoted.data["card"]
    assert card["status"] == "estimate"
    assert card["weight_is_estimated"] is True
    assert card["items"][0]["weight_type"] == "estimated"
    assert card["payment"]["price_twd"] > 0
    assert "seller_card" not in quoted.data
    assert not _keys(quoted.data) & {"divisor", "cost_twd", "cost_krw", "margin"}

    # 9. 可以下單：AI 建立草稿，顧客在確認卡按「確認下單」
    drafted = await call(
        AgentName.ORDER, "create_draft_order", {"items": [{"variant_id": variant_id, "qty": 2}]}
    )
    assert drafted.ok, drafted.error
    order_id = drafted.data["card"]["draft_order_id"]
    res = customer.post(f"/api/orders/{order_id}/confirm")
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "pending_review"

    # 10. 管理者的審核清單看得到這筆新商品的訂單
    [row] = [o for o in seller.get("/api/orders").json() if o["id"] == order_id]
    assert row["status"] == "pending_review"
    assert row["quote"]["items"][0]["product_name"] == "玻尿酸精華 50ml"
    assert row["quote"]["items"][0]["qty"] == 2
