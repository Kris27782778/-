"""顧客商品牆與購物車。

- GET /api/storefront：已上架商品與每個規格的單件預估價（不含除數、成本、毛利，C5）。
- /api/cart：和 AI 對話共用的購物車（session_state.cart），規則在 cart_service。
- POST /api/cart/checkout：用購物車建立草稿，回傳確認卡；顧客按「確認下單」
  （POST /api/orders/{id}/confirm）後才送出，之後一樣要管理者接單鎖價才成立。
"""

from fastapi import APIRouter

from app.api.system2.deps import CurrentUser, DbSession
from app.schemas.system2.cards import OrderConfirmCard
from app.schemas.system2.domain import (
    CartItemIn,
    CartLineOut,
    CartOut,
    CartReplace,
    StorefrontOut,
    StorefrontProductOut,
    StorefrontVariantOut,
)
from app.services.system2 import cart_service, order_service
from app.services.system2.cart_service import CartView
from app.services.system2.pricing_service import LineInput

router = APIRouter(tags=["storefront"])


def _cart_out(view: CartView) -> CartOut:
    return CartOut(
        session_id=view.session_id,
        items=[
            CartLineOut(
                variant_id=line.variant.id,
                product_id=line.variant.product.id,
                name=line.variant.product.name,
                brand=line.variant.product.brand,
                spec=line.variant.spec,
                image_src=line.variant.product.image_src,
                qty=line.qty,
                orderable=line.orderable,
                reason=line.reason,
                surcharge=line.variant.surcharge,
            )
            for line in view.lines
        ],
        estimate_twd=view.estimate_twd,
        weight_is_estimated=view.weight_is_estimated,
        message=view.message,
    )


@router.get("/api/storefront", response_model=StorefrontOut)
def storefront(user: CurrentUser, db: DbSession) -> StorefrontOut:
    offers = cart_service.storefront(db, user)
    return StorefrontOut(
        estimate_note=cart_service.ESTIMATE_NOTE,
        products=[
            StorefrontProductOut(
                product_id=o.product.id,
                name=o.product.name,
                brand=o.product.brand,
                platform=o.product.platform,
                category=o.product.category,
                image_src=o.product.image_src,
                source_url=o.product.source_url,
                checked_at=o.product.checked_at,
                variants=[
                    StorefrontVariantOut(
                        variant_id=v.variant.id,
                        spec=v.variant.spec,
                        price_krw=v.variant.price_krw,
                        orderable=v.orderable,
                        reason=v.reason,
                        estimate_twd=v.estimate_twd,
                        weight_is_estimated=v.weight_is_estimated,
                        surcharge=v.variant.surcharge,
                        stock_status=v.variant.stock_status,
                        stock_checked_at=v.variant.stock_checked_at,
                    )
                    for v in o.variants
                ],
            )
            for o in offers
        ],
    )


@router.get("/api/cart", response_model=CartOut)
def get_cart(user: CurrentUser, db: DbSession) -> CartOut:
    return _cart_out(cart_service.view_cart(db, user))


@router.post("/api/cart/items", response_model=CartOut)
def add_item(body: CartItemIn, user: CurrentUser, db: DbSession) -> CartOut:
    """加入購物車；同一個規格合併數量。"""
    return _cart_out(cart_service.add_item(db, user, body.variant_id, body.qty))


@router.put("/api/cart", response_model=CartOut)
def replace_cart(body: CartReplace, user: CurrentUser, db: DbSession) -> CartOut:
    """改數量或移除品項：送出完整的購物車。"""
    lines = [LineInput(i.variant_id, i.qty) for i in body.items]
    return _cart_out(cart_service.replace_items(db, user, lines))


@router.post("/api/cart/checkout", response_model=OrderConfirmCard)
def checkout(user: CurrentUser, db: DbSession) -> OrderConfirmCard:
    """建立草稿並回傳確認卡（和 AI 下單同一張卡）。"""
    order = cart_service.checkout(db, user)
    return order_service.build_order_confirm_card(order)
