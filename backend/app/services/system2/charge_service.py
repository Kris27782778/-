"""實際重量與超重補款（docs/10-weight-surcharge-plan.md 第 2、3 節）。

- 韓國倉收貨後，管理者逐項記錄實際重量；可以選擇同時回寫商品規格的重量。
- 品項有超重補款條件（顧客下單時同意的，存在鎖價報價的 quote_items）時，
  程式依條件算出建議補款（proposed），管理者確認（confirmed）或不收（waived，必填原因）。
- 原成交價、訂金、尾款都不改；確認的補款加進取貨付款金額，和尾款一起由賣貨便代收。
- 金額只由 pricing_service 計算，管理者不能自己輸入金額，AI 也沒有這些工具（憲法第一條第 2 款）。
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.system2 import Order, OrderCharge, OrderItem
from app.schemas.system2.enums import (
    BatchStatus,
    ChargeKind,
    ChargeStatus,
    HistoryKind,
    LogisticsStatus,
    WeightType,
)
from app.services.system2 import notification_service, order_service, pricing_service
from app.services.system2.errors import InvalidTransition, NotFound, ValidationFailed
from app.services.system2.permission_service import Action, Actor, require

L = LogisticsStatus
MAX_WEIGHT_G = 100_000  # 一個品項 100 kg，超過一定是輸入錯誤
REASON_MAX = 200


def _index(status: LogisticsStatus) -> int:
    return order_service.logistics_index(status)


def _cod_fixed(order: Order) -> bool:
    """寄 7-ELEVEN 之後，賣貨便的代收金額已經定了，補款不能再變。"""
    return _index(order.logistics_status) >= _index(order_service.COD_FROM)


def item_name(item: OrderItem) -> str:
    return f"{item.variant.product.name}（{item.variant.spec}）"


def _kg(grams: int) -> str:
    return f"{Decimal(grams) / 1000:.2f}".rstrip("0").rstrip(".")


def check_record_weight(order: Order, item: OrderItem) -> tuple[bool, str]:
    """現在能不能記錄或修改這個品項的實際重量。後台用來決定要不要顯示按鈕。"""
    if order.status not in order_service.LOGISTICS_EDITABLE:
        label = order_service.STATUS_LABELS[order.status]
        return False, f"訂單是「{label}」，不能記錄實際重量"
    if _index(order.logistics_status) < _index(L.KR_RECEIVED):
        return False, "商品送達韓國倉（物流「韓國倉已收貨」）之後才能記錄實際重量"
    if order.batch is not None and order.batch.status == BatchStatus.SETTLED:
        return False, f"集運批次 #{order.batch.id} 已結算，運費照當時的重量分攤，不能再改重量"
    if order_service.item_terms(order, item) is not None and _cod_fixed(order):
        return False, "已經寄出 7-ELEVEN，有補款條件的品項不能再改重量"
    if any(
        c.order_item_id == item.id and c.status == ChargeStatus.CONFIRMED for c in order.charges
    ):
        return False, "這個品項的補款已經確認，要改重量請先改成不收補款"
    return True, ""


def check_decide_charge(order: Order, charge: OrderCharge) -> tuple[bool, str]:
    """現在能不能確認或改成不收這筆補款。後台用來決定要不要顯示按鈕。"""
    if charge.status not in (ChargeStatus.PROPOSED, ChargeStatus.CONFIRMED):
        return False, f"這筆補款是「{order_service.CHARGE_LABELS[charge.status]}」"
    if _cod_fixed(order):
        return False, "已經寄出 7-ELEVEN，取貨付款金額不能再改"
    return True, ""


def record_actual_weight(
    db: Session,
    actor: Actor,
    order_id: int,
    item_id: int,
    actual_weight_g: int,
    *,
    update_variant: bool = False,
    now: datetime | None = None,
) -> tuple[Order, OrderCharge | None]:
    """記錄（或修改）實際重量。有補款條件時回傳新的建議補款（沒超過門檻回傳 None）。

    PUT /api/orders/{id}/items/{item_id}/actual-weight。已鎖價的訂單金額不會因此改變。
    """
    require(actor, Action.RECORD_WEIGHT)
    now = now or datetime.now(UTC)
    if not 0 < actual_weight_g <= MAX_WEIGHT_G:
        raise ValidationFailed(f"實際重量要在 1～{MAX_WEIGHT_G:,} 公克之間")
    order = order_service.load_order(db, order_id)
    item = next((i for i in order.items if i.id == item_id), None)
    if item is None:
        raise NotFound("這筆訂單沒有這個品項", order_id=order_id, item_id=item_id)
    allowed, reason = check_record_weight(order, item)
    if not allowed:
        raise InvalidTransition(reason, order_id=order_id, item_id=item_id)

    old = item.actual_weight_g
    item.actual_weight_g = actual_weight_g
    item.weighed_at = now
    item.weighed_by = actor.id
    order_service._record(
        order,
        HistoryKind.WEIGHT,
        str(old) if old is not None else None,
        str(actual_weight_g),
        actor,
        item_name(item),
    )
    if update_variant:
        _update_variant_weight(order, item, actor, now)

    charge = _propose(order, item, actor, now)
    db.commit()
    return order, charge


def _update_variant_weight(order: Order, item: OrderItem, actor: Actor, now: datetime) -> None:
    """實測值回寫商品規格（每件重量＝總重 ÷ 數量），之後的報價都用新重量。"""
    variant = item.variant
    per_unit = int((Decimal(item.actual_weight_g or 0) / item.qty).to_integral_value(ROUND_HALF_UP))
    variant.weight_g = max(1, per_unit)
    variant.weight_type = WeightType.MEASURED
    variant.weight_source = f"訂單 #{order.id} 實際秤重"
    variant.weight_confirmed_at = now
    variant.weight_confirmed_by = actor.id


def _propose(order: Order, item: OrderItem, actor: Actor, now: datetime) -> OrderCharge | None:
    """依顧客同意的條件算建議補款。舊的待確認建議作廢；沒有條件或沒超過門檻就不建立。"""
    terms = order_service.item_terms(order, item)
    if terms is None:
        return None
    for old in order.charges:
        if old.order_item_id == item.id and old.status == ChargeStatus.PROPOSED:
            _set_status(order, old, ChargeStatus.CANCELLED, actor, now, "重量修改，重新計算")
    divisor = order.quote.divisor.value
    result = _calculate(order, item, item.actual_weight_g or 0)
    if result.amount_twd == 0:
        return None
    charge = OrderCharge(
        order_item_id=item.id,
        kind=ChargeKind.OVERWEIGHT,
        status=ChargeStatus.PROPOSED,
        amount_twd=result.amount_twd,
        basis={
            "threshold_per_unit_g": terms.surcharge_threshold_g,
            "qty": item.qty,
            "threshold_g": result.threshold_g,
            "actual_weight_g": result.actual_weight_g,
            "excess_g": result.excess_g,
            "currency": str(terms.surcharge_currency),
            "rate": str(terms.surcharge_rate),
            "divisor": str(divisor),
        },
        created_by=actor.id,
        created_at=now,
    )
    order.charges.append(charge)
    order_service._record(
        order, HistoryKind.CHARGE, None, ChargeStatus.PROPOSED, actor, _charge_note(item, charge)
    )
    return charge


def _calculate(
    order: Order, item: OrderItem, actual_weight_g: int
) -> pricing_service.OverweightSurcharge:
    """依顧客同意的條件與報價時的除數算補款（呼叫前要確定有條件）。"""
    terms = order_service.item_terms(order, item)
    assert terms is not None
    assert terms.surcharge_currency is not None and terms.surcharge_rate is not None
    return pricing_service.calculate_overweight_surcharge(
        threshold_per_unit_g=terms.surcharge_threshold_g or 0,
        qty=item.qty,
        actual_weight_g=actual_weight_g,
        currency=terms.surcharge_currency,
        rate=terms.surcharge_rate,
        divisor=order.quote.divisor.value,
    )


def preview_surcharge(
    db: Session, actor: Actor, order_id: int, item_id: int, actual_weight_g: int
) -> tuple[Order, OrderItem, pricing_service.OverweightSurcharge | None]:
    """記錄重量前的即時試算（GET .../surcharge-preview），不寫入。沒有條件回傳 None。

    給後台對話框顯示「這個重量會產生多少補款」，數字一樣只由 pricing_service 計算。
    """
    require(actor, Action.RECORD_WEIGHT)
    if not 0 < actual_weight_g <= MAX_WEIGHT_G:
        raise ValidationFailed(f"實際重量要在 1～{MAX_WEIGHT_G:,} 公克之間")
    order = order_service.load_order(db, order_id)
    item = next((i for i in order.items if i.id == item_id), None)
    if item is None:
        raise NotFound("這筆訂單沒有這個品項", order_id=order_id, item_id=item_id)
    if order_service.item_terms(order, item) is None:
        return order, item, None
    return order, item, _calculate(order, item, actual_weight_g)


def _charge_note(item: OrderItem, charge: OrderCharge) -> str:
    return f"{item_name(item)}：NT${charge.amount_twd}"


def _set_status(
    order: Order,
    charge: OrderCharge,
    to_status: ChargeStatus,
    actor: Actor,
    now: datetime,
    note: str = "",
) -> None:
    order_service._record(
        order,
        HistoryKind.CHARGE,
        charge.status,
        to_status,
        actor,
        note or _charge_note(charge.item, charge),
    )
    charge.status = to_status
    charge.decided_by = actor.id
    charge.decided_at = now


def _load_charge(db: Session, charge_id: int) -> tuple[Order, OrderCharge]:
    charge = db.get(OrderCharge, charge_id)
    if charge is None:
        raise NotFound("找不到這筆補款", charge_id=charge_id)
    order = order_service.load_order(db, charge.order_id)
    charge = next(c for c in order.charges if c.id == charge_id)
    return order, charge


def confirm_charge(
    db: Session, actor: Actor, charge_id: int, *, now: datetime | None = None
) -> OrderCharge:
    """確認補款（POST /api/order-charges/{id}/confirm）：金額是程式算的，管理者只能照收或不收。"""
    require(actor, Action.DECIDE_CHARGE)
    now = now or datetime.now(UTC)
    order, charge = _load_charge(db, charge_id)
    if charge.status != ChargeStatus.PROPOSED:
        label = order_service.CHARGE_LABELS[charge.status]
        raise InvalidTransition(f"這筆補款是「{label}」，不能確認", charge_id=charge_id)
    if _cod_fixed(order):
        raise InvalidTransition("已經寄出 7-ELEVEN，不能再加收補款", charge_id=charge_id)
    _set_status(order, charge, ChargeStatus.CONFIRMED, actor, now)
    basis = charge.basis
    notification_service.notify(
        db,
        order.user_id,
        "surcharge_confirmed",
        order_id=order.id,
        item_name=item_name(charge.item),
        actual_kg=_kg(int(basis["actual_weight_g"])),
        threshold_kg=_kg(int(basis["threshold_g"])),
        amount_twd=charge.amount_twd,
    )
    db.commit()
    return charge


def waive_charge(
    db: Session, actor: Actor, charge_id: int, reason: str, *, now: datetime | None = None
) -> OrderCharge:
    """不收補款（POST /api/order-charges/{id}/waive），原因必填。已確認的也可以改成不收。"""
    require(actor, Action.DECIDE_CHARGE)
    now = now or datetime.now(UTC)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationFailed("不收補款一定要寫原因")
    if len(reason) > REASON_MAX:
        raise ValidationFailed(f"原因最多 {REASON_MAX} 字")
    order, charge = _load_charge(db, charge_id)
    if charge.status not in (ChargeStatus.PROPOSED, ChargeStatus.CONFIRMED):
        label = order_service.CHARGE_LABELS[charge.status]
        raise InvalidTransition(f"這筆補款是「{label}」，不能改成不收", charge_id=charge_id)
    if _cod_fixed(order):
        raise InvalidTransition("已經寄出 7-ELEVEN，取貨付款金額不能再改", charge_id=charge_id)
    was_confirmed = charge.status == ChargeStatus.CONFIRMED
    charge.reason = reason
    _set_status(
        order, charge, ChargeStatus.WAIVED, actor, now, f"{item_name(charge.item)}：{reason}"
    )
    if was_confirmed:
        # 顧客已經收到補款通知，要告訴他不收了
        notification_service.notify(
            db,
            order.user_id,
            "surcharge_waived",
            order_id=order.id,
            item_name=item_name(charge.item),
        )
    db.commit()
    return charge


def list_charges(
    db: Session, actor: Actor, status: ChargeStatus | None = None
) -> Sequence[OrderCharge]:
    """補款列表（GET /api/order-charges，付款頁的「待確認補款」用）。"""
    require(actor, Action.DECIDE_CHARGE)
    query = (
        select(OrderCharge)
        .options(selectinload(OrderCharge.item).selectinload(OrderItem.variant))
        .order_by(OrderCharge.id.desc())
    )
    if status is not None:
        query = query.where(OrderCharge.status == status)
    return db.scalars(query).all()
