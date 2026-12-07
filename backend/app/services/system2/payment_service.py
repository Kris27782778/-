"""付款登記（模擬，不接真實金流，憲法第三條第 5 款）。

規則（2026-12-01 與 A 負責人確認）：
- 已接單後，顧客匯訂金並上傳匯款證明（截圖、金額、帳號末五碼）；上傳沒有期限。
- 同一訂單同時只有一筆待核對。
- 管理者核對：金額不少於應付訂金就能核准，多付的部分從尾款扣；少付只能退回並寫原因。
- 核准後才算已付訂金、才能開始採購。核准或退回都通知顧客。
- 上傳證明後付款狀態是「訂金待核對」，退回時回到「未付款」（2026-12-06 起）。
- 尾款：物流到「已到店」或「已取貨」後由管理者登記入帳（賣貨便取貨後才撥款），
  金額由系統帶入（成交價 − 已收訂金 ＋ 台灣運費），不能改。取貨不等於付清。
- 付款資訊（匯到哪個帳號）只來自 payment_settings，不讓 AI 自己說（C10）。

上傳檔案本身（格式、大小、存放位置）由 API 層處理，這裡只收存好的相對路徑。
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.system2 import Order, PaymentProof, PaymentRecord, PaymentSettings
from app.schemas.system2.enums import (
    ChargeStatus,
    OrderStatus,
    PaymentKind,
    PaymentStatus,
    ProofStatus,
)
from app.services.system2 import notification_service, order_service
from app.services.system2.dashboard_service import month_range, parse_month
from app.services.system2.errors import InvalidTransition, NotFound, ValidationFailed
from app.services.system2.permission_service import Action, Actor, require

_LAST5 = re.compile(r"^\d{5}$")
MAX_AMOUNT_TWD = 1_000_000


# ─────────────────────────── 付款資訊 ───────────────────────────


@dataclass(frozen=True)
class PaymentInfo:
    """顧客問「怎麼付款」時唯一的答案來源。"""

    deposit_instructions: str
    bank_name: str
    account_name: str
    account_number: str
    balance_instructions: str


def get_payment_info(db: Session) -> PaymentInfo:
    settings = db.scalar(select(PaymentSettings).order_by(PaymentSettings.id.desc()).limit(1))
    if settings is None:
        raise NotFound("尚未設定付款資訊，請洽管理者")
    return PaymentInfo(
        deposit_instructions=settings.deposit_instructions,
        bank_name=settings.bank_name,
        account_name=settings.account_name,
        account_number=settings.account_number,
        balance_instructions=settings.balance_instructions,
    )


# ─────────────────────────── 訂金：匯款證明 ───────────────────────────


def _load_proof(db: Session, proof_id: int) -> PaymentProof:
    proof = db.get(PaymentProof, proof_id)
    if proof is None:
        raise NotFound("找不到這筆匯款證明", proof_id=proof_id)
    return proof


def get_proof(db: Session, actor: Actor, proof_id: int) -> PaymentProof:
    """看匯款證明（含截圖路徑）：只有本人與管理者。"""
    proof = _load_proof(db, proof_id)
    require(actor, Action.VIEW_PAYMENT_PROOF, owner_id=proof.user_id)
    return proof


def list_proofs(db: Session, actor: Actor, status: ProofStatus | None = None) -> list[PaymentProof]:
    require(actor, Action.REVIEW_PAYMENT_PROOF)
    stmt = select(PaymentProof)
    if status is not None:
        stmt = stmt.where(PaymentProof.status == status)
    return list(db.scalars(stmt.order_by(PaymentProof.id)))


def check_submit_proof(order: Order) -> tuple[bool, str]:
    """現在能不能上傳訂金匯款證明。回傳 (是否允許, 不允許的原因)；顧客頁用來決定是否顯示上傳。"""
    if order.status != OrderStatus.CONFIRMED:
        return False, "訂單接單後才能上傳訂金匯款證明"
    if (
        order_service.has_pending_proof(order)
        or order.payment_status == PaymentStatus.DEPOSIT_PENDING
    ):
        return False, "已有一筆匯款證明等待核對，請等管理者處理"
    if order.payment_status != PaymentStatus.UNPAID:
        return False, "這筆訂單的訂金已經確認收款了"
    if order_service.proposed_adjustment(order) is not None:
        return False, "訂單有商品缺貨，請先決定接受修改或整筆取消"
    return True, ""


def submit_proof(
    db: Session,
    actor: Actor,
    order_id: int,
    *,
    amount_twd: int,
    account_last5: str,
    file_path: str,
) -> PaymentProof:
    """顧客上傳訂金匯款證明。"""
    order = order_service.load_order(db, order_id)
    require(actor, Action.SUBMIT_PAYMENT_PROOF, owner_id=order.user_id)
    allowed, reason = check_submit_proof(order)
    if not allowed:
        raise InvalidTransition(reason, order_id=order_id)
    if not 0 < amount_twd <= MAX_AMOUNT_TWD:
        raise ValidationFailed("匯款金額不正確")
    account_last5 = account_last5.strip()
    if not _LAST5.match(account_last5):
        raise ValidationFailed("帳號末五碼必須是 5 位數字")
    if not file_path.strip():
        raise ValidationFailed("請附上匯款截圖")

    proof = PaymentProof(
        order_id=order.id,
        user_id=order.user_id,
        file_path=file_path.strip(),
        amount_twd=amount_twd,
        account_last5=account_last5,
    )
    order.proofs.append(proof)
    order_service.set_payment_status(order, PaymentStatus.DEPOSIT_PENDING, actor)
    notification_service.notify(
        db, order.user_id, "proof_submitted", order_id=order.id, amount_twd=amount_twd
    )
    db.commit()
    return proof


def _pending_for_review(db: Session, actor: Actor, proof_id: int) -> tuple[PaymentProof, Order]:
    require(actor, Action.REVIEW_PAYMENT_PROOF)
    proof = _load_proof(db, proof_id)
    if proof.status != ProofStatus.PENDING:
        raise InvalidTransition("這筆匯款證明已經處理過了", proof_id=proof_id)
    return proof, order_service.load_order(db, proof.order_id)


def approve_proof(db: Session, actor: Actor, proof_id: int, note: str = "") -> PaymentProof:
    """確認收款：金額不少於應付訂金才能核准，多付從尾款扣。"""
    proof, order = _pending_for_review(db, actor, proof_id)
    if order.status != OrderStatus.CONFIRMED:
        raise InvalidTransition("訂單不是「已成立，待付訂金」，不能核准訂金", order_id=order.id)
    if proof.amount_twd < order.deposit_twd:
        raise ValidationFailed(
            f"匯款金額 NT${proof.amount_twd} 少於應付訂金 NT${order.deposit_twd}，只能退回",
            amount_twd=proof.amount_twd,
            deposit_twd=order.deposit_twd,
        )
    now = datetime.now(UTC)
    proof.status = ProofStatus.APPROVED
    proof.reviewed_by = actor.id
    proof.reviewed_at = now
    order.payments.append(
        PaymentRecord(
            kind=PaymentKind.DEPOSIT,
            amount_twd=proof.amount_twd,
            proof_id=proof.id,
            recorded_by=actor.id,
            recorded_at=now,
            note=note.strip(),
        )
    )
    order_service.set_payment_status(order, PaymentStatus.DEPOSIT_PAID, actor, note.strip())
    notification_service.notify(
        db, order.user_id, "proof_approved", order_id=order.id, amount_twd=proof.amount_twd
    )
    db.commit()
    return proof


def reject_proof(db: Session, actor: Actor, proof_id: int, reason: str) -> PaymentProof:
    """退回匯款證明：原因必填，顧客收到通知後重新上傳。"""
    reason = (reason or "").strip()
    if not reason:
        raise ValidationFailed("退回匯款證明一定要寫原因")
    proof, order = _pending_for_review(db, actor, proof_id)
    proof.status = ProofStatus.REJECTED
    proof.reject_reason = reason
    proof.reviewed_by = actor.id
    proof.reviewed_at = datetime.now(UTC)
    if order.payment_status == PaymentStatus.DEPOSIT_PENDING:
        order_service.set_payment_status(order, PaymentStatus.UNPAID, actor, reason)
    notification_service.notify(
        db, order.user_id, "proof_rejected", order_id=order.id, reason=reason
    )
    db.commit()
    return proof


# ─────────────────────────── 尾款 ───────────────────────────


def balance_due(db: Session, order: Order) -> int:
    """取貨時要付的金額（尾款 ＋ 台灣運費 ＋ 已確認的超重補款），由賣貨便代收。"""
    return order_service.order_payment(db, order).cod_twd


def check_record_balance(order: Order) -> tuple[bool, str]:
    """現在能不能登記尾款。回傳 (是否允許, 不允許的原因)；後台用來決定要不要顯示按鈕。"""
    if order.payment_status == PaymentStatus.PAID:
        return False, "這筆訂單的尾款已經登記過了"
    if order.logistics_status not in order_service.BALANCE_RECORDABLE:
        return False, "到取貨門市或取貨後才能登記尾款（賣貨便取貨後撥款）"
    if order.payment_status != PaymentStatus.BALANCE_PENDING:
        return False, "付款狀態不是「尾款待收」，不能登記尾款"
    return True, ""


def record_balance(db: Session, actor: Actor, order_id: int, note: str = "") -> PaymentRecord:
    """登記尾款入帳。金額由系統帶入，管理者只按「已收到」。"""
    require(actor, Action.RECORD_BALANCE)
    order = order_service.load_order(db, order_id)
    allowed, reason = check_record_balance(order)
    if not allowed:
        raise InvalidTransition(reason, order_id=order_id)
    payment = order_service.order_payment(db, order)
    # 尾款（含台灣運費）與每筆超重補款分開記錄，查得到補款收了多少（docs/10 第 3.3 節）
    record = PaymentRecord(
        kind=PaymentKind.BALANCE,
        amount_twd=payment.balance_twd + payment.tw_shipping_twd,
        recorded_by=actor.id,
        note=note.strip(),
    )
    order.payments.append(record)
    for charge in order.charges:
        if charge.status == ChargeStatus.CONFIRMED and charge.amount_twd > 0:
            order.payments.append(
                PaymentRecord(
                    kind=PaymentKind.SURCHARGE,
                    amount_twd=charge.amount_twd,
                    charge_id=charge.id,
                    recorded_by=actor.id,
                    note=note.strip(),
                )
            )
    order_service.set_payment_status(order, PaymentStatus.PAID, actor, note.strip())
    notification_service.notify(db, order.user_id, "balance_paid", order_id=order.id)
    db.commit()
    return record


def list_payment_records(
    db: Session,
    actor: Actor,
    kind: PaymentKind | None = None,
    month: str | None = None,
) -> list[PaymentRecord]:
    """付款紀錄（GET /api/payment-records，付款頁用）：月份是臺灣時間、依登記時間，新的在前。"""
    require(actor, Action.RECORD_BALANCE)
    stmt = select(PaymentRecord)
    if kind is not None:
        stmt = stmt.where(PaymentRecord.kind == kind)
    if month:
        start, end = month_range(*parse_month(month))
        stmt = stmt.where(PaymentRecord.recorded_at >= start, PaymentRecord.recorded_at < end)
    return list(
        db.scalars(stmt.order_by(PaymentRecord.recorded_at.desc(), PaymentRecord.id.desc()))
    )
