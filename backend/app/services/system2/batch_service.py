"""集運批次與實際成本（docs/11-stock-batch-exception-plan.md 第 4 節）。

流程：建立批次（open，可加減訂單）→ 批次寄出（shipped，整批改成「已寄往台灣」）→
收到集運帳單後結算（settled，分攤運費、數字鎖住）→ 填錯可以修正結算（必填原因）。

原則：
- 建立、寄出、結算都不做成 MCP 工具，只由管理者在物流頁按按鈕（憲法第一條第 2 款）。
  pricing-mcp 的 allocate_batch_shipping 只算不寫。
- 預期帳單由程式算：實際總重量無條件進位到整公斤（最低 1 公斤），乘上各品項鎖價時的運費費率
  （依重量加權）。帳單才是事實：和預期不同時，管理者要勾選「以帳單為準」並寫原因。
- 分攤照實際重量比例，四捨五入的零頭給最重的品項，加總一定等於帳單；
  換台幣用每筆訂單鎖價時的除數，實際毛利和預估毛利的差才只來自運費與採購價。
- 顧客不受影響：運費差額由店家吸收，只有事先同意的超重補款會向顧客收（docs/10）。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.system2 import (
    AdminQuote,
    BatchAllocation,
    Order,
    OrderItem,
    Quote,
    ShippingBatch,
)
from app.schemas.system2.enums import (
    BatchStatus,
    FreightCurrency,
    LogisticsStatus,
    OrderStatus,
)
from app.services.system2 import order_service
from app.services.system2.errors import InvalidTransition, NotFound, ValidationFailed
from app.services.system2.permission_service import Action, Actor, require

L = LogisticsStatus
B = BatchStatus
REASON_MAX = 300
BATCH_MAX_ORDERS = 100
# 可以加入批次的物流狀態：在韓國倉、還沒寄往台灣
JOINABLE = frozenset({L.KR_RECEIVED, L.AWAITING_CONSOLIDATION})
_CENT = Decimal("0.01")


def _reason(text: str, label: str = "原因") -> str:
    text = (text or "").strip()
    if not text:
        raise ValidationFailed(f"請填寫{label}")
    if len(text) > REASON_MAX:
        raise ValidationFailed(f"{label}不能超過 {REASON_MAX} 字")
    return text


def _batch_query():  # type: ignore[no-untyped-def]
    return select(ShippingBatch).options(
        selectinload(ShippingBatch.orders)
        .selectinload(Order.items)
        .selectinload(OrderItem.variant),
        selectinload(ShippingBatch.allocations),
    )


def load_batch(db: Session, batch_id: int) -> ShippingBatch:
    batch = db.scalar(_batch_query().where(ShippingBatch.id == batch_id))
    if batch is None:
        raise NotFound("找不到這個集運批次", batch_id=batch_id)
    return batch


def list_batches(db: Session, actor: Actor) -> list[ShippingBatch]:
    require(actor, Action.MANAGE_BATCH)
    return list(db.scalars(_batch_query().order_by(ShippingBatch.id.desc())))


# ─────────────────────────── 純函式：計費重量、分攤 ───────────────────────────


def chargeable_kg(total_weight_g: int) -> int:
    """計費公斤數：無條件進位到整公斤，最低 1 公斤。"""
    return max(1, -(-total_weight_g // 1000))


def allocate(total: int, weights: Sequence[int]) -> list[int]:
    """把 total 照 weights 比例分成整數，四捨五入的零頭給最重的一項，加總一定等於 total。"""
    if not weights:
        return []
    weight_sum = sum(weights)
    if weight_sum <= 0:
        raise ValidationFailed("實際重量加總是 0，不能分攤")
    shares = [
        int((Decimal(total) * w / weight_sum).to_integral_value(rounding=ROUND_HALF_UP))
        for w in weights
    ]
    heaviest = max(range(len(weights)), key=lambda i: (weights[i], -i))
    shares[heaviest] += total - sum(shares)
    return shares


# ─────────────────────────── 每個品項鎖價時的條件 ───────────────────────────


@dataclass(frozen=True)
class LineTerms:
    """一個品項鎖價時的條件：除數、運費費率（韓幣／公斤）、報價時的採購與國際運費（台幣）。"""

    divisor: Decimal
    rate_krw_per_kg: Decimal
    quoted_purchase_twd: Decimal  # 報價時的採購成本（依目前數量）
    quoted_freight_twd: Decimal  # 報價時的國際運費（依目前數量）


def line_terms(db: Session, order: Order, item: OrderItem) -> LineTerms:
    quote: Quote = order.quote
    divisor = Decimal(quote.divisor.value)
    if quote.admin_quote_id is not None:
        admin = db.get(AdminQuote, quote.admin_quote_id)
        line = (
            next((i for i in admin.items if i.variant_id == item.variant_id), None)
            if admin
            else None
        )
        if line is None or not line.qty:
            raise NotFound("找不到這個品項的管理者報價", order_id=order.id)
        rate = Decimal(line.freight_rate)
        if line.freight_currency == FreightCurrency.TWD:
            rate = rate * divisor  # 台幣費率換成韓幣，才能和其他訂單一起算預期帳單
        per_unit = Decimal(item.qty) / line.qty
        return LineTerms(
            divisor=divisor,
            rate_krw_per_kg=rate,
            quoted_purchase_twd=Decimal(line.purchase_cost_twd) * per_unit,
            quoted_freight_twd=Decimal(line.intl_freight_twd) * per_unit,
        )
    line = next((i for i in quote.items if i.variant_id == item.variant_id), None)
    if line is None:
        raise NotFound("找不到這個品項的報價", order_id=order.id)
    rate = Decimal(line.shipping_krw_per_kg or 0)
    weight_kg = Decimal(line.unit_weight_g) / 1000 * item.qty
    return LineTerms(
        divisor=divisor,
        rate_krw_per_kg=rate,
        quoted_purchase_twd=Decimal(line.unit_price_krw) * item.qty / divisor,
        quoted_freight_twd=weight_kg * rate / divisor,
    )


# ─────────────────────────── 建立、加減訂單 ───────────────────────────


def check_joinable(order: Order) -> tuple[bool, str]:
    if order.status != OrderStatus.PROCESSING or order.logistics_status not in JOINABLE:
        return False, "只有「韓國倉已收貨」或「等待集運」的訂單能加入集運批次"
    if order.batch_id is not None:
        return False, f"已經在集運批次 #{order.batch_id}"
    return True, ""


def _open(batch: ShippingBatch) -> None:
    if batch.status != B.OPEN:
        raise InvalidTransition("批次已經寄出，不能再加減訂單", batch_id=batch.id)


def _join(db: Session, actor: Actor, batch: ShippingBatch, order_ids: Sequence[int]) -> None:
    ids = list(dict.fromkeys(order_ids))
    if not ids:
        raise ValidationFailed("請至少選一筆訂單")
    if len(batch.orders) + len(ids) > BATCH_MAX_ORDERS:
        raise ValidationFailed(f"一個批次最多 {BATCH_MAX_ORDERS} 筆訂單")
    orders = {o.id: o for o in db.scalars(order_service._order_query().where(Order.id.in_(ids)))}
    problems: list[str] = []
    for order_id in ids:
        order = orders.get(order_id)
        if order is None:
            problems.append(f"#{order_id}：找不到這筆訂單")
            continue
        allowed, why = check_joinable(order)
        if not allowed:
            problems.append(f"#{order_id}：{why}")
    if problems:
        raise InvalidTransition(
            f"有 {len(problems)} 筆不能加入，整批都沒有改。" + "；".join(problems)
        )
    for order_id in ids:
        order = orders[order_id]
        batch.orders.append(order)
        if order.logistics_status == L.KR_RECEIVED:
            # 加入批次就是「等待集運」
            order_service._apply_logistics(
                db, actor, order, L.AWAITING_CONSOLIDATION, f"加入集運批次 #{batch.id}"
            )


def create_batch(
    db: Session, actor: Actor, order_ids: Sequence[int], note: str = ""
) -> ShippingBatch:
    """建立批次（POST /api/batches）。任何一筆不能加入就整批不建。"""
    require(actor, Action.MANAGE_BATCH)
    batch = ShippingBatch(note=(note or "").strip()[:REASON_MAX], created_by=actor.id)
    db.add(batch)
    db.flush()
    _join(db, actor, batch, order_ids)
    db.commit()
    return load_batch(db, batch.id)


def add_orders(db: Session, actor: Actor, batch_id: int, order_ids: Sequence[int]) -> ShippingBatch:
    require(actor, Action.MANAGE_BATCH)
    batch = load_batch(db, batch_id)
    _open(batch)
    _join(db, actor, batch, order_ids)
    db.commit()
    return load_batch(db, batch_id)


def remove_order(db: Session, actor: Actor, batch_id: int, order_id: int) -> ShippingBatch:
    """移出訂單：物流維持「等待集運」，之後可以加進別的批次。"""
    require(actor, Action.MANAGE_BATCH)
    batch = load_batch(db, batch_id)
    _open(batch)
    order = next((o for o in batch.orders if o.id == order_id), None)
    if order is None:
        raise NotFound("這筆訂單不在這個批次", order_id=order_id)
    batch.orders.remove(order)
    db.commit()
    return load_batch(db, batch_id)


def delete_batch(db: Session, actor: Actor, batch_id: int) -> None:
    """刪除還沒寄出、沒有訂單的批次。"""
    require(actor, Action.MANAGE_BATCH)
    batch = load_batch(db, batch_id)
    _open(batch)
    if batch.orders:
        raise InvalidTransition("批次裡還有訂單，請先移出", batch_id=batch_id)
    db.delete(batch)
    db.commit()


# ─────────────────────────── 寄出 ───────────────────────────


def ship_blockers(batch: ShippingBatch) -> list[str]:
    """批次寄出前要處理的事：每個品項都要有實際重量（分攤要用到），每筆都要能改成已寄往台灣。"""
    if batch.status != B.OPEN:
        return ["批次已經寄出"]
    if not batch.orders:
        return ["批次裡沒有訂單"]
    problems: list[str] = []
    for order in batch.orders:
        missing = [i for i in order.items if i.actual_weight_g is None]
        if missing:
            names = "、".join(f"{i.variant.product.name}（{i.variant.spec}）" for i in missing)
            problems.append(f"#{order.id}：{names} 還沒記錄實際重量")
            continue
        allowed, why = order_service.check_logistics(order, L.SHIPPED_TW, via_batch=True)
        if not allowed:
            problems.append(f"#{order.id}：{why}")
    return problems


def ship_batch(db: Session, actor: Actor, batch_id: int, note: str = "") -> ShippingBatch:
    """批次寄出（POST /api/batches/{id}/ship）：整批改成「已寄往台灣」，任何一筆不行就整批不改。"""
    require(actor, Action.MANAGE_BATCH)
    batch = load_batch(db, batch_id)
    problems = ship_blockers(batch)
    if problems:
        raise InvalidTransition("批次不能寄出，整批都沒有改。" + "；".join(problems))
    note = (note or "").strip() or f"集運批次 #{batch.id} 寄出"
    for order in batch.orders:
        order_service._apply_logistics(db, actor, order, L.SHIPPED_TW, note)
    batch.total_weight_g = sum(int(i.actual_weight_g or 0) for o in batch.orders for i in o.items)
    batch.status = B.SHIPPED
    batch.shipped_at = datetime.now(UTC)
    db.commit()
    return load_batch(db, batch_id)


# ─────────────────────────── 結算 ───────────────────────────


@dataclass(frozen=True)
class AllocationLine:
    order_id: int
    order_item_id: int
    name: str
    weight_g: int
    cost_krw: int
    divisor: Decimal
    cost_twd: Decimal


@dataclass(frozen=True)
class Settlement:
    total_weight_g: int
    chargeable_kg: int
    expected_cost_krw: int
    billed_kg: int
    actual_cost_krw: int
    difference_krw: int  # 帳單－預期
    lines: list[AllocationLine]


def _lines(db: Session, batch: ShippingBatch) -> list[tuple[Order, OrderItem, LineTerms]]:
    out = []
    for order in batch.orders:
        for item in order.items:
            out.append((order, item, line_terms(db, order, item)))
    return out


def expected_cost(db: Session, batch: ShippingBatch) -> tuple[int, int, int]:
    """預期帳單：回傳（實際總重量 g、計費公斤、預期金額韓幣）。費率依各品項重量加權。"""
    lines = _lines(db, batch)
    total_g = sum(int(item.actual_weight_g or 0) for _, item, _ in lines)
    kg = chargeable_kg(total_g)
    if total_g == 0:
        return 0, kg, 0
    weighted = sum(
        (
            Decimal(int(item.actual_weight_g or 0)) * terms.rate_krw_per_kg
            for _, item, terms in lines
        ),
        Decimal(0),
    )
    amount = (weighted / total_g * kg).to_integral_value(rounding=ROUND_CEILING)
    return total_g, kg, int(amount)


def preview_settlement(
    db: Session, actor: Actor, batch_id: int, billed_kg: int | None, actual_cost_krw: int | None
) -> Settlement:
    """結算試算（不寫入）：預期帳單、和帳單的差額、每個品項分到的運費。

    billed_kg、actual_cost_krw 沒給就用預期值（還沒收到帳單時給 AI 與畫面參考）。
    """
    require(actor, Action.VIEW_INTERNAL_COST)
    batch = load_batch(db, batch_id)
    if batch.status == B.OPEN:
        raise InvalidTransition("批次還沒寄出，寄出後才能結算", batch_id=batch_id)
    return _settlement(db, batch, billed_kg, actual_cost_krw)


def _settlement(
    db: Session, batch: ShippingBatch, billed_kg: int | None, actual_cost_krw: int | None
) -> Settlement:
    lines = _lines(db, batch)
    if any(item.actual_weight_g is None for _, item, _ in lines):
        raise ValidationFailed("批次裡有品項沒有實際重量，不能分攤")
    total_g, kg, expected = expected_cost(db, batch)
    billed = kg if billed_kg is None else int(billed_kg)
    cost = expected if actual_cost_krw is None else int(actual_cost_krw)
    if billed <= 0:
        raise ValidationFailed("計費公斤數要大於 0")
    if cost < 0:
        raise ValidationFailed("帳單金額不能是負數")
    shares = allocate(cost, [int(item.actual_weight_g or 0) for _, item, _ in lines])
    allocation = [
        AllocationLine(
            order_id=order.id,
            order_item_id=item.id,
            name=f"{item.variant.product.name}（{item.variant.spec}）",
            weight_g=int(item.actual_weight_g or 0),
            cost_krw=share,
            divisor=terms.divisor,
            cost_twd=(Decimal(share) / terms.divisor).quantize(_CENT, ROUND_HALF_UP),
        )
        for (order, item, terms), share in zip(lines, shares, strict=True)
    ]
    return Settlement(
        total_weight_g=total_g,
        chargeable_kg=kg,
        expected_cost_krw=expected,
        billed_kg=billed,
        actual_cost_krw=cost,
        difference_krw=cost - expected,
        lines=allocation,
    )


def _write(
    db: Session, actor: Actor, batch: ShippingBatch, settlement: Settlement, reason: str
) -> None:
    batch.allocations.clear()
    db.flush()
    for line in settlement.lines:
        batch.allocations.append(
            BatchAllocation(
                order_item_id=line.order_item_id,
                weight_g=line.weight_g,
                cost_krw=line.cost_krw,
                divisor=line.divisor,
                cost_twd=line.cost_twd,
            )
        )
    now = datetime.now(UTC)
    batch.total_weight_g = settlement.total_weight_g
    batch.billed_kg = settlement.billed_kg
    batch.actual_cost_krw = settlement.actual_cost_krw
    batch.expected_cost_krw = settlement.expected_cost_krw
    batch.bill_reason = reason
    batch.settled_at = now
    batch.settled_by = actor.id
    batch.status = B.SETTLED
    batch.settlements = [
        *batch.settlements,
        {
            "billed_kg": settlement.billed_kg,
            "actual_cost_krw": settlement.actual_cost_krw,
            "expected_cost_krw": settlement.expected_cost_krw,
            "reason": reason,
            "by": actor.id,
            "at": now.isoformat(),
        },
    ]


def settle_batch(
    db: Session,
    actor: Actor,
    batch_id: int,
    *,
    billed_kg: int,
    actual_cost_krw: int,
    accept_difference: bool = False,
    reason: str = "",
) -> ShippingBatch:
    """結算（POST /api/batches/{id}/settle）。帳單和預期不同時要勾選「以帳單為準」並寫原因。"""
    require(actor, Action.MANAGE_BATCH)
    batch = load_batch(db, batch_id)
    if batch.status != B.SHIPPED:
        raise InvalidTransition(
            "只有已寄出、還沒結算的批次能結算"
            + ("；要改請用「修正結算」" if batch.status == B.SETTLED else ""),
            batch_id=batch_id,
        )
    settlement = _settlement(db, batch, billed_kg, actual_cost_krw)
    reason = (reason or "").strip()
    if settlement.difference_krw != 0 or settlement.billed_kg != settlement.chargeable_kg:
        if not accept_difference:
            raise ValidationFailed(
                f"帳單和程式算的不同（預期 ₩{settlement.expected_cost_krw:,}、"
                f"{settlement.chargeable_kg} kg），請勾選「以帳單為準」並寫原因"
            )
        reason = _reason(reason, "帳單和預期不同的原因")
    _write(db, actor, batch, settlement, reason[:REASON_MAX])
    db.commit()
    return load_batch(db, batch_id)


def correct_settlement(
    db: Session,
    actor: Actor,
    batch_id: int,
    *,
    billed_kg: int,
    actual_cost_krw: int,
    reason: str,
) -> ShippingBatch:
    """修正結算（POST /api/batches/{id}/correct）：必填原因，分攤整批重寫，舊的數字留在結算紀錄。"""
    require(actor, Action.MANAGE_BATCH)
    batch = load_batch(db, batch_id)
    if batch.status != B.SETTLED:
        raise InvalidTransition("只有已結算的批次能修正", batch_id=batch_id)
    reason = _reason(reason, "修正原因")
    settlement = _settlement(db, batch, billed_kg, actual_cost_krw)
    _write(db, actor, batch, settlement, reason)
    db.commit()
    return load_batch(db, batch_id)


# ─────────────────────────── 實際成本與毛利 ───────────────────────────


@dataclass(frozen=True)
class ActualCost:
    cost_twd: int
    gross_profit_twd: int
    purchase_diff_twd: int  # 實際採購－報價採購（正數代表買貴了）
    freight_diff_twd: int  # 實際運費－報價運費


def actual_cost(db: Session, order: Order) -> ActualCost | None:
    """已結算批次裡的訂單才有實際成本；其他回傳 None（總覽照舊顯示預估）。

    實際成本＝報價成本－報價時的採購與國際運費＋實際採購價＋分攤的實際運費；
    國內運費、包裝、平台費等其他成本照報價。實際毛利＝成交價＋已確認的補款－實際成本。
    """
    batch = order.batch
    if batch is None or batch.status != B.SETTLED:
        return None
    allocated = {a.order_item_id: Decimal(a.cost_twd) for a in batch.allocations}
    quoted_purchase = quoted_freight = actual_purchase = actual_freight = Decimal(0)
    for item in order.items:
        terms = line_terms(db, order, item)
        quoted_purchase += terms.quoted_purchase_twd
        quoted_freight += terms.quoted_freight_twd
        unit_krw = item.actual_unit_price_krw
        if unit_krw is None:
            actual_purchase += terms.quoted_purchase_twd
        else:
            actual_purchase += Decimal(unit_krw) * item.qty / terms.divisor
        actual_freight += allocated.get(item.id, Decimal(0))
    cost = (
        Decimal(order.quote.cost_twd)
        - quoted_purchase
        - quoted_freight
        + actual_purchase
        + actual_freight
    )
    cost_twd = int(cost.to_integral_value(rounding=ROUND_HALF_UP))
    revenue = order.price_twd + order_service.confirmed_surcharge(order)
    return ActualCost(
        cost_twd=cost_twd,
        gross_profit_twd=revenue - cost_twd,
        purchase_diff_twd=int(
            (actual_purchase - quoted_purchase).to_integral_value(rounding=ROUND_HALF_UP)
        ),
        freight_diff_twd=int(
            (actual_freight - quoted_freight).to_integral_value(rounding=ROUND_HALF_UP)
        ),
    )


# ─────────────────────────── 實際採購價 ───────────────────────────


def set_purchase_prices(order: Order, prices: dict[int, int]) -> None:
    """改成「已採購」時填的實際韓幣單價（order_item_id → 單價）。不 commit。"""
    if not prices:
        return
    items = {i.id: i for i in order.items}
    for item_id, price in prices.items():
        item = items.get(item_id)
        if item is None:
            raise ValidationFailed("實際採購價的品項不在這筆訂單裡")
        if price <= 0 or price > 10_000_000:
            raise ValidationFailed("實際採購價要是合理的韓幣金額")
        item.actual_unit_price_krw = int(price)
