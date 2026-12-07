"""訂單 API：顧客確認、重新確認、取消；管理者審核、更新物流、標記完成、登記尾款。

這些操作都由使用者在畫面上按按鈕觸發，不經過 LLM（憲法第一條第 2 款）。
每支都只做三件事：檢查登入與角色（deps）→ 呼叫 order_service／payment_service → 轉成回應格式。
狀態能不能變、金額對不對，都由 services 判斷；違反規則時丟出的例外會被轉成 403／404／409／422。
"""

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.system2 import presenters
from app.api.system2.deps import CurrentUser, DbSession, SellerUser
from app.schemas.system2.domain import (
    ActualWeightUpdate,
    BalancePayment,
    CustomerOrderOut,
    LogisticsBatchUpdate,
    LogisticsUpdate,
    OrderCancel,
    OrderComplete,
    OrderReview,
    OrderStatusUpdate,
    ReviewPreviewOut,
    SellerOrderOut,
    SurchargePreviewOut,
)
from app.schemas.system2.enums import LogisticsStatus, OrderStatus, PaymentStatus, Role
from app.services.system2 import cart_service, charge_service, order_service, payment_service
from app.services.system2.errors import ValidationFailed
from app.services.system2.pricing_service import LineInput

router = APIRouter(prefix="/api/orders", tags=["orders"])


# ─────────────────────────── 顧客 ───────────────────────────


@router.get("/me", response_model=list[CustomerOrderOut])
def my_orders(user: CurrentUser, db: DbSession) -> list[CustomerOrderOut]:
    # 只查 JWT 裡這個人的訂單，請求裡沒有 user_id 可以改（憲法第三條第 1 款）
    orders = order_service.list_my_orders(db, user)
    return [presenters.customer_order(db, user, o) for o in orders]


@router.post("/{order_id}/confirm", response_model=CustomerOrderOut)
def confirm(order_id: int, user: CurrentUser, db: DbSession) -> CustomerOrderOut:
    """顧客按確認卡的「確認下單」：草稿 → 待審核。"""
    order = order_service.confirm_order(db, user, order_id)
    cart_service.clear_after_confirm(db, user, order_id)  # 送出後清空這張草稿的購物車
    return presenters.customer_order(db, user, order)


@router.post("/{order_id}/reconfirm", response_model=CustomerOrderOut)
def reconfirm(order_id: int, user: CurrentUser, db: DbSession) -> CustomerOrderOut:
    """顧客看過退回後修正的內容，按「重新確認」：退回 → 待審核。"""
    order = order_service.reconfirm_order(db, user, order_id)
    return presenters.customer_order(db, user, order)


@router.post("/{order_id}/cancel", response_model=CustomerOrderOut | SellerOrderOut)
def cancel(
    order_id: int, user: CurrentUser, db: DbSession, body: OrderCancel | None = None
) -> CustomerOrderOut | SellerOrderOut:
    """顧客本人或管理者取消。已付訂金、有待核對的匯款證明時不能取消（由 order_service 判斷）。"""
    order = order_service.cancel_order(db, user, order_id, body.reason if body else "")
    if user.role == Role.SELLER:
        return presenters.seller_order(db, user, order)
    return presenters.customer_order(db, user, order)


# ─────────────────────────── 管理者 ───────────────────────────


@router.get("", response_model=list[SellerOrderOut])
def all_orders(
    user: SellerUser,
    db: DbSession,
    status: OrderStatus | None = None,
    payment_status: PaymentStatus | None = None,
    logistics_status: LogisticsStatus | None = None,
    user_id: Annotated[int | None, Query(gt=0)] = None,
) -> list[SellerOrderOut]:
    orders = order_service.list_orders(
        db,
        user,
        status=status,
        payment_status=payment_status,
        logistics_status=logistics_status,
        user_id=user_id,
    )
    return presenters.seller_orders(db, user, orders)


@router.get("/{order_id}/review-preview", response_model=ReviewPreviewOut)
def review_preview(
    order_id: int,
    user: SellerUser,
    db: DbSession,
    margin_override: Annotated[Decimal | None, Query(ge=Decimal("0.1"), le=Decimal("0.3"))] = None,
) -> ReviewPreviewOut:
    """毛利率拉桿每動一次就呼叫：照當日除數試算接單金額，不寫入資料庫。"""
    preview = order_service.preview_review(db, user, order_id, margin_override)
    calc = preview.calc
    return ReviewPreviewOut(
        price_twd=calc.price_twd,
        confirmed_price_twd=preview.confirmed_price_twd,
        price_changed=preview.price_changed,
        terms_changed=preview.terms_changed,
        divisor_is_today=preview.divisor_is_today,
        can_accept=preview.can_accept,
        cost_twd=calc.cost_twd,
        target_margin=calc.target_margin,
        actual_margin=calc.actual_margin,
        margin_override=calc.margin_override,
        divisor=calc.divisor.value,
        payment=calc.payment.to_card(),
    )


@router.post("/{order_id}/review", response_model=SellerOrderOut)
def review(order_id: int, body: OrderReview, user: SellerUser, db: DbSession) -> SellerOrderOut:
    """接單（同時鎖定成交價）或退回（必填原因，可修改品項與毛利率）。"""
    if body.decision == "accept":
        if body.items is not None:
            raise ValidationFailed("接單不能修改品項；要改品項請退回，讓顧客看過後重新確認")
        order = order_service.accept_order(db, user, order_id, body.margin_override)
    else:
        items = (
            [LineInput(i.variant_id, i.qty) for i in body.items] if body.items is not None else None
        )
        order = order_service.reject_order(
            db, user, order_id, body.reason or "", items=items, margin_override=body.margin_override
        )
    return presenters.seller_order(db, user, order)


@router.post("/logistics:batch", response_model=list[SellerOrderOut])
def batch_update_logistics(
    body: LogisticsBatchUpdate, user: SellerUser, db: DbSession
) -> list[SellerOrderOut]:
    """批次更新物流（例如同一批寄往台灣）。任何一筆不能改就整批不改，409 的訊息列出每筆原因。"""
    orders = order_service.batch_update_logistics(
        db, user, body.order_ids, body.to_status, body.note
    )
    return [presenters.seller_order(db, user, order) for order in orders]


@router.patch("/{order_id}/logistics", response_model=SellerOrderOut)
def update_logistics(
    order_id: int, body: LogisticsUpdate, user: SellerUser, db: DbSession
) -> SellerOrderOut:
    """更新物流狀態：只能往後，可以跳過幾步；倒退、未付訂金就採購回 409。

    改成已採購時可以一併填實際採購價（purchase_prices），沒填的品項當成和報價一樣。
    """
    prices = {p.item_id: p.unit_price_krw for p in body.purchase_prices}
    order = order_service.update_logistics(
        db, user, order_id, body.to_status, body.note, purchase_prices=prices
    )
    return presenters.seller_order(db, user, order)


@router.post("/{order_id}/complete", response_model=SellerOrderOut)
def complete(
    order_id: int, user: SellerUser, db: DbSession, body: OrderComplete | None = None
) -> SellerOrderOut:
    """標記完成：已取貨且尾款已入帳才可以，否則 409。"""
    order = order_service.complete_order(db, user, order_id, body.note if body else "")
    return presenters.seller_order(db, user, order)


# 2026-12-06 前的物流值（存在 orders.status）對應到新的物流狀態
_OLD_LOGISTICS = {
    "ordered": LogisticsStatus.PURCHASED,
    "kr_received": LogisticsStatus.KR_RECEIVED,
    "awaiting_consolidation": LogisticsStatus.AWAITING_CONSOLIDATION,
    "shipped_tw": LogisticsStatus.SHIPPED_TW,
    "arrived": LogisticsStatus.ARRIVED_TW,
}


@router.patch("/{order_id}/status", response_model=SellerOrderOut, deprecated=True)
def update_status(
    order_id: int, body: OrderStatusUpdate, user: SellerUser, db: DbSession, response: Response
) -> SellerOrderOut:
    """（已停用，改用 PATCH /logistics）舊的物流值對應成新的物流狀態，之後移除。"""
    response.headers["Deprecation"] = "true"
    response.headers["Link"] = f'</api/orders/{order_id}/logistics>; rel="successor-version"'
    target = _OLD_LOGISTICS.get(body.to_status)
    if target is None:
        try:
            target = LogisticsStatus(body.to_status)
        except ValueError:
            raise ValidationFailed("這裡只能更新物流狀態，請改用 PATCH /logistics") from None
    order = order_service.update_logistics(db, user, order_id, target, body.note)
    return presenters.seller_order(db, user, order)


@router.post("/{order_id}/payments", response_model=SellerOrderOut)
def record_balance(
    order_id: int, user: SellerUser, db: DbSession, body: BalancePayment | None = None
) -> SellerOrderOut:
    """登記尾款入帳（到店或取貨後）。金額由系統帶入；訂金一律經由匯款證明核對，不在這裡登記。"""
    payment_service.record_balance(db, user, order_id, body.note if body else "")
    order = order_service.load_order(db, order_id)
    return presenters.seller_order(db, user, order)


@router.get("/{order_id}/items/{item_id}/surcharge-preview", response_model=SurchargePreviewOut)
def surcharge_preview(
    order_id: int,
    item_id: int,
    user: SellerUser,
    db: DbSession,
    actual_weight_g: Annotated[int, Query(gt=0, le=100_000)],
) -> SurchargePreviewOut:
    """記錄重量對話框的即時試算：這個重量會產生多少補款。不寫入，金額由 pricing_service 計算。"""
    order, item, result = charge_service.preview_surcharge(
        db, user, order_id, item_id, actual_weight_g
    )
    return presenters.surcharge_preview(order, item, actual_weight_g, result)


@router.put("/{order_id}/items/{item_id}/actual-weight", response_model=SellerOrderOut)
def record_actual_weight(
    order_id: int, item_id: int, body: ActualWeightUpdate, user: SellerUser, db: DbSession
) -> SellerOrderOut:
    """記錄或修改品項的實際重量（韓國倉收貨後）。有補款條件且超過門檻時，訂單多一筆建議補款。

    補款金額由程式依顧客同意的條件計算，管理者只能在付款頁確認或不收（docs/10 第 3 節）。
    """
    charge_service.record_actual_weight(
        db, user, order_id, item_id, body.actual_weight_g, update_variant=body.update_variant
    )
    order = order_service.load_order(db, order_id)
    return presenters.seller_order(db, user, order)
