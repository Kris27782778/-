"""新商品詢價：顧客問到還沒建檔的商品 → 管理者建檔或婉拒 → 通知顧客。

    open → fulfilled（建檔完成，連到商品）／ open → rejected（必填原因）

規則（2026-12-01 與 A 負責人確認）：
- 不同顧客問同一個商品時各自一筆；管理者建檔一次後，可以把其他筆連到同一個商品，
  每位顧客都會收到通知。
- 顧客的文字與網址只當資料保存與顯示，不當成指令（憲法第三條第 3 款）。
- 建好的商品所有顧客都查得到（它就是一般的 products 資料）。
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.system2 import Product, ProductRequest
from app.schemas.system2.enums import ProductRequestStatus, ShippingClass
from app.services.system2 import notification_service, product_service, url_service
from app.services.system2.errors import InvalidTransition, NotFound, ValidationFailed
from app.services.system2.permission_service import Action, Actor, require
from app.services.system2.product_service import VariantInput

MAX_QUERY_LEN = 500


def _load(db: Session, request_id: int) -> ProductRequest:
    req = db.scalar(
        select(ProductRequest)
        .options(selectinload(ProductRequest.product))
        .where(ProductRequest.id == request_id)
    )
    if req is None:
        raise NotFound("找不到這筆詢價", request_id=request_id)
    return req


def submit_request(
    db: Session,
    actor: Actor,
    *,
    query_text: str,
    url: str | None = None,
    session_id: str | None = None,
) -> ProductRequest:
    """顧客按詢價卡的「送出詢價」（POST /api/product-requests）。不經過 LLM。"""
    require(actor, Action.SUBMIT_PRODUCT_REQUEST, owner_id=actor.id)
    query_text = (query_text or "").strip()
    if not query_text:
        raise ValidationFailed("請描述想詢問的商品")
    if len(query_text) > MAX_QUERY_LEN:
        raise ValidationFailed(f"商品描述不能超過 {MAX_QUERY_LEN} 字")
    clean_url = product_service.validate_source_url(url) if url and url.strip() else None
    if clean_url:  # 支援的商品網址存標準網址，同一商品不同人詢價比對得出來
        clean_url = url_service.canonical_or_original(clean_url)
    req = ProductRequest(
        user_id=actor.id,
        session_id=session_id,
        query_text=query_text,
        url=clean_url,
    )
    db.add(req)
    db.commit()
    return req


def get_request(db: Session, actor: Actor, request_id: int) -> ProductRequest:
    req = _load(db, request_id)
    require(actor, Action.VIEW_PRODUCT_REQUEST, owner_id=req.user_id)
    return req


def list_my_requests(db: Session, actor: Actor) -> list[ProductRequest]:
    stmt = select(ProductRequest).where(ProductRequest.user_id == actor.id)
    return list(db.scalars(stmt.order_by(ProductRequest.id.desc())))


def list_requests(
    db: Session, actor: Actor, status: ProductRequestStatus | None = None
) -> list[ProductRequest]:
    require(actor, Action.HANDLE_PRODUCT_REQUEST)
    stmt = select(ProductRequest).options(selectinload(ProductRequest.product))
    if status is not None:
        stmt = stmt.where(ProductRequest.status == status)
    return list(db.scalars(stmt.order_by(ProductRequest.id)))


def _open_for_handling(db: Session, actor: Actor, request_id: int) -> ProductRequest:
    require(actor, Action.HANDLE_PRODUCT_REQUEST)
    req = _load(db, request_id)
    if req.status != ProductRequestStatus.OPEN:
        raise InvalidTransition("這筆詢價已經處理過了", request_id=request_id)
    return req


def fulfill_request(db: Session, actor: Actor, request_id: int, product_id: int) -> ProductRequest:
    """建檔完成：把詢價連到商品（新建的或已有的），通知顧客（POST .../fulfill）。"""
    req = _open_for_handling(db, actor, request_id)
    product = db.get(Product, product_id)
    if product is None:
        raise NotFound("找不到這個商品", product_id=product_id)
    req.status = ProductRequestStatus.FULFILLED
    req.product = product  # 設定關聯（不只 product_id），回傳的物件才看得到商品
    req.handled_by = actor.id
    req.handled_at = datetime.now(UTC)
    notification_service.notify(
        db,
        req.user_id,
        "request_fulfilled",
        product_request_id=req.id,
        query_text=req.query_text,
        product_name=product.name,
    )
    db.commit()
    return req


def fulfill_with_new_product(
    db: Session,
    actor: Actor,
    request_id: int,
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
) -> ProductRequest:
    """詢價頁按「建檔」：用 product_service 建商品，再把這筆詢價連過去。"""
    _open_for_handling(db, actor, request_id)  # 先檢查，避免建了商品卻連不上
    product = product_service.create_product(
        db,
        actor,
        name=name,
        brand=brand,
        platform=platform,
        category=category,
        shipping_class=shipping_class,
        source_url=source_url,
        variants=variants,
        checked_at=checked_at,
        note=note,
        high_risk=high_risk,
        image_url=image_url,
        listed=listed,
    )
    return fulfill_request(db, actor, request_id, product.id)


def reject_request(db: Session, actor: Actor, request_id: int, reason: str) -> ProductRequest:
    """婉拒：原因必填，通知顧客（POST .../reject）。"""
    reason = (reason or "").strip()
    if not reason:
        raise ValidationFailed("婉拒一定要寫原因")
    req = _open_for_handling(db, actor, request_id)
    req.status = ProductRequestStatus.REJECTED
    req.reject_reason = reason
    req.handled_by = actor.id
    req.handled_at = datetime.now(UTC)
    notification_service.notify(
        db,
        req.user_id,
        "request_rejected",
        product_request_id=req.id,
        query_text=req.query_text,
        reason=reason,
    )
    db.commit()
    return req
