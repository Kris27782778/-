"""管理者報價與計價設定 API（docs/07-admin-quotation-plan.md 第 7 節）。

計算正確性在 tests/unit/test_admin_quote.py；這裡測權限、回應格式、錯誤碼與整個操作流程。
"""

import pytest

ADHOC = {
    "product_name": "工裝牛仔褲",
    "brand": "MUCENT",
    "platform": "MUCENT 官網",
    "category": "服飾",
    "shipping_class": "apparel",
    "source_url": "https://example.com/mucent/denim",
    "qty": 1,
}

INTERNAL_FIELDS = {"divisor_value", "total_cost_twd", "gross_profit_twd", "actual_margin"}


def _create(client, api, **extra):
    body = {"items": [{"variant_id": api.v[0][0], "qty": 1}], **extra}
    res = client.post("/api/admin-quotes", json=body)
    assert res.status_code == 201, res.text
    return res.json()


# ─────────────────────────── 權限 ───────────────────────────


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/admin-quotes"),
        ("post", "/api/admin-quotes"),
        ("get", "/api/admin-quotes/1"),
        ("patch", "/api/admin-quotes/1"),
        ("post", "/api/admin-quotes/1/items"),
        ("patch", "/api/admin-quotes/1/items/1"),
        ("delete", "/api/admin-quotes/1/items/1"),
        ("put", "/api/admin-quotes/1/items/1/final-price"),
        ("post", "/api/admin-quotes/1/confirm"),
        ("post", "/api/admin-quotes/1/cancel"),
        ("post", "/api/admin-quotes/1/items/1/save-product"),
        ("get", "/api/settings/pricing"),
        ("patch", "/api/settings/pricing"),
        ("put", "/api/settings/shipping-rates/apparel"),
        ("get", "/api/fx/divisor/history"),
    ],
)
def test_customer_is_forbidden(api, method, path):
    _create(api.client("admin"), api)
    client = api.client("customer1")
    res = getattr(client, method)(path, **({} if method in {"get", "delete"} else {"json": {}}))
    assert res.status_code == 403, (path, res.status_code, res.text)
    assert not any(field in res.text for field in INTERNAL_FIELDS)  # 錯誤訊息不含內部資料


def test_requires_login(api):
    assert api.client().get("/api/admin-quotes").status_code == 401


# ─────────────────────────── 流程 ───────────────────────────


def test_full_flow(api):
    client = api.client("admin")
    quote = _create(client, api, customer_label="小美（LINE）")
    assert quote["status"] == "estimated"
    assert quote["price_twd"] == 990
    assert quote["divisor_is_trial"] is False
    assert any("境內運費" in b for b in quote["confirm_blockers"])
    qid = quote["id"]

    # 還不能確認：額外成本尚未確認
    res = client.post(f"/api/admin-quotes/{qid}/confirm")
    assert res.status_code == 409
    assert res.json()["code"] == "cannot_quote"

    # 加一件暫存商品（沒有價格 → 草稿）
    res = client.post(f"/api/admin-quotes/{qid}/items", json=ADHOC)
    assert res.status_code == 200, res.text
    quote = res.json()
    assert quote["status"] == "draft"
    adhoc_id = quote["items"][1]["id"]

    # 補上價格與重量
    res = client.patch(
        f"/api/admin-quotes/{qid}/items/{adhoc_id}",
        json={
            "price_krw": 59000,
            "weight": {"weight_g": 800, "weight_type": "official", "weight_source": "官網"},
        },
    )
    assert res.status_code == 200, res.text
    quote = res.json()
    assert quote["status"] == "estimated"
    assert quote["price_twd"] == sum(i["line_price_twd"] for i in quote["items"])

    # 確認額外成本、改台幣運費
    res = client.patch(
        f"/api/admin-quotes/{qid}",
        json={
            "domestic_shipping_krw": 3000,
            "packaging_twd": 0,
            "other_cost_twd": 0,
            "freight_currency": "TWD",
            "freight_rate": "230",
        },
    )
    assert res.status_code == 200, res.text
    quote = res.json()
    assert quote["confirm_blockers"] == []
    assert all(i["freight_currency"] == "TWD" for i in quote["items"])

    # 自訂售價
    vest_id = quote["items"][0]["id"]
    res = client.put(
        f"/api/admin-quotes/{qid}/items/{vest_id}/final-price",
        json={"unit_price_twd": 1100, "reason": "整數好記"},
    )
    assert res.status_code == 200, res.text
    quote = res.json()
    assert quote["items"][0]["final_unit_price_twd"] == 1100
    assert quote["items"][0]["price_changes"][0]["reason"] == "整數好記"

    # 確認後不能再改
    res = client.post(f"/api/admin-quotes/{qid}/confirm")
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "confirmed"
    assert res.json()["valid_until"] is not None
    res = client.patch(f"/api/admin-quotes/{qid}", json={"packaging_twd": 10})
    assert res.status_code == 409

    # 暫存商品存進商品資料庫（預設不上架）
    res = client.post(f"/api/admin-quotes/{qid}/items/{adhoc_id}/save-product", json={})
    assert res.status_code == 200, res.text
    variant_id = res.json()["items"][1]["variant_id"]
    assert variant_id is not None
    products = api.client("customer1").get("/api/products").json()
    assert all(p["name"] != ADHOC["product_name"] for p in products)

    listing = client.get("/api/admin-quotes").json()
    assert listing[0]["id"] == qid
    assert listing[0]["item_count"] == 2
    assert client.get("/api/admin-quotes?status=confirmed").json()[0]["id"] == qid
    assert client.get("/api/admin-quotes?status=draft").json() == []


def test_below_cost_returns_dedicated_code(api):
    client = api.client("admin")
    quote = _create(client, api)
    item_id = quote["items"][0]["id"]
    path = f"/api/admin-quotes/{quote['id']}/items/{item_id}/final-price"
    res = client.put(path, json={"unit_price_twd": 500, "reason": "清庫存"})
    assert res.status_code == 409
    assert res.json()["code"] == "below_cost"
    res = client.put(
        path, json={"unit_price_twd": 500, "reason": "清庫存", "allow_below_cost": True}
    )
    assert res.status_code == 200
    assert any("低於成本" in w for w in res.json()["warnings"])


def test_trial_divisor_blocks_confirm(api):
    client = api.client("admin")
    quote = _create(client, api, divisor_value="40")
    assert quote["divisor_is_trial"] is True
    assert any("試算除數" in b for b in quote["confirm_blockers"])


def test_stale_divisor_blocks_confirm(api):
    api.make_divisor_stale()
    client = api.client("admin")
    quote = _create(client, api)
    client.patch(
        f"/api/admin-quotes/{quote['id']}",
        json={"domestic_shipping_krw": 0, "packaging_twd": 0, "other_cost_twd": 0},
    )
    res = client.post(f"/api/admin-quotes/{quote['id']}/confirm")
    assert res.status_code == 409
    assert "今天" in res.json()["message"]


def test_validation_errors(api):
    client = api.client("admin")
    assert client.post("/api/admin-quotes", json={"items": []}).status_code == 422
    bad_margin = {"items": [{"variant_id": api.v[0][0]}], "margin": "0.5"}
    assert client.post("/api/admin-quotes", json=bad_margin).status_code == 422
    no_url = {"items": [{**ADHOC, "source_url": ""}]}
    assert client.post("/api/admin-quotes", json=no_url).status_code == 422
    assert client.get("/api/admin-quotes/999").status_code == 404


# ─────────────────────────── 設定 ───────────────────────────


def test_pricing_settings(api):
    client = api.client("admin")
    settings = client.get("/api/settings/pricing").json()
    assert settings["admin_freight_twd_per_kg"] is None
    assert settings["admin_quote_valid_days"] == 3
    assert {r["shipping_class"] for r in settings["shipping_rates"]} == {
        "apparel",
        "beauty",
        "food",
    }

    res = client.patch(
        "/api/settings/pricing",
        json={"admin_freight_twd_per_kg": "230", "packaging_twd": 15, "admin_quote_valid_days": 5},
    )
    assert res.status_code == 200, res.text
    assert res.json()["admin_freight_twd_per_kg"] == "230.00"

    quote = _create(client, api)
    assert quote["items"][0]["freight_currency"] == "TWD"
    assert quote["packaging_twd"] == 15
    assert quote["valid_days"] == 5

    res = client.patch("/api/settings/pricing", json={"clear_admin_freight": True})
    assert res.json()["admin_freight_twd_per_kg"] is None

    res = client.put("/api/settings/shipping-rates/apparel", json={"krw_per_kg": 7000})
    rates = {r["shipping_class"]: r["krw_per_kg"] for r in res.json()["shipping_rates"]}
    assert rates["apparel"] == 7000


def test_divisor_history(api):
    client = api.client("admin")
    client.post("/api/fx/divisor", json={"value": "39.1", "source": "Creatrip 測試"})
    history = client.get("/api/fx/divisor/history").json()
    assert history[0]["value"] == "39.100"
    assert len(history) == 2
