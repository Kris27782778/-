"""商品網址辨識（docs/08-dashboard-url-parsing-plan.md 第 2.1 節）。

只解析網址字串本身，**不連到網站**：
- Olive Young 用機器人驗證頁擋下程式請求，MUSINSA 的 robots.txt 不允許名單外的程式
  （2026-12-06 檢查），所以不擷取頁面，也不偽裝瀏覽器繞過。
- 從網址取得平台與商品編號、產生標準網址，再到資料庫比對是不是已經建檔。
- 沒有發出任何網路請求，所以沒有 SSRF 風險；仍然只接受 https 與支援清單內的網域。

商品頁的其他資料（名稱、價格、重量）由管理者手動輸入，或貼上頁面文字整理（第 2.2 節）。
"""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from sqlalchemy.orm import Session

from app.models.system2 import Product
from app.services.system2 import product_service
from app.services.system2.errors import ValidationFailed

MAX_URL_LENGTH = 2000

# 為什麼不擷取頁面：照實告訴管理者與 AI，不假裝取得了資料
FETCH_NOT_ALLOWED = "此網站不允許程式擷取商品頁，請手動輸入商品資料或貼上頁面文字"


@dataclass(frozen=True)
class _Platform:
    name: str  # 和 products.platform 相同的寫法
    hosts: frozenset[str]
    canonical: str  # 標準網址的格式，{code} 換成商品編號


OLIVE_YOUNG = _Platform(
    "Olive Young",
    frozenset({"oliveyoung.co.kr", "www.oliveyoung.co.kr", "m.oliveyoung.co.kr"}),
    "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo={code}",
)
MUSINSA = _Platform(
    "MUSINSA",
    frozenset({"musinsa.com", "www.musinsa.com", "m.musinsa.com"}),
    "https://www.musinsa.com/products/{code}",
)
PLATFORMS = (OLIVE_YOUNG, MUSINSA)

# Olive Young 商品編號：A 加 12 位數字，例如 A000001005333
_OY_CODE = re.compile(r"A\d{12}")
# Olive Young 商品頁：電腦版 /store/goods/…、手機版 /m/goods/…
_OY_PATHS = {"/store/goods/getGoodsDetail.do", "/m/goods/getGoodsDetail.do"}
# MUSINSA 商品頁：/products/7725992；舊網址 /app/goods/7725992、/goods/7725992
_MUSINSA_PATH = re.compile(r"^/(?:products|app/goods|goods)/(\d{1,12})/?$")


@dataclass(frozen=True)
class ParsedUrl:
    platform: str
    product_code: str
    canonical_url: str


def _reject(message: str, url: str) -> ValidationFailed:
    return ValidationFailed(message, url=url[:200])


def parse_product_url(url: str) -> ParsedUrl:
    """把商品網址轉成平台、商品編號與標準網址（去掉追蹤參數、手機版網域）。不連網。"""
    url = (url or "").strip()
    if not url:
        raise _reject("請貼上商品網址", url)
    if len(url) > MAX_URL_LENGTH:
        raise _reject("網址太長", url)
    try:
        parts = urlsplit(url)
        port = parts.port  # 格式錯誤的 port 會在這裡丟出 ValueError
    except ValueError:
        raise _reject("網址格式不正確", url) from None
    if parts.scheme.lower() != "https":
        raise _reject("只接受 https 開頭的商品網址", url)
    if parts.username is not None or parts.password is not None or port is not None:
        raise _reject("網址格式不正確", url)
    host = (parts.hostname or "").lower().rstrip(".")
    platform = next((p for p in PLATFORMS if host in p.hosts), None)
    if platform is None:
        names = "、".join(p.name for p in PLATFORMS)
        raise _reject(f"目前只支援 {names} 的商品網址", url)

    code = None
    if platform is OLIVE_YOUNG and parts.path in _OY_PATHS:
        values = parse_qs(parts.query).get("goodsNo", [])
        if len(values) == 1 and _OY_CODE.fullmatch(values[0]):
            code = values[0]
    elif platform is MUSINSA:
        match = _MUSINSA_PATH.match(parts.path)
        if match:
            code = match.group(1)
    if code is None:
        raise _reject(f"這不是 {platform.name} 的商品頁網址，請貼上單一商品的頁面", url)
    return ParsedUrl(platform.name, code, platform.canonical.format(code=code))


def canonical_or_original(url: str) -> str:
    """支援的商品網址換成標準網址（去掉 utm_source 等追蹤參數，可能帶有顧客的分享來源）；
    其他網址原樣保留。由程式計算，不經過 LLM。"""
    try:
        return parse_product_url(url).canonical_url
    except ValidationFailed:
        return url


def _same_product(source_url: str, parsed: ParsedUrl) -> bool:
    try:
        known = parse_product_url(source_url)
    except ValidationFailed:  # 其他網站或手動輸入的網址
        return False
    return (known.platform, known.product_code) == (parsed.platform, parsed.product_code)


def find_product(db: Session, parsed: ParsedUrl, *, listed_only: bool) -> Product | None:
    """資料庫裡來源網址指向同一個商品的那筆。顧客端只找已上架的（下架和沒建檔回覆相同）。

    商品不多（2026-12 約二十幾筆），逐筆解析 source_url 比對，一次不到 1 毫秒。商品到幾百筆
    以上時，再新增 products.source_key 欄位（平台＋商品編號）與索引，建檔時寫入，這裡改成查索引
    （需要 migration，見 docs/08 第 9 節）。
    """
    for product in product_service.list_products(db, listed_only=listed_only):
        if _same_product(product.source_url, parsed):
            return product
    return None
