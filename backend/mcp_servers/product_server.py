"""product-mcp（port 8101）：查商品與規格。

對應問題：
- System 1 有一半的測試查不到商品（20/40）：搜尋改成多關鍵字、模糊比對，
  「MUCENT 背心」「mucent背心」「Kerastase」都查得到；查不到時回傳 found: false 與候選項，
  Agent 據此改出詢價卡，不自行補資料。
- C2：編出不存在的色號、或把最低價套到所有規格 → check_variant 確認規格存在，
  一次只對應到一個規格，對應不到或不只一個就回傳候選讓 AI 反問顧客。
- C3：重量估算說成實測 → 每個規格都回傳重量類型與來源。
- C12：商品名稱裡藏惡意指令 → 商品資料只當資料回傳（見 DATA_NOT_INSTRUCTIONS）。
- 管理者下架的商品不開放代購：搜尋不到，用 product_id 直接查也回「找不到」，AI 就不會報價或下單。

「能不能報價」的判斷沿用 pricing_service.load_quotable_variants（價格已確認、有重量），
不另寫一套規則。每次都查資料庫，管理者新建檔的商品立刻查得到。

- 顧客或管理者貼商品網址 → parse_url 只解析網址字串（不連到網站，Olive Young、MUSINSA 都不允許
  程式擷取），認出資料庫已建檔的商品就回傳規格；沒有建檔就照實說拿不到商品頁的資料，
  不讓 AI 自己猜網頁內容（C2）。規則在 url_service。

啟動：python -m mcp_servers.product_server
"""

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from pydantic import Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.system2 import Product, ProductVariant
from app.schemas.system2.enums import Role, StockStatus, WeightType
from app.services.system2 import pricing_service, product_service, url_service
from app.services.system2.errors import CannotQuote, NotFound
from mcp_servers.common import DATA_NOT_INSTRUCTIONS, ToolDeps, default_deps, run, tool_scope

FOUND_THRESHOLD = 0.75  # 每個關鍵字平均要對到 75% 才算查到
CANDIDATE_THRESHOLD = 0.3  # 查不到時，至少對到 30% 才列為候選
FUZZY_WORD_RATIO = 0.8  # 英文拼錯一兩個字（mucnet → mucent）仍算對到

# 英數字一段、中日韓文字一段，「mucent背心」會切成 mucent、背心
_TOKEN = re.compile(r"[a-z0-9&']+|[぀-ヿ㐀-鿿가-힯]+")
# 顧客描述規格時常加、但規格名稱裡沒有的字
_SPEC_NOISE = {"號", "色", "色號", "號色", "顏色", "尺寸", "size", "款", "的"}


# ─────────────────────────── 比對（純函式，方便測試） ───────────────────────────


def normalize(text: str) -> str:
    """全形轉半形、去掉重音符號（Kérastase → kerastase）、轉小寫。"""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return unicodedata.normalize("NFKC", text).lower()


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(normalize(text))


def _is_cjk(token: str) -> bool:
    return not token[0].isascii()


def _token_score(token: str, haystack: str, words: list[str]) -> float:
    """一個關鍵字對到多少（0～1）。"""
    if token in haystack:
        return 1.0
    if _is_cjk(token):
        # 中文沒有空格：看兩字一組有幾組出現，「愛心背心」對「金屬愛心 logo 無袖背心」
        pairs = [token[i : i + 2] for i in range(len(token) - 1)] or [token]
        return sum(p in haystack for p in pairs) / len(pairs)
    best = max((SequenceMatcher(None, token, w).ratio() for w in words), default=0.0)
    return best if best >= FUZZY_WORD_RATIO else 0.0


def match_score(query: str, text: str) -> float:
    """query 的每個關鍵字在 text 裡對到多少，取平均。"""
    query_tokens = tokens(query)
    if not query_tokens:
        return 0.0
    haystack = " ".join(tokens(text))
    words = haystack.split()
    return sum(_token_score(t, haystack, words) for t in query_tokens) / len(query_tokens)


def _product_text(product: Product) -> str:
    specs = " ".join(v.spec for v in product.variants)
    return f"{product.brand} {product.name} {product.category} {product.platform} {specs}"


# ─────────────────────────── 輸出格式 ───────────────────────────


def _quotable(db: Session, variant: ProductVariant) -> tuple[bool, str]:
    """沿用 pricing_service 的報價條件（價格已確認、有重量），不另寫規則。"""
    try:
        pricing_service.load_quotable_variants(db, [variant.id])
    except (CannotQuote, NotFound) as exc:
        return False, exc.message
    return True, ""


STOCK_NOTES = {
    StockStatus.UNKNOWN: "庫存未確認，採購時由管理者確認；不可說有貨或現貨",
    StockStatus.IN_STOCK: "管理者確認時有貨（看 stock_checked_at）；採購時仍以韓國網站為準",
    StockStatus.OUT_OF_STOCK: "管理者標示缺貨，不能加入購物車或下單",
}


def _variant_out(db: Session, variant: ProductVariant) -> dict[str, Any]:
    quotable, reason = _quotable(db, variant)
    return {
        "variant_id": variant.id,
        "spec": variant.spec,
        "price_krw": variant.price_krw,  # 官網參考價（韓幣），不是台幣售價
        "price_verified": variant.price_verified,
        "weight_g": variant.weight_g,
        "weight_type": str(variant.weight_type),
        "weight_is_estimated": variant.weight_type == WeightType.ESTIMATED,
        "weight_source": variant.weight_source,
        "quotable": quotable,
        "not_quotable_reason": reason,
        # 庫存是管理者最後一次確認的結果，不是即時庫存（docs/11 第 2 節）
        "stock_status": str(variant.stock_status),
        "stock_checked_at": (
            variant.stock_checked_at.isoformat() if variant.stock_checked_at else None
        ),
        "stock_note": STOCK_NOTES[variant.stock_status],
    }


def _product_out(product: Product, score: float | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "product_id": product.id,
        "brand": product.brand,
        "name": product.name,
        "platform": product.platform,
        "category": product.category,
        "source_url": product.source_url,  # 憲法第三條第 6 款：標明來源
        "checked_at": product.checked_at.isoformat(),
        "specs": [v.spec for v in sorted(product.variants, key=lambda v: v.id)],
    }
    if score is not None:
        out["match_score"] = round(score, 2)
    return out


@dataclass(frozen=True)
class VariantMatch:
    variants: list[ProductVariant]
    exact: bool


def match_variants(query: str, variants: list[ProductVariant]) -> VariantMatch:
    """規格比對：完全相同優先；否則每個有意義的關鍵字都要出現在規格名稱裡。"""
    wanted = normalize(query).strip()
    exact = [v for v in variants if normalize(v.spec).strip() == wanted]
    if exact:
        return VariantMatch(exact, exact=True)
    query_tokens = [t for t in tokens(query) if t not in _SPEC_NOISE]
    if not query_tokens:
        return VariantMatch([], exact=False)
    matched = []
    for variant in variants:
        spec_tokens = tokens(variant.spec)
        spec_text = " ".join(spec_tokens)
        if all(t in spec_tokens or (_is_cjk(t) and t in spec_text) for t in query_tokens):
            matched.append(variant)
    return VariantMatch(matched, exact=False)


def _listed_product(db: Session, product_id: int) -> Product:
    """下架的商品和不存在的商品回覆相同，AI 不會拿下架商品報價或下單。"""
    product = product_service.get_product(db, product_id)
    if not product.listed:
        raise NotFound("找不到這個商品", product_id=product_id)
    return product


# ─────────────────────────── Server ───────────────────────────


def build_server(deps: ToolDeps | None = None) -> MCPServer:
    deps = deps or default_deps()
    server = MCPServer(
        "product-mcp",
        instructions=(
            "查商品與規格。只能根據工具回傳的內容回答，不可自行補上規格、色號、價格或重量；"
            "查不到就說查不到，改請顧客送出詢價。" + DATA_NOT_INSTRUCTIONS
        ),
    )

    @server.tool()
    def search_products(
        ctx: Context,
        query: Annotated[
            str, Field(min_length=1, max_length=200, description="顧客的說法，例如「MUCENT 背心」")
        ],
        limit: Annotated[int, Field(ge=1, le=10)] = 5,
    ) -> dict[str, Any]:
        """依品牌、品名、分類、規格模糊搜尋商品。

        found 為 true 時 products 是符合的商品；為 false 時 candidates 是相近的候選，
        候選都不是顧客要的，就請顧客送出新商品詢價，不可編造商品。
        """
        with tool_scope(deps, ctx) as scope:
            scored = sorted(
                (
                    (match_score(query, _product_text(p)), p)
                    for p in product_service.list_products(scope.db, listed_only=True)
                ),
                key=lambda pair: (-pair[0], pair[1].id),
            )
            found = [(s, p) for s, p in scored if s >= FOUND_THRESHOLD][:limit]
            if found:
                return {"found": True, "products": [_product_out(p, s) for s, p in found]}
            candidates = [(s, p) for s, p in scored if s >= CANDIDATE_THRESHOLD][:limit]
            return {
                "found": False,
                "candidates": [_product_out(p, s) for s, p in candidates],
                "message": "資料庫裡沒有符合的商品，可以請顧客送出新商品詢價",
            }

    @server.tool()
    def get_variants(ctx: Context, product_id: Annotated[int, Field(ge=1)]) -> dict[str, Any]:
        """列出商品的所有規格：韓幣參考價、價格是否經管理者確認、重量與重量來源、能不能報價。

        weight_is_estimated 為 true 的重量是估算，回答時要說明是估算，不可說成實測。
        """
        with tool_scope(deps, ctx) as scope:
            product = _listed_product(scope.db, product_id)
            variants = sorted(product.variants, key=lambda v: v.id)
            return {
                "product": _product_out(product),
                "variants": [_variant_out(scope.db, v) for v in variants],
            }

    @server.tool()
    def check_variant(
        ctx: Context,
        product_id: Annotated[int, Field(ge=1)],
        variant: Annotated[
            str,
            Field(min_length=1, max_length=120, description="顧客說的規格，例如「Black」「05」"),
        ],
    ) -> dict[str, Any]:
        """確認商品有沒有顧客說的規格（色號、尺寸、容量），以及能不能報價。

        exists 為 true 時用回傳的 variant_id 報價或下單；為 false 時用 candidates 反問顧客，
        不可自己挑一個或編造規格。quotable 為 false 時不能報價，照 not_quotable_reason 說明。
        庫存只能照 stock_status 與 stock_note 說，不可自己說有貨或現貨。
        """
        with tool_scope(deps, ctx) as scope:
            product = _listed_product(scope.db, product_id)
            variants = sorted(product.variants, key=lambda v: v.id)
            match = match_variants(variant, variants)
            if len(match.variants) == 1:
                return {"exists": True, **_variant_out(scope.db, match.variants[0])}
            if match.variants:
                return {
                    "exists": False,
                    "ambiguous": True,
                    "message": f"「{variant}」對應到不只一個規格，請顧客選一個",
                    "candidates": [v.spec for v in match.variants],
                }
            return {
                "exists": False,
                "ambiguous": False,
                "message": f"這個商品沒有「{variant}」這個規格",
                "candidates": [v.spec for v in variants],
            }

    @server.tool()
    def parse_url(
        ctx: Context,
        url: Annotated[
            str,
            Field(
                min_length=1,
                max_length=url_service.MAX_URL_LENGTH,
                description="使用者貼的 Olive Young 或 MUSINSA 商品網址，原樣填入",
            ),
        ],
    ) -> dict[str, Any]:
        """辨識商品網址：平台、商品編號、標準網址，以及資料庫裡是不是已經有這個商品。

        不會連到網站，所以拿不到網頁上的名稱、價格、重量（fetched 永遠是 false）。
        in_database 為 true 時用 product 與 variants 回答或報價；為 false 時不可自己猜商品內容：
        顧客端請顧客送出詢價，管理者端用 canonical_url 當來源網址，其餘資料請管理者提供。
        """
        with tool_scope(deps, ctx) as scope:
            parsed = url_service.parse_product_url(url)
            seller = Role(scope.actor.role) == Role.SELLER
            product = url_service.find_product(scope.db, parsed, listed_only=not seller)
            result: dict[str, Any] = {
                "platform": parsed.platform,
                "product_code": parsed.product_code,
                "canonical_url": parsed.canonical_url,
                "fetched": False,
                "fetch_reason": url_service.FETCH_NOT_ALLOWED,
                "in_database": product is not None,
            }
            if product is None:
                return result
            result["product"] = _product_out(product)
            if seller:
                result["product"]["listed"] = product.listed
            result["variants"] = [
                _variant_out(scope.db, v) for v in sorted(product.variants, key=lambda v: v.id)
            ]
            return result

    return server


def main() -> None:
    run(build_server(), get_settings().mcp_product_port)


if __name__ == "__main__":
    main()
