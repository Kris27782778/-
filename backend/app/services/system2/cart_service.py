"""購物車與商品牆（2026-12-06）。

購物車和 AI 對話共用同一份：存在 session_state.cart，下單 Agent 的 set_cart 也寫這裡（C14）。
顧客在商品牆按「加入購物車」、或跟 AI 說要買什麼，改的都是同一台購物車。

規則：
- 顧客的購物車是他「最近更新的那段對話」的 session_state；開新對話時把購物車帶過去。
- 加入購物車前檢查：規格存在、商品沒有下架、可以報價（價格已確認、有重量）。
- 結帳只建立草稿與確認卡，和 AI 下單用同一個 order_service.create_draft_order；
  顧客按「確認下單」後才送出，之後一樣要管理者接單鎖價才成立（憲法第一條第 2 款）。
- 商品牆與購物車上的金額都是預估價（用最近確認的除數），以管理者接單鎖價為準（C9）。
  只回傳售價，不回傳除數、成本、毛利（C5）。
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.system2 import FxDivisor, Order, Product, ProductVariant, SessionState
from app.schemas.system2.enums import Role, StockStatus, WeightType
from app.services.system2 import fx_service, order_service, pricing_service, product_service
from app.services.system2.errors import BusinessError, CannotQuote, ValidationFailed
from app.services.system2.permission_service import Action, Actor, require
from app.services.system2.pricing_service import MAX_QTY, LineInput

MAX_CART_ITEMS = 20  # 和下單 Agent 的 set_cart 一致
ESTIMATE_NOTE = "預估價：依最近一次確認的匯率估算，實際金額以管理者接單鎖價為準"


# ─────────────────────────── 對話（購物車所在） ───────────────────────────


def _latest_session(db: Session, user_id: int) -> SessionState | None:
    return db.scalar(
        select(SessionState)
        .where(SessionState.user_id == user_id)
        .order_by(SessionState.updated_at.desc(), SessionState.session_id)
        .limit(1)
    )


def new_session(db: Session, user_id: int) -> SessionState:
    """開新對話（聊天 API 也用）：把顧客目前的購物車帶過去，商品牆與 AI 看到的還是同一台。

    只加進 db，不 commit，由呼叫的人一起寫入。
    """
    previous = _latest_session(db, user_id)
    state = SessionState(
        session_id=str(uuid.uuid4()),
        user_id=user_id,
        cart=list(previous.cart) if previous and previous.cart else [],
    )
    db.add(state)
    return state


def current_session(db: Session, actor: Actor) -> SessionState:
    """顧客目前的購物車所在的對話；還沒有任何對話就建一個。"""
    require(actor, Action.CREATE_DRAFT_ORDER, owner_id=actor.id)
    state = _latest_session(db, actor.id)
    if state is None:
        state = new_session(db, actor.id)
        db.commit()
    return state


# ─────────────────────────── 檢查與合併 ───────────────────────────


def _merge(lines: list[LineInput]) -> list[LineInput]:
    merged: dict[int, int] = {}
    for line in lines:
        merged[line.variant_id] = merged.get(line.variant_id, 0) + line.qty
    out = [LineInput(v, q) for v, q in merged.items()]
    for line in out:
        if not 1 <= line.qty <= MAX_QTY:
            raise ValidationFailed(f"數量必須在 1～{MAX_QTY} 之間", variant_id=line.variant_id)
    if len(out) > MAX_CART_ITEMS:
        raise ValidationFailed(f"購物車最多 {MAX_CART_ITEMS} 個品項")
    return out


def _check_orderable(db: Session, variant_ids: list[int]) -> None:
    product_service.require_listed(db, variant_ids)
    pricing_service.load_quotable_variants(db, variant_ids)


def _save(db: Session, state: SessionState, lines: list[LineInput]) -> None:
    state.cart = [{"variant_id": line.variant_id, "qty": line.qty} for line in lines]
    db.commit()


def _cart_lines(state: SessionState) -> list[LineInput]:
    return [LineInput(int(i["variant_id"]), int(i["qty"])) for i in state.cart or []]


# ─────────────────────────── 購物車 ───────────────────────────


@dataclass
class CartLineView:
    variant: ProductVariant
    qty: int
    orderable: bool
    reason: str = ""


@dataclass
class CartView:
    session_id: str
    lines: list[CartLineView] = field(default_factory=list)
    estimate_twd: int | None = None  # 整台購物車的預估售價；有不能下單的品項時為 None
    weight_is_estimated: bool = False
    message: str = ""


def _orderable_reason(db: Session, variant: ProductVariant) -> str:
    try:
        _check_orderable(db, [variant.id])
    except BusinessError as exc:
        return exc.message
    return ""


def view_cart(db: Session, actor: Actor) -> CartView:
    state = current_session(db, actor)
    lines = _cart_lines(state)
    variants = {
        v.id: v
        for v in db.scalars(
            select(ProductVariant)
            .options(selectinload(ProductVariant.product))
            .where(ProductVariant.id.in_([line.variant_id for line in lines]))
        )
    }
    view = CartView(session_id=state.session_id)
    for line in lines:
        variant = variants.get(line.variant_id)
        if variant is None:  # 規格被刪掉：不顯示
            continue
        reason = _orderable_reason(db, variant)
        view.lines.append(CartLineView(variant, line.qty, orderable=not reason, reason=reason))
    if not view.lines:
        return view
    if not all(line.orderable for line in view.lines):
        view.message = "購物車裡有暫時無法下單的品項，請先移除"
        return view
    try:
        calc = pricing_service.calculate_quote(
            db,
            [LineInput(line.variant.id, line.qty) for line in view.lines],
            divisor=fx_service.require_latest_divisor(db),
        )
    except CannotQuote as exc:
        view.message = exc.message
        return view
    view.estimate_twd = calc.price_twd
    view.weight_is_estimated = calc.weight_is_estimated
    view.message = ESTIMATE_NOTE
    return view


def add_item(db: Session, actor: Actor, variant_id: int, qty: int) -> CartView:
    """商品牆的「加入購物車」：同一個規格會合併數量。"""
    state = current_session(db, actor)
    _check_orderable(db, [variant_id])
    _save(db, state, _merge([*_cart_lines(state), LineInput(variant_id, qty)]))
    return view_cart(db, actor)


def replace_items(db: Session, actor: Actor, items: list[LineInput]) -> CartView:
    """改數量或移除：送出完整的購物車。已經在購物車裡、後來被下架的品項可以留著或移除，不能加數量。"""
    state = current_session(db, actor)
    merged = _merge(items)
    existing = {line.variant_id: line.qty for line in _cart_lines(state)}
    changed = [line.variant_id for line in merged if line.qty > existing.get(line.variant_id, 0)]
    if changed:
        _check_orderable(db, changed)
    _save(db, state, merged)
    return view_cart(db, actor)


def checkout(db: Session, actor: Actor) -> Order:
    """結帳：用購物車建立草稿（和 AI 下單同一個 create_draft_order），回傳草稿給前端顯示確認卡。"""
    state = current_session(db, actor)
    lines = _cart_lines(state)
    if not lines:
        raise ValidationFailed("購物車是空的")
    order = order_service.create_draft_order(db, actor, lines)
    state.draft_order_id = order.id
    db.commit()
    return order


def clear_after_confirm(db: Session, actor: Actor, order_id: int) -> None:
    """顧客按「確認下單」後，清空產生這張草稿的購物車。"""
    states = db.scalars(
        select(SessionState).where(
            SessionState.user_id == actor.id, SessionState.draft_order_id == order_id
        )
    ).all()
    for state in states:
        state.cart = []
        state.draft_order_id = None
    db.commit()


# ─────────────────────────── 商品牆 ───────────────────────────


@dataclass
class VariantOffer:
    variant: ProductVariant
    orderable: bool
    reason: str
    estimate_twd: int | None
    weight_is_estimated: bool


@dataclass
class ProductOffer:
    product: Product
    variants: list[VariantOffer]


def _offer(db: Session, variant: ProductVariant, divisor: FxDivisor | None) -> VariantOffer:
    estimated_weight = variant.weight_type == WeightType.ESTIMATED
    try:
        pricing_service.load_quotable_variants(db, [variant.id])
        if divisor is None:
            raise CannotQuote("管理者尚未設定採購除數，暫時無法報價")
        calc = pricing_service.calculate_quote(db, [LineInput(variant.id, 1)], divisor=divisor)
    except CannotQuote as exc:
        return VariantOffer(variant, False, exc.message, None, estimated_weight)
    if variant.stock_status == StockStatus.OUT_OF_STOCK:
        # 缺貨照樣顯示預估價（顧客可以參考），但不能加入購物車（docs/11 第 2.3 節）
        reason = "目前缺貨，暫時不能下單"
        return VariantOffer(variant, False, reason, calc.price_twd, calc.weight_is_estimated)
    return VariantOffer(variant, True, "", calc.price_twd, calc.weight_is_estimated)


def storefront(db: Session, actor: Actor) -> list[ProductOffer]:
    """顧客商品牆：只列已上架的商品，每個規格附單件預估價與能不能下單。"""
    if actor.role != Role.CUSTOMER:
        require(actor, Action.MANAGE_PRODUCTS)  # 管理者可以預覽
    divisor = fx_service.get_latest_divisor(db)
    return [
        ProductOffer(
            product,
            [_offer(db, v, divisor) for v in sorted(product.variants, key=lambda v: v.id)],
        )
        for product in product_service.list_products(db, listed_only=True)
    ]
