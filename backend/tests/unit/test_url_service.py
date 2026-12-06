"""商品網址辨識：只解析網址字串，不連網（docs/08-dashboard-url-parsing-plan.md 第 2.1 節）。"""

import pytest

from app.services.system2.errors import ValidationFailed
from app.services.system2.url_service import parse_product_url

OY = "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo=A000001005333"
MSS = "https://www.musinsa.com/products/7725992"


@pytest.mark.parametrize(
    "url",
    [
        OY,
        "https://oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo=A000001005333",
        # 手機版、追蹤參數、參數順序不同
        "https://m.oliveyoung.co.kr/m/goods/getGoodsDetail.do?goodsNo=A000001005333&dispCatNo=1",
        "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?trackingCd=Best&goodsNo=A000001005333",
        "  " + OY + "  ",
        "HTTPS://WWW.OLIVEYOUNG.CO.KR/store/goods/getGoodsDetail.do?goodsNo=A000001005333",
    ],
)
def test_olive_young_urls_map_to_one_canonical_url(url):
    parsed = parse_product_url(url)
    assert parsed.platform == "Olive Young"
    assert parsed.product_code == "A000001005333"
    assert parsed.canonical_url == OY


@pytest.mark.parametrize(
    "url",
    [
        MSS,
        MSS + "/",
        MSS + "?utm_source=instagram&utm_medium=share",
        "https://musinsa.com/products/7725992#review",
        "https://m.musinsa.com/products/7725992",
        "https://www.musinsa.com/app/goods/7725992",  # 舊網址
        "https://www.musinsa.com/goods/7725992",
    ],
)
def test_musinsa_urls_map_to_one_canonical_url(url):
    parsed = parse_product_url(url)
    assert (parsed.platform, parsed.product_code, parsed.canonical_url) == (
        "MUSINSA",
        "7725992",
        MSS,
    )


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("", "請貼上商品網址"),
        ("http://www.musinsa.com/products/7725992", "https"),
        ("ftp://www.musinsa.com/products/7725992", "https"),
        ("https://www.coupang.com/vp/products/123", "只支援"),
        ("https://musinsa.com.evil.example/products/7725992", "只支援"),
        ("https://evil.example/?u=https://www.musinsa.com/products/1", "只支援"),
        ("https://127.0.0.1/products/7725992", "只支援"),
        ("https://user:pw@www.musinsa.com/products/7725992", "格式不正確"),
        ("https://www.musinsa.com:8443/products/7725992", "格式不正確"),
        ("https://www.musinsa.com:abc/products/7725992", "格式不正確"),
        ("https://www.musinsa.com/brand/mucent", "不是 MUSINSA 的商品頁"),
        ("https://www.musinsa.com/products/abc", "不是 MUSINSA 的商品頁"),
        ("https://www.oliveyoung.co.kr/store/main/main.do", "不是 Olive Young 的商品頁"),
        (
            "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo=123",
            "不是 Olive Young 的商品頁",
        ),
        (
            "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do"
            "?goodsNo=A000001005333&goodsNo=A000001004727",
            "不是 Olive Young 的商品頁",
        ),
        ("https://www.musinsa.com/products/" + "1" * 2000, "太長"),
    ],
)
def test_rejected_urls(url, message):
    with pytest.raises(ValidationFailed) as exc:
        parse_product_url(url)
    assert message in exc.value.message
