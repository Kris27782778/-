"""例外處理 API（docs/11-stock-batch-exception-plan.md 第 3 節）：缺貨取消、部分缺貨、退款、未取貨。

都是使用者在畫面上按按鈕觸發，不經過 LLM，也不做成 MCP 工具（憲法第一條第 2 款）。
金額由 exception_service 算；請求裡沒有金額欄位可以填。
"""

from fastapi import APIRouter

from app.api.system2 import presenters
from app.api.system2.deps import CurrentUser, DbSession, SellerUser
from app.schemas.system2.domain import (
    AdjustmentIn,
    AdjustmentOut,
    CustomerOrderOut,
    PaymentRecordOut,
    RefundIn,
    SellerCancelIn,
    SellerOrderOut,
    UnclaimedIn,
)
from app.services.system2 import exception_service, order_service
from app.services.system2.exception_service import Removal

router = APIRouter(prefix="/api/orders", tags=["order-exceptions"])


def _removals(body: AdjustmentIn) -> list[Removal]:
    return [Removal(r.variant_id, r.qty) for r in body.removals]


@router.post("/{order_id}/seller-cancel", response_model=SellerOrderOut)
def seller_cancel(
    order_id: int, body: SellerCancelIn, user: SellerUser, db: DbSession
) -> SellerOrderOut:
    """管理者取消已成立、尚未採購的訂單（缺貨或其他原因）。已收的錢全額變成待退款。"""
    order = exception_service.seller_cancel(
        db,
        user,
        order_id,
        body.reason,
        shortage_variant_ids=body.shortage_variant_ids,
        mark_out_of_stock=body.mark_out_of_stock,
    )
    return presenters.seller_order(db, user, order)


@router.post("/{order_id}/adjustments:preview", response_model=AdjustmentOut)
def preview_adjustment(
    order_id: int, body: AdjustmentIn, user: SellerUser, db: DbSession
) -> AdjustmentOut:
    """部分缺貨試算：修改前後的售價、訂金、尾款、要退的差額。不寫入。"""
    preview = exception_service.preview_adjustment(db, user, order_id, _removals(body))
    order = order_service.load_order(db, order_id)
    names = {i.variant_id: f"{i.variant.product.name}（{i.variant.spec}）" for i in order.items}
    return AdjustmentOut(
        id=0,
        status="proposed",
        removals=[
            {"variant_id": r.variant_id, "name": names[r.variant_id], "qty": r.qty}
            for r in preview.removals
        ],
        before=preview.before,
        after=preview.after,
        reason=body.reason,
        created_at=order.updated_at,
        decided_at=None,
    )


@router.post("/{order_id}/adjustments", response_model=SellerOrderOut)
def propose_adjustment(
    order_id: int, body: AdjustmentIn, user: SellerUser, db: DbSession
) -> SellerOrderOut:
    """提出部分缺貨的修改，等顧客在「我的訂單」接受或整筆取消。"""
    exception_service.propose_adjustment(
        db,
        user,
        order_id,
        _removals(body),
        body.reason,
        mark_out_of_stock=body.mark_out_of_stock,
    )
    return presenters.seller_order(db, user, order_service.load_order(db, order_id))


@router.post("/{order_id}/adjustments/{adjustment_id}/withdraw", response_model=SellerOrderOut)
def withdraw_adjustment(
    order_id: int, adjustment_id: int, user: SellerUser, db: DbSession
) -> SellerOrderOut:
    order = exception_service.withdraw_adjustment(db, user, order_id, adjustment_id)
    return presenters.seller_order(db, user, order)


@router.post("/{order_id}/adjustments/{adjustment_id}/accept", response_model=CustomerOrderOut)
def accept_adjustment(
    order_id: int, adjustment_id: int, user: CurrentUser, db: DbSession
) -> CustomerOrderOut:
    """顧客本人接受修改（管理者不能代按）。"""
    order = exception_service.accept_adjustment(db, user, order_id, adjustment_id)
    return presenters.customer_order(db, user, order)


@router.post("/{order_id}/adjustments/{adjustment_id}/decline", response_model=CustomerOrderOut)
def decline_adjustment(
    order_id: int, adjustment_id: int, user: CurrentUser, db: DbSession
) -> CustomerOrderOut:
    """顧客本人選擇整筆取消，已付的錢全額退。"""
    order = exception_service.decline_adjustment(db, user, order_id, adjustment_id)
    return presenters.customer_order(db, user, order)


@router.post("/{order_id}/refund", response_model=PaymentRecordOut)
def record_refund(
    order_id: int, body: RefundIn, user: SellerUser, db: DbSession
) -> PaymentRecordOut:
    """退完款按「已退款」：金額是系統算的待退款，管理者只填帳號末五碼與備註。"""
    record = exception_service.record_refund(db, user, order_id, body.account_last5, body.note)
    order = order_service.load_order(db, order_id)
    return PaymentRecordOut(
        id=record.id,
        order_id=order.id,
        customer_name="",
        kind=record.kind,
        amount_twd=record.amount_twd,
        proof_id=None,
        charge_id=None,
        account_last5=record.account_last5,
        recorded_at=record.recorded_at,
        note=record.note,
    )


@router.post("/{order_id}/unclaimed", response_model=SellerOrderOut)
def mark_unclaimed(
    order_id: int, body: UnclaimedIn, user: SellerUser, db: DbSession
) -> SellerOrderOut:
    """未取貨退回：訂單取消、訂金不退、尾款與補款不收。"""
    order = exception_service.mark_unclaimed(db, user, order_id, body.note)
    return presenters.seller_order(db, user, order)
