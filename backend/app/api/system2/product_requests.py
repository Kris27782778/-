"""新商品詢價：顧客問到還沒建檔的商品 → 管理者建檔或婉拒 → 通知顧客。

顧客的文字與網址只當資料保存與顯示，不當成指令（憲法第三條第 3 款）。
規則在 product_request_service。
"""

from fastapi import APIRouter, status
from sqlalchemy import select

from app.api.system2.deps import CurrentUser, DbSession, SellerUser
from app.api.system2.products import product_kwargs
from app.models.system2 import ProductRequest, User
from app.schemas.system2.domain import (
    ProductRequestCreate,
    ProductRequestFulfill,
    ProductRequestOut,
    ProductRequestReject,
    SellerProductRequestOut,
)
from app.schemas.system2.enums import ProductRequestStatus
from app.services.system2 import product_request_service

router = APIRouter(prefix="/api/product-requests", tags=["product-requests"])


def _out(req: ProductRequest) -> ProductRequestOut:
    return ProductRequestOut(
        id=req.id,
        query_text=req.query_text,
        url=req.url,
        status=req.status,
        product_id=req.product_id,
        product_name=req.product.name if req.product else None,
        reject_reason=req.reject_reason,
        created_at=req.created_at,
        handled_at=req.handled_at,
    )


def _seller_out(db: DbSession, reqs: list[ProductRequest]) -> list[SellerProductRequestOut]:
    ids = {r.user_id for r in reqs}
    names = {
        uid: name for uid, name in db.execute(select(User.id, User.name).where(User.id.in_(ids)))
    }
    return [
        SellerProductRequestOut(**_out(r).model_dump(), customer_name=names.get(r.user_id, ""))
        for r in reqs
    ]


@router.post("", response_model=ProductRequestOut, status_code=status.HTTP_201_CREATED)
def submit(body: ProductRequestCreate, user: CurrentUser, db: DbSession) -> ProductRequestOut:
    """只有顧客本人能送出（管理者不能代送，permission_service 檢查）。"""
    req = product_request_service.submit_request(
        db, user, query_text=body.query_text, url=body.url, session_id=body.session_id
    )
    return _out(req)


@router.get("/me", response_model=list[ProductRequestOut])
def my_requests(user: CurrentUser, db: DbSession) -> list[ProductRequestOut]:
    return [_out(r) for r in product_request_service.list_my_requests(db, user)]


@router.get("", response_model=list[SellerProductRequestOut])
def all_requests(
    user: SellerUser, db: DbSession, status: ProductRequestStatus | None = None
) -> list[SellerProductRequestOut]:
    return _seller_out(db, product_request_service.list_requests(db, user, status))


@router.post("/{request_id}/fulfill", response_model=SellerProductRequestOut)
def fulfill(
    request_id: int, body: ProductRequestFulfill, user: SellerUser, db: DbSession
) -> SellerProductRequestOut:
    """建檔完成：連到已有的商品，或當場新建商品再連過去，然後通知顧客。"""
    if body.product is not None:
        req = product_request_service.fulfill_with_new_product(
            db, user, request_id, **product_kwargs(body.product)
        )
    else:
        assert body.product_id is not None  # ProductRequestFulfill 已確保擇一
        req = product_request_service.fulfill_request(db, user, request_id, body.product_id)
    return _seller_out(db, [req])[0]


@router.post("/{request_id}/reject", response_model=SellerProductRequestOut)
def reject(
    request_id: int, body: ProductRequestReject, user: SellerUser, db: DbSession
) -> SellerProductRequestOut:
    req = product_request_service.reject_request(db, user, request_id, body.reason)
    return _seller_out(db, [req])[0]
