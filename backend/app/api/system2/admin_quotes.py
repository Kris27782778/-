"""管理者報價（AI 報價助手與後台報價）與計價設定。全部只有管理者能用。

商業規則都在 services/system2/admin_quote_service.py；確認報價、存進商品資料庫只走這裡的按鈕，
AI 報價助手只能建立與修改草稿（docs/07-admin-quotation-plan.md）。
"""

from typing import Annotated, Any

from fastapi import APIRouter, Query, status
from sqlalchemy.orm import Session, object_session

from app.api.system2.deps import DbSession, SellerUser
from app.models.system2 import AdminQuote, User
from app.schemas.system2.admin_quotes import (
    AdminQuoteCreate,
    AdminQuoteItemIn,
    AdminQuoteItemUpdate,
    AdminQuoteOut,
    AdminQuoteSummaryOut,
    AdminQuoteUpdate,
    FinalPriceIn,
    PricingSettingsOut,
    PricingSettingsUpdate,
    QuoteLinkCreate,
    QuoteLinkCreated,
    QuoteLinkInfo,
    SaveProductIn,
    ShippingRateOut,
    ShippingRateUpdate,
)
from app.schemas.system2.enums import AdminQuoteStatus, ShippingClass
from app.services.system2 import admin_quote_service as aq
from app.services.system2 import pricing_service
from app.services.system2 import quote_link_service as links
from app.services.system2.admin_quote_service import UNSET, ItemInput, WeightInput
from app.services.system2.errors import ValidationFailed
from app.services.system2.permission_service import Action, require

router = APIRouter(tags=["admin-quotes"])


# ─────────────────────────── 轉換 ───────────────────────────


def weight_input(body: Any) -> WeightInput:
    return WeightInput(**body.model_dump()) if body is not None else WeightInput()


def item_input(body: AdminQuoteItemIn) -> ItemInput:
    data = body.model_dump(exclude={"weight", "surcharge"})
    # 沒傳 surcharge 就帶入規格上的條件（UNSET），傳 null 才是不設條件
    surcharge = body.model_dump()["surcharge"] if "surcharge" in body.model_fields_set else UNSET
    return ItemInput(**data, weight=weight_input(body.weight), surcharge=surcharge)


def link_info(db: Session, quote: AdminQuote) -> QuoteLinkInfo:
    order = links.linked_order(db, quote)
    customer = db.get(User, order.user_id) if order is not None else None
    return QuoteLinkInfo(
        active=quote.status == AdminQuoteStatus.PENDING_CONFIRMATION,
        source=quote.link_source,
        note=quote.link_note,
        created_at=quote.link_created_at,
        blockers=links.link_blockers(db, quote),
        order_id=order.id if order is not None else None,
        customer_name=customer.name if customer is not None else None,
        customer_username=customer.username if customer is not None else None,
        customer_confirmed_at=order.customer_confirmed_at if order is not None else None,
    )


def quote_out(quote: AdminQuote) -> AdminQuoteOut:
    db = object_session(quote)
    assert db is not None  # 報價都是從 service 讀出來的，一定掛在 session 上
    fields = {c for c in AdminQuoteOut.model_fields if c != "link"}
    data = AdminQuoteOut.model_validate(
        {
            **{c: getattr(quote, c) for c in fields if hasattr(quote, c)},
            "divisor_is_trial": quote.divisor_id is None,
            "warnings": aq.warnings(quote),
            "confirm_blockers": aq.confirm_blockers(quote),
            "link": link_info(db, quote),
        }
    )
    return data


def summary_out(quote: AdminQuote) -> AdminQuoteSummaryOut:
    return AdminQuoteSummaryOut(
        id=quote.id,
        status=quote.status,
        customer_label=quote.customer_label,
        item_count=len(quote.items),
        first_item_name=quote.items[0].product_name if quote.items else "",
        price_twd=quote.price_twd,
        actual_margin=quote.actual_margin,
        created_at=quote.created_at,
        updated_at=quote.updated_at,
        valid_until=quote.valid_until,
    )


# ─────────────────────────── 管理者報價 ───────────────────────────


@router.get("/api/admin-quotes", response_model=list[AdminQuoteSummaryOut])
def list_admin_quotes(
    user: SellerUser,
    db: DbSession,
    status_filter: Annotated[AdminQuoteStatus | None, Query(alias="status")] = None,
) -> list[AdminQuoteSummaryOut]:
    return [summary_out(q) for q in aq.list_quotes(db, user, status=status_filter)]


@router.post("/api/admin-quotes", response_model=AdminQuoteOut, status_code=status.HTTP_201_CREATED)
def create_admin_quote(body: AdminQuoteCreate, user: SellerUser, db: DbSession) -> AdminQuoteOut:
    quote = aq.create_quote(
        db,
        user,
        [item_input(i) for i in body.items],
        customer_label=body.customer_label,
        divisor_value=body.divisor_value,
        margin=body.margin,
        freight_currency=body.freight_currency,
        freight_rate=body.freight_rate,
        domestic_shipping_krw=body.domestic_shipping_krw,
        packaging_twd=body.packaging_twd,
        other_cost_twd=body.other_cost_twd,
        other_cost_note=body.other_cost_note,
    )
    return quote_out(quote)


@router.get("/api/admin-quotes/{quote_id}", response_model=AdminQuoteOut)
def get_admin_quote(quote_id: int, user: SellerUser, db: DbSession) -> AdminQuoteOut:
    return quote_out(aq.get_quote(db, user, quote_id))


@router.patch("/api/admin-quotes/{quote_id}", response_model=AdminQuoteOut)
def update_admin_quote(
    quote_id: int, body: AdminQuoteUpdate, user: SellerUser, db: DbSession
) -> AdminQuoteOut:
    changes = body.model_dump(exclude_unset=True)
    use_latest = bool(changes.pop("use_latest_divisor", False))
    quote = aq.update_quote(db, user, quote_id, use_latest_divisor=use_latest, **changes)
    return quote_out(quote)


@router.post("/api/admin-quotes/{quote_id}/items", response_model=AdminQuoteOut)
def add_admin_quote_item(
    quote_id: int, body: AdminQuoteItemIn, user: SellerUser, db: DbSession
) -> AdminQuoteOut:
    return quote_out(aq.add_item(db, user, quote_id, item_input(body)))


@router.patch("/api/admin-quotes/{quote_id}/items/{item_id}", response_model=AdminQuoteOut)
def update_admin_quote_item(
    quote_id: int, item_id: int, body: AdminQuoteItemUpdate, user: SellerUser, db: DbSession
) -> AdminQuoteOut:
    quote = aq.update_item(
        db,
        user,
        quote_id,
        item_id,
        qty=body.qty,
        price_krw=body.price_krw,
        weight=weight_input(body.weight) if body.weight is not None else None,
        high_risk=body.high_risk,
        spec=body.spec,
        surcharge=body.model_dump()["surcharge"] if "surcharge" in body.model_fields_set else UNSET,
    )
    return quote_out(quote)


@router.delete("/api/admin-quotes/{quote_id}/items/{item_id}", response_model=AdminQuoteOut)
def remove_admin_quote_item(
    quote_id: int, item_id: int, user: SellerUser, db: DbSession
) -> AdminQuoteOut:
    return quote_out(aq.remove_item(db, user, quote_id, item_id))


@router.put(
    "/api/admin-quotes/{quote_id}/items/{item_id}/final-price", response_model=AdminQuoteOut
)
def set_admin_quote_final_price(
    quote_id: int, item_id: int, body: FinalPriceIn, user: SellerUser, db: DbSession
) -> AdminQuoteOut:
    quote = aq.set_final_price(
        db,
        user,
        quote_id,
        item_id,
        unit_price_twd=body.unit_price_twd,
        reason=body.reason,
        allow_below_cost=body.allow_below_cost,
    )
    return quote_out(quote)


@router.post("/api/admin-quotes/{quote_id}/confirm", response_model=AdminQuoteOut)
def confirm_admin_quote(quote_id: int, user: SellerUser, db: DbSession) -> AdminQuoteOut:
    return quote_out(aq.confirm_quote(db, user, quote_id))


@router.post("/api/admin-quotes/{quote_id}/cancel", response_model=AdminQuoteOut)
def cancel_admin_quote(quote_id: int, user: SellerUser, db: DbSession) -> AdminQuoteOut:
    return quote_out(aq.cancel_quote(db, user, quote_id))


# 代客建單：顧客確認連結（docs/09 第 2 節）。只有這兩個按鈕能產生、撤回，AI 沒有對應工具。


@router.post(
    "/api/admin-quotes/{quote_id}/link",
    response_model=QuoteLinkCreated,
    status_code=status.HTTP_201_CREATED,
)
def create_quote_link(
    quote_id: int, body: QuoteLinkCreate, user: SellerUser, db: DbSession
) -> QuoteLinkCreated:
    quote, token = links.create_link(db, user, quote_id, source=body.source, note=body.note)
    return QuoteLinkCreated(quote=quote_out(quote), link_path=links.link_path(token))


@router.delete("/api/admin-quotes/{quote_id}/link", response_model=AdminQuoteOut)
def revoke_quote_link(quote_id: int, user: SellerUser, db: DbSession) -> AdminQuoteOut:
    return quote_out(links.revoke_link(db, user, quote_id))


@router.post(
    "/api/admin-quotes/{quote_id}/items/{item_id}/save-product", response_model=AdminQuoteOut
)
def save_admin_quote_item_as_product(
    quote_id: int, item_id: int, body: SaveProductIn, user: SellerUser, db: DbSession
) -> AdminQuoteOut:
    return quote_out(aq.save_item_as_product(db, user, quote_id, item_id, listed=body.listed))


# ─────────────────────────── 計價設定 ───────────────────────────


def settings_out(db: DbSession) -> PricingSettingsOut:
    settings = pricing_service.get_pricing_settings(db)
    rates = pricing_service.list_shipping_rates(db)
    return PricingSettingsOut.model_validate(
        {
            **{
                c: getattr(settings, c)
                for c in PricingSettingsOut.model_fields
                if c != "shipping_rates"
            },
            "shipping_rates": [ShippingRateOut.model_validate(r) for r in rates],
        }
    )


@router.get("/api/settings/pricing", response_model=PricingSettingsOut)
def get_pricing_settings(user: SellerUser, db: DbSession) -> PricingSettingsOut:
    require(user, Action.UPDATE_SETTINGS)
    return settings_out(db)


@router.patch("/api/settings/pricing", response_model=PricingSettingsOut)
def update_pricing_settings(
    body: PricingSettingsUpdate, user: SellerUser, db: DbSession
) -> PricingSettingsOut:
    if body.clear_admin_freight and body.admin_freight_twd_per_kg is not None:
        raise ValidationFailed("不能同時設定與清除管理者報價的台幣運費")
    pricing_service.update_pricing_settings(
        db,
        user,
        target_margin=body.target_margin,
        high_risk_margin=body.high_risk_margin,
        packaging_twd=body.packaging_twd,
        admin_quote_valid_days=body.admin_quote_valid_days,
        admin_freight_twd_per_kg=body.admin_freight_twd_per_kg,
        clear_admin_freight=body.clear_admin_freight,
    )
    return settings_out(db)


@router.put("/api/settings/shipping-rates/{shipping_class}", response_model=PricingSettingsOut)
def update_shipping_rate(
    shipping_class: ShippingClass, body: ShippingRateUpdate, user: SellerUser, db: DbSession
) -> PricingSettingsOut:
    pricing_service.update_shipping_rate(db, user, shipping_class, body.krw_per_kg)
    return settings_out(db)
