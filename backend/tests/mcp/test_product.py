"""product-mcp：模糊搜尋（System 1 有 20/40 查不到）、規格檢查（C2）、重量標示（C3）。"""

import pytest

from app.models.system2 import ProductVariant
from app.schemas.system2.enums import ShippingClass
from app.services.system2 import product_service
from app.services.system2.product_service import VariantInput
from mcp_servers.product_server import match_score, normalize
from tests.mcp.conftest import McpEnv, data, error

pytestmark = pytest.mark.anyio


async def search(env: McpEnv, query: str) -> dict:
    return data(await env.call("product", "search_products", {"query": query}, as_user=env.an))


# ── 搜尋 ──


@pytest.mark.parametrize(
    ("query", "expected_brand", "expected_name_part"),
    [
        ("MUCENT 背心", "MUCENT", "背心"),
        ("mucent背心", "MUCENT", "背心"),  # 沒有空格、大小寫不同
        ("ＭＵＣＥＮＴ 外套", "MUCENT", "外套"),  # 全形
        ("mucnet 外套", "MUCENT", "外套"),  # 品牌拼錯
        ("Kerastase", "Kérastase", "護髮"),  # 沒打重音符號
        ("rom&nd 唇釉", "rom&nd", "唇釉"),
        ("唇釉 05", "rom&nd", "唇釉"),  # 品名加規格
    ],
)
async def test_search_finds_product(
    env: McpEnv, query: str, expected_brand: str, expected_name_part: str
) -> None:
    result = await search(env, query)
    assert result["found"] is True
    top = result["products"][0]
    assert top["brand"] == expected_brand
    assert expected_name_part in top["name"]
    assert top["source_url"].startswith("http")  # 憲法第三條第 6 款：標明來源
    assert top["checked_at"]


async def test_search_not_found_returns_no_made_up_product(env: McpEnv) -> None:
    result = await search(env, "Olive Young 洗面乳")
    assert result["found"] is False
    assert "products" not in result
    assert "詢價" in result["message"]


async def test_new_product_is_searchable_immediately(env: McpEnv) -> None:
    product_service.create_product(
        env.db,
        env.seller,
        name="Round Lab 獨島防曬乳",
        brand="Round Lab",
        platform="Olive Young",
        category="韓國美妝／防曬",
        shipping_class=ShippingClass.BEAUTY,
        source_url="https://global.oliveyoung.com/product/detail?prdtNo=TEST",
        variants=[VariantInput(spec="50ml", price_krw=19000, weight_g=80, price_verified=True)],
    )
    result = await search(env, "防曬乳")
    assert result["found"] is True
    assert result["products"][0]["brand"] == "Round Lab"


async def test_search_rejects_empty_query(env: McpEnv) -> None:
    result = await env.call("product", "search_products", {"query": ""}, as_user=env.an)
    error(result)


def test_match_score_basics() -> None:
    assert normalize("Kérastase") == "kerastase"
    assert match_score("MUCENT 背心", "MUCENT Dyon 金屬愛心 Logo 無袖背心") == 1.0
    assert match_score("防曬乳", "MUCENT Dyon 金屬愛心 Logo 無袖背心") == 0.0


# ── 規格 ──


async def test_get_variants_marks_estimated_weight_and_unverified_price(env: McpEnv) -> None:
    product_id = (await search(env, "Kerastase"))["products"][0]["product_id"]
    result = data(
        await env.call("product", "get_variants", {"product_id": product_id}, as_user=env.an)
    )
    by_spec = {v["spec"]: v for v in result["variants"]}
    genesis = by_spec["[單品] Genesis 熱活髮乳 150ml"]
    assert genesis["quotable"] is True
    assert genesis["weight_is_estimated"] is True  # C3：估算要照實標示
    assert genesis["weight_source"]
    ciment = by_spec["[單品] Ciment 熱活髮乳 150ml"]
    assert ciment["price_verified"] is False
    assert ciment["quotable"] is False
    assert "確認" in ciment["not_quotable_reason"]


async def test_get_variants_unknown_product(env: McpEnv) -> None:
    result = await env.call("product", "get_variants", {"product_id": 999}, as_user=env.an)
    assert "not_found" in error(result)


async def check(env: McpEnv, product_index: int, variant: str) -> dict:
    product_id = env.db.get(ProductVariant, env.v[product_index][0]).product_id
    return data(
        await env.call(
            "product",
            "check_variant",
            {"product_id": product_id, "variant": variant},
            as_user=env.an,
        )
    )


async def test_check_variant_exists(env: McpEnv) -> None:
    result = await check(env, 0, "black")
    assert result["exists"] is True
    assert result["variant_id"] == env.v[0][0]
    assert result["quotable"] is True


async def test_check_variant_reports_stock_as_confirmed_by_seller(env: McpEnv) -> None:
    """庫存只能照管理者確認的狀態說（docs/11 第 2.4 節）。"""
    result = await check(env, 0, "black")
    assert result["stock_status"] == "unknown"
    assert result["stock_checked_at"] is None
    assert "不可說有貨" in result["stock_note"]

    product_service.update_variant(env.db, env.seller, env.v[0][0], stock_status="out_of_stock")
    result = await check(env, 0, "black")
    assert result["stock_status"] == "out_of_stock"
    assert result["stock_checked_at"]
    assert "不能" in result["stock_note"]


async def test_check_variant_by_shade_number(env: McpEnv) -> None:
    result = await check(env, 2, "05號")
    assert result["exists"] is True
    assert result["spec"] == "05 Jujube"


async def test_check_variant_that_does_not_exist(env: McpEnv) -> None:
    """C2：不存在的色號不能被當成存在，要回傳候選讓 AI 反問。"""
    result = await check(env, 0, "Purple")
    assert result["exists"] is False
    assert result["ambiguous"] is False
    assert "Black / FREE" in result["candidates"]


async def test_check_variant_ambiguous(env: McpEnv) -> None:
    result = await check(env, 2, "酷洛米組")
    assert result["exists"] is False
    assert result["ambiguous"] is True
    assert len(result["candidates"]) == 2


# ── 下架（2026-12-06）：AI 查不到、不能報價 ──


def _delist(env: McpEnv, product_index: int) -> int:
    product_id = env.db.get(ProductVariant, env.v[product_index][0]).product_id
    product_service.update_product(env.db, env.seller, product_id, listed=False)
    return product_id


async def test_delisted_product_not_searchable(env: McpEnv) -> None:
    _delist(env, 2)
    result = await search(env, "rom&nd 唇釉")
    assert all(p["brand"] != "rom&nd" for p in result.get("products", []))
    assert all(p["brand"] != "rom&nd" for p in result.get("candidates", []))


async def test_delisted_product_variants_not_found(env: McpEnv) -> None:
    product_id = _delist(env, 2)
    for tool, args in (
        ("get_variants", {"product_id": product_id}),
        ("check_variant", {"product_id": product_id, "variant": "05"}),
    ):
        message = error(await env.call("product", tool, args, as_user=env.an))
        assert "找不到這個商品" in message


async def test_customer_cannot_quote_delisted_product(env: McpEnv) -> None:
    _delist(env, 2)
    items = [{"variant_id": env.v[2][0], "qty": 1}]
    message = error(await env.call("pricing", "calculate_quote", {"items": items}, as_user=env.an))
    assert "下架" in message
    # 管理者處理既有訂單時仍可以試算
    data(await env.call("pricing", "calculate_quote", {"items": items}, as_user=env.seller))


# ── 網址辨識（parse_url）：不連網，只認資料庫已建檔的商品 ──

VEST_URL = "https://www.musinsa.com/products/5961411?utm_source=share"  # seed 的 MUCENT 背心
ROMND_URL = "https://m.oliveyoung.co.kr/m/goods/getGoodsDetail.do?goodsNo=A000000241210"


async def parse(env: McpEnv, url: str, user=None):
    return await env.call("product", "parse_url", {"url": url}, as_user=user or env.an)


async def test_parse_url_finds_product_in_database(env: McpEnv) -> None:
    result = data(await parse(env, VEST_URL))
    assert result["platform"] == "MUSINSA"
    assert result["canonical_url"] == "https://www.musinsa.com/products/5961411"
    assert result["fetched"] is False  # 不擷取網頁，照實標示
    assert result["in_database"] is True
    assert "背心" in result["product"]["name"]
    assert result["variants"] and all("variant_id" in v for v in result["variants"])
    assert "listed" not in result["product"]  # 顧客看不到上架欄位


async def test_parse_url_unknown_product_has_no_made_up_data(env: McpEnv) -> None:
    result = data(await parse(env, "https://www.musinsa.com/products/999999"))
    assert result["in_database"] is False
    assert "product" not in result and "variants" not in result
    assert "不允許程式擷取" in result["fetch_reason"]


async def test_parse_url_hides_delisted_product_from_customer_only(env: McpEnv) -> None:
    romnd = next(p for p in product_service.list_products(env.db) if p.brand == "rom&nd")
    product_service.update_product(env.db, env.seller, romnd.id, listed=False)

    assert data(await parse(env, ROMND_URL))["in_database"] is False
    seen = data(await parse(env, ROMND_URL, env.seller))
    assert seen["in_database"] is True
    assert seen["product"]["listed"] is False


async def test_parse_url_rejects_other_sites(env: McpEnv) -> None:
    assert "只支援" in error(await parse(env, "https://127.0.0.1/products/1"))
