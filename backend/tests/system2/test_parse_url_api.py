"""POST /api/products/parse-url：新增商品表單的「辨識網址」。只解析網址，不連到網站。"""

from app.services.system2 import product_service

VEST = "https://m.musinsa.com/products/5961411?utm_source=share"


def test_recognizes_existing_product_including_delisted(api):
    vest = next(p for p in product_service.list_products(api.db) if "5961411" in p.source_url)
    product_service.update_product(api.db, api.seller, vest.id, listed=False)

    res = api.client("admin").post("/api/products/parse-url", json={"url": VEST})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["canonical_url"] == "https://www.musinsa.com/products/5961411"
    assert body["fetched"] is False
    assert body["product"]["id"] == vest.id
    assert body["product"]["listed"] is False  # 管理者看得到下架的，避免重複建檔


def test_unknown_product(api):
    url = "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo=A000000999999"
    body = api.client("admin").post("/api/products/parse-url", json={"url": url}).json()
    assert body["platform"] == "Olive Young"
    assert body["product_code"] == "A000000999999"
    assert body["product"] is None
    assert "不允許程式擷取" in body["fetch_reason"]


def test_invalid_url_and_permissions(api):
    admin = api.client("admin")
    res = admin.post("/api/products/parse-url", json={"url": "http://www.musinsa.com/products/1"})
    assert res.status_code == 422
    assert "https" in res.json()["message"]
    assert admin.post("/api/products/parse-url", json={"url": ""}).status_code == 422
    customer = api.client("customer1")
    assert customer.post("/api/products/parse-url", json={"url": VEST}).status_code == 403
    assert api.client().post("/api/products/parse-url", json={"url": VEST}).status_code == 401
