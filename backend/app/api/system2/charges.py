"""超重補款與付款紀錄（docs/10 第 3、4 節）：付款頁用。

補款金額由程式依顧客同意的條件計算，管理者在畫面上按「確認」或「不收」（不收要寫原因）；
這些操作不做成 MCP 工具，AI 不能代替管理者決定（憲法第一條第 2 款）。規則都在 charge_service。
"""

from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.system2 import presenters
from app.api.system2.deps import DbSession, SellerUser
from app.models.system2 import OrderCharge, User
from app.schemas.system2.domain import ChargeWaive, PaymentRecordOut, SellerChargeOut
from app.schemas.system2.enums import ChargeStatus, PaymentKind
from app.services.system2 import charge_service, order_service, payment_service

router = APIRouter(tags=["order-charges"])


def _charge_out(db: DbSession, charge: OrderCharge) -> SellerChargeOut:
    return presenters.seller_charge(order_service.load_order(db, charge.order_id), charge)


@router.get("/api/order-charges", response_model=list[SellerChargeOut])
def list_charges(
    user: SellerUser,
    db: DbSession,
    status: Annotated[ChargeStatus | None, Query()] = None,
) -> list[SellerChargeOut]:
    """補款列表，付款頁的「待確認補款」用 status=proposed。"""
    charges = charge_service.list_charges(db, user, status)
    orders = {
        order_id: order_service.load_order(db, order_id)
        for order_id in {c.order_id for c in charges}
    }
    return [presenters.seller_charge(orders[c.order_id], c) for c in charges]


@router.post("/api/order-charges/{charge_id}/confirm", response_model=SellerChargeOut)
def confirm(charge_id: int, user: SellerUser, db: DbSession) -> SellerChargeOut:
    """確認補款：加進取貨付款金額，通知顧客。金額不能改。"""
    return _charge_out(db, charge_service.confirm_charge(db, user, charge_id))


@router.post("/api/order-charges/{charge_id}/waive", response_model=SellerChargeOut)
def waive(charge_id: int, body: ChargeWaive, user: SellerUser, db: DbSession) -> SellerChargeOut:
    """不收補款（必填原因）。已確認的改成不收時會通知顧客。"""
    return _charge_out(db, charge_service.waive_charge(db, user, charge_id, body.reason))


@router.get("/api/payment-records", response_model=list[PaymentRecordOut])
def payment_records(
    user: SellerUser,
    db: DbSession,
    kind: Annotated[PaymentKind | None, Query()] = None,
    month: Annotated[str | None, Query(description="YYYY-MM（臺灣時間），不填是全部")] = None,
) -> list[PaymentRecordOut]:
    """付款紀錄：訂金、尾款、補款分開列出。"""
    records = payment_service.list_payment_records(db, user, kind, month)
    user_ids = {r.order.user_id for r in records}
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_(user_ids))).all())
    return [
        PaymentRecordOut(
            id=r.id,
            order_id=r.order_id,
            customer_name=names.get(r.order.user_id, ""),
            kind=r.kind,
            amount_twd=r.amount_twd,
            proof_id=r.proof_id,
            charge_id=r.charge_id,
            account_last5=r.account_last5,
            recorded_at=r.recorded_at,
            note=r.note,
        )
        for r in records
    ]
