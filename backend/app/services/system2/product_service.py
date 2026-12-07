"""商品建檔：管理者新增商品與規格。後台新增與詢價建檔都呼叫這一份（憲法第四條第 2 款）。

規則（憲法第三條第 6 款；2026-12-01 與 A 負責人確認）：
- 來源網址必填；查詢時間預設現在，管理者可以改，但不能填未來的時間。
- 新規格預設「價格未確認」，管理者確認後才能正式報價。改了價格卻沒有重新確認，會變回未確認。
- 官網沒有重量時，從備用重量表選品項帶入，重量類型標為估算並記下來源品項（C3）。
- 商品可標為高風險（採購複雜、成本風險高），報價改用高風險毛利率。
- 商品圖片：官網圖片網址（只存網址，來源與查詢時間沿用商品的）或管理者上傳的 JPG／PNG，上傳的優先。
- 上架／下架（是否開放代購）：下架的商品不出現在商品牆、AI 查不到，也不能建新草稿或確認下單
  （require_listed）。已送出待審核的訂單仍由管理者決定接單或退回，已接單的訂單不受影響
  （2026-12-06 決定），所以這個檢查不放在 pricing_service.load_quotable_variants。
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.system2 import Product, ProductVariant, WeightEstimate
from app.schemas.system2.enums import ShippingClass, StockStatus, WeightType
from app.services.system2 import pricing_service
from app.services.system2.errors import CannotQuote, NotFound, ValidationFailed
from app.services.system2.permission_service import Action, Actor, require

# 伺服器與管理者電腦的時間可能差一點，容許 5 分鐘
_CLOCK_SKEW = timedelta(minutes=5)
MAX_PRICE_KRW = 10_000_000
MAX_WEIGHT_G = 30_000


@dataclass(frozen=True)
class VariantInput:
    """一個規格（色號／尺寸）。

    重量三選一：填 weight_g、選備用重量表 weight_estimate_id、或先不填（先不填就不能報價）。
    """

    spec: str
    price_krw: int
    weight_g: int | None = None
    weight_type: WeightType = WeightType.OFFICIAL  # 填 weight_g 時的重量來源
    weight_source: str = ""
    weight_estimate_id: int | None = None
    price_verified: bool = False  # 表單上的「確認價格」勾選
    # 超重補款條件（特殊商品）：threshold_per_unit_g、currency、rate、note；None 是固定報價
    surcharge: Mapping[str, Any] | None = None
    # 庫存狀態（docs/11 第 2 節）：建檔時看到官網售完可以直接標缺貨；預設未確認
    stock_status: StockStatus = StockStatus.UNKNOWN


_KEEP: Any = object()  # update_variant 沒傳 surcharge（和傳 None＝取消分開）


# ─────────────────────────── 檢查 ───────────────────────────


def validate_source_url(url: str) -> str:
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or len(url) > 500:
        raise ValidationFailed("來源網址必須是有效的 http(s) 網址")
    return url


def validate_image_url(url: str | None) -> str | None:
    """官網圖片網址：空白代表不設定；有填就要是 http(s) 網址。"""
    url = (url or "").strip()
    if not url:
        return None
    return validate_source_url(url)


def _checked_at(value: datetime | None) -> datetime:
    now = datetime.now(UTC)
    if value is None:
        return now
    if value.tzinfo is None:
        raise ValidationFailed("查詢時間要包含時區")
    if value > now + _CLOCK_SKEW:
        raise ValidationFailed("查詢時間不能是未來的時間")
    return value


def _required_text(value: str, label: str, max_len: int) -> str:
    value = (value or "").strip()
    if not value:
        raise ValidationFailed(f"{label}必填")
    if len(value) > max_len:
        raise ValidationFailed(f"{label}不能超過 {max_len} 字")
    return value


def _apply_weight(db: Session, variant: ProductVariant, data: VariantInput) -> None:
    if data.weight_estimate_id is not None:
        estimate = db.get(WeightEstimate, data.weight_estimate_id)
        if estimate is None:
            raise NotFound("找不到這個備用重量品項")
        variant.weight_g = estimate.weight_g
        variant.weight_type = WeightType.ESTIMATED
        variant.weight_source = f"備用重量表：{estimate.category}／{estimate.item_type}"
    elif data.weight_g is not None:
        if not 0 < data.weight_g <= MAX_WEIGHT_G:
            raise ValidationFailed("重量不正確")
        if data.weight_type == WeightType.ESTIMATED and not data.weight_source.strip():
            raise ValidationFailed("估算的重量要寫明怎麼估的")
        variant.weight_g = data.weight_g
        variant.weight_type = data.weight_type
        variant.weight_source = data.weight_source.strip()[:200]
    else:
        variant.weight_g = None
        variant.weight_type = WeightType.ESTIMATED
        variant.weight_source = "未知，需人工輸入"


def _set_verified(variant: ProductVariant, actor: Actor, verified: bool) -> None:
    variant.price_verified = verified
    variant.verified_by = actor.id if verified else None
    variant.verified_at = datetime.now(UTC) if verified else None


def _set_stock(variant: ProductVariant, actor: Actor, stock_status: StockStatus) -> None:
    """管理者確認庫存：記錄狀態、時間與人。改回「未確認」時清掉確認時間。"""
    variant.stock_status = stock_status
    confirmed = stock_status != StockStatus.UNKNOWN
    variant.stock_checked_at = datetime.now(UTC) if confirmed else None
    variant.stock_checked_by = actor.id if confirmed else None


def _apply_surcharge(
    db: Session,
    variant: ProductVariant,
    shipping_class: ShippingClass,
    terms: Mapping[str, Any] | None,
) -> None:
    """設定或取消超重補款條件（docs/10 第 3.1 節）。門檻不能低於這個規格的重量。"""
    if terms is None:
        variant.set_surcharge(None)
        return
    checked = pricing_service.check_surcharge_terms(
        threshold_per_unit_g=int(terms["threshold_per_unit_g"]),
        currency=terms.get("currency"),
        rate=terms.get("rate"),
        note=terms.get("note") or "",
        unit_weight_g=variant.weight_g,
        default=pricing_service.default_surcharge_rate(db, shipping_class),
    )
    variant.set_surcharge(checked.model_dump())


def _new_variant(
    db: Session, actor: Actor, data: VariantInput, shipping_class: ShippingClass
) -> ProductVariant:
    if not 0 < data.price_krw <= MAX_PRICE_KRW:
        raise ValidationFailed("韓幣價格不正確")
    variant = ProductVariant(spec=_required_text(data.spec, "規格", 120), price_krw=data.price_krw)
    _apply_weight(db, variant, data)
    _apply_surcharge(db, variant, shipping_class, data.surcharge)
    _set_verified(variant, actor, data.price_verified)
    _set_stock(variant, actor, data.stock_status)
    return variant


# ─────────────────────────── 讀取 ───────────────────────────


def get_product(db: Session, product_id: int) -> Product:
    product = db.scalar(
        select(Product).options(selectinload(Product.variants)).where(Product.id == product_id)
    )
    if product is None:
        raise NotFound("找不到這個商品", product_id=product_id)
    return product


def list_products(db: Session, *, listed_only: bool = False) -> list[Product]:
    query = select(Product).options(selectinload(Product.variants)).order_by(Product.id)
    if listed_only:
        query = query.where(Product.listed.is_(True))
    return list(db.scalars(query))


def require_listed(db: Session, variant_ids: list[int]) -> None:
    """建立草稿、確認下單、加入購物車前檢查：規格存在、商品沒有下架、規格沒有標成缺貨。"""
    variants = list(
        db.scalars(
            select(ProductVariant)
            .options(selectinload(ProductVariant.product))
            .where(ProductVariant.id.in_(variant_ids))
        )
    )
    missing = sorted(set(variant_ids) - {v.id for v in variants})
    if missing:
        raise NotFound("找不到這個商品規格", variant_ids=missing)
    for variant in variants:
        if not variant.product.listed:
            raise CannotQuote(f"{variant.product.name} 已下架，暫不開放代購", variant_id=variant.id)
        if variant.stock_status == StockStatus.OUT_OF_STOCK:
            raise CannotQuote(
                f"{variant.product.name}（{variant.spec}）目前缺貨，暫時不能下單",
                variant_id=variant.id,
            )


def list_weight_estimates(db: Session) -> list[WeightEstimate]:
    return list(
        db.scalars(select(WeightEstimate).order_by(WeightEstimate.category, WeightEstimate.id))
    )


# ─────────────────────────── 寫入 ───────────────────────────


def create_product(
    db: Session,
    actor: Actor,
    *,
    name: str,
    brand: str,
    platform: str,
    category: str,
    shipping_class: ShippingClass,
    source_url: str,
    variants: list[VariantInput],
    checked_at: datetime | None = None,
    note: str = "",
    high_risk: bool = False,
    image_url: str | None = None,
    listed: bool = True,
) -> Product:
    """新增商品與規格（POST /api/products，也用在詢價建檔）。"""
    require(actor, Action.MANAGE_PRODUCTS)
    if not variants:
        raise ValidationFailed("至少要有一個規格")
    specs = [v.spec.strip() for v in variants]
    if len(set(specs)) != len(specs):
        raise ValidationFailed("同一個商品的規格不能重複")
    product = Product(
        name=_required_text(name, "商品名稱", 200),
        brand=_required_text(brand, "品牌", 80),
        platform=_required_text(platform, "平台", 30),
        category=_required_text(category, "分類", 50),
        shipping_class=ShippingClass(shipping_class),
        high_risk=high_risk,
        source_url=validate_source_url(source_url),
        checked_at=_checked_at(checked_at),
        note=(note or "").strip(),
        image_url=validate_image_url(image_url),
        listed=listed,
        listed_changed_at=datetime.now(UTC),
    )
    product.variants = [_new_variant(db, actor, v, product.shipping_class) for v in variants]
    db.add(product)
    db.commit()
    return get_product(db, product.id)


def update_product(
    db: Session,
    actor: Actor,
    product_id: int,
    *,
    high_risk: bool | None = None,
    shipping_class: ShippingClass | None = None,
    source_url: str | None = None,
    checked_at: datetime | None = None,
    note: str | None = None,
    image_url: str | None = None,
    listed: bool | None = None,
) -> Product:
    """只改有給的欄位。image_url 給空字串代表移除官網圖片網址；listed 是上架／下架。"""
    require(actor, Action.MANAGE_PRODUCTS)
    product = get_product(db, product_id)
    if high_risk is not None:
        product.high_risk = high_risk
    if shipping_class is not None:
        product.shipping_class = ShippingClass(shipping_class)
    if source_url is not None:
        product.source_url = validate_source_url(source_url)
    if checked_at is not None:
        product.checked_at = _checked_at(checked_at)
    if note is not None:
        product.note = note.strip()
    if image_url is not None:
        product.image_url = validate_image_url(image_url)
    if listed is not None and listed != product.listed:
        product.listed = listed
        product.listed_changed_at = datetime.now(UTC)
    db.commit()
    return product


def set_uploaded_image(
    db: Session, actor: Actor, product_id: int, relative_path: str | None
) -> tuple[Product, str | None]:
    """設定或移除管理者上傳的圖片，回傳商品與被換掉的舊檔路徑（由 API 層刪檔）。"""
    require(actor, Action.MANAGE_PRODUCTS)
    product = get_product(db, product_id)
    old = product.image_path
    product.image_path = relative_path
    db.commit()
    return product, old


def add_variant(db: Session, actor: Actor, product_id: int, data: VariantInput) -> ProductVariant:
    """為既有商品新增規格（POST /api/products/{id}/variants）。"""
    require(actor, Action.MANAGE_PRODUCTS)
    product = get_product(db, product_id)
    if any(v.spec == data.spec.strip() for v in product.variants):
        raise ValidationFailed("這個規格已經存在")
    variant = _new_variant(db, actor, data, product.shipping_class)
    product.variants.append(variant)
    db.commit()
    return variant


def update_variant(
    db: Session,
    actor: Actor,
    variant_id: int,
    *,
    price_krw: int | None = None,
    price_verified: bool | None = None,
    weight_g: int | None = None,
    weight_type: WeightType | None = None,
    weight_source: str | None = None,
    weight_estimate_id: int | None = None,
    surcharge: Mapping[str, Any] | None = _KEEP,
    stock_status: StockStatus | None = None,
) -> ProductVariant:
    """人工確認或修改規格（PATCH /api/products/variants/{id}）。

    改了價格但沒有同時勾「確認價格」，價格會變回未確認，避免未確認的價格被當正式報價。
    超重補款條件：傳條件＝設定或修改，傳 None＝取消；只影響之後的報價，已下的訂單照下單時的條件。
    """
    require(actor, Action.MANAGE_PRODUCTS)
    variant = db.get(ProductVariant, variant_id)
    if variant is None:
        raise NotFound("找不到這個規格", variant_id=variant_id)

    price_changed = price_krw is not None and price_krw != variant.price_krw
    if price_krw is not None:
        if not 0 < price_krw <= MAX_PRICE_KRW:
            raise ValidationFailed("韓幣價格不正確")
        variant.price_krw = price_krw

    if weight_estimate_id is not None or weight_g is not None:
        _apply_weight(
            db,
            variant,
            VariantInput(
                spec=variant.spec,
                price_krw=variant.price_krw,
                weight_g=weight_g,
                weight_type=weight_type or WeightType.OFFICIAL,
                weight_source=weight_source or "",
                weight_estimate_id=weight_estimate_id,
            ),
        )
    elif weight_type is not None or weight_source is not None:
        raise ValidationFailed("修改重量來源時請一併填寫重量")

    if surcharge is not _KEEP:
        _apply_surcharge(db, variant, variant.product.shipping_class, surcharge)
    elif variant.surcharge is not None:
        # 重量改了也要重新檢查：門檻不能低於新的重量
        _apply_surcharge(db, variant, variant.product.shipping_class, variant.surcharge)

    if price_verified is not None:
        _set_verified(variant, actor, price_verified)
    elif price_changed:
        _set_verified(variant, actor, False)
    if stock_status is not None:
        # 每次送出都更新確認時間（管理者重新看過官網，即使狀態沒變）
        _set_stock(variant, actor, stock_status)
    db.commit()
    return variant


def upsert_weight_estimate(
    db: Session, actor: Actor, *, category: str, item_type: str, weight_g: int
) -> WeightEstimate:
    """備用重量表所有重量都可人工修改。只影響之後選用的規格，已建檔的不會自動變。"""
    require(actor, Action.MANAGE_PRODUCTS)
    if not 0 < weight_g <= MAX_WEIGHT_G:
        raise ValidationFailed("重量不正確")
    category = _required_text(category, "分類", 50)
    item_type = _required_text(item_type, "品項", 50)
    estimate = db.scalar(
        select(WeightEstimate).where(
            WeightEstimate.category == category, WeightEstimate.item_type == item_type
        )
    )
    if estimate is None:
        estimate = WeightEstimate(category=category, item_type=item_type, weight_g=weight_g)
        db.add(estimate)
    estimate.weight_g = weight_g
    db.commit()
    return estimate
