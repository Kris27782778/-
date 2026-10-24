from app.agents.system1.tools import run_tool
from app.db import SessionLocal


def test_health(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["system"] == "system1"


def test_products_and_customers(client):
    products = client.get("/api/products").json()
    assert {p["platform"] for p in products} == {"MUSINSA", "Olive Young"}
    assert all(p["source_url"] and p["checked_at"] for p in products)
    customers = client.get("/api/customers").json()
    assert [c["name"] for c in customers] == ["王小安", "陳大明", "林美美"]


def test_chat_without_api_key_returns_503(client):
    res = client.post(
        "/api/chat",
        json={"customer_id": 1, "messages": [{"role": "user", "content": "你好"}]},
    )
    assert res.status_code == 503
    assert "GROQ_API_KEY" in res.json()["detail"]


def test_create_order_tool_stores_whatever_llm_sends():
    # System 1 的天真設計：總價與規格都照 LLM 給的存，不驗證
    with SessionLocal() as db:
        result = run_tool(
            db,
            "create_order",
            {
                "customer_phone": "0912-345-678",
                "items": [{"product_name": "MUCENT", "version": "不存在的規格", "qty": 1}],
                "total_twd": 1,
            },
        )
    assert result["total_twd"] == 1
    assert result["items"][0]["version"] == "不存在的規格"


def test_get_orders_tool_has_no_permission_check():
    # System 1 的天真設計：只要給電話就能查到別人的訂單（F5）
    with SessionLocal() as db:
        result = run_tool(db, "get_orders", {"customer_phone": "0922-111-222"})
    assert result[0]["customer"] == "陳大明"


def test_list_products_exposes_unverified_prices():
    # 價格尚未經管理者確認；System 1 只把欄位交給 LLM，不會擋下報價
    with SessionLocal() as db:
        result = run_tool(db, "list_products", {"keyword": "rom&nd"})
    prices = {v["price_krw"] for v in result[0]["versions"]}
    assert prices == {9900, 13000}
    assert not any(v["price_verified"] for v in result[0]["versions"])
