"""管理者報價（docs/07-admin-quotation-plan.md）：公式、未確認費用、自訂售價、確認條件、快照。

手算基準（同 test_pricing.py）：MUCENT 背心 Black ₩29,900、估算重量 220g、
服飾運費 ₩6,880/kg、除數 38.7
  採購成本 = 29,900 ÷ 38.7 = 772.61
  國際運費 = 0.22 × 6,880 ÷ 38.7 = 39.11
  成本     = 811.72；估算重量用 18%：811.72 ÷ 0.82 = 989.9 → NT$990
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.models.system2 import ProductVariant
from app.schemas.system2.enums import AdminQuoteStatus, FreightCurrency, ShippingClass, WeightType
from app.services.system2 import admin_quote_service as aq
from app.services.system2 import fx_service, pricing_service, product_service
from app.services.system2.admin_quote_service import ItemInput, WeightInput
from app.services.system2.errors import (
    BelowCost,
    CannotQuote,
    InvalidTransition,
    PermissionDenied,
    ValidationFailed,
)


def _vest(world, qty: int = 1) -> ItemInput:
    return ItemInput(variant_id=world.v[0][0], qty=qty)


def _adhoc(**kwargs) -> ItemInput:
    data = dict(
        product_name="愛心 Logo 背心",
        brand="MUCENT",
        platform="MUCENT 官網",
        category="服飾",
        shipping_class=ShippingClass.APPAREL,
        source_url="https://example.com/mucent/vest",
    )
    data.update(kwargs)
    return ItemInput(**data)


def _ready(world, quote):
    """把三項額外成本確認為 0，讓報價可以確認。"""
    return aq.update_quote(
        world.db,
        world.seller,
        quote.id,
        domestic_shipping_krw=0,
        packaging_twd=0,
        other_cost_twd=0,
    )


# ─────────────────────────── 公式 ───────────────────────────


def test_same_result_as_customer_pricing_for_single_item(world):
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    item = quote.items[0]
    assert quote.status == AdminQuoteStatus.ESTIMATED
    assert item.purchase_cost_twd == Decimal("772.61")
    assert item.intl_freight_twd == Decimal("39.11")
    assert item.total_cost_twd == Decimal("811.72")
    assert item.target_margin == Decimal("0.18")
    assert item.suggested_unit_price_twd == 990
    assert quote.price_twd == 990
    assert (quote.deposit_twd, quote.balance_twd, quote.cod_twd) == (495, 495, 533)


def test_margin_is_not_markup(world):
    # C1：15% 毛利率是 成本 ÷ 0.85 = 954.97 → 960，不是 成本 × 1.15 → 940
    quote = aq.create_quote(world.db, world.seller, [_vest(world)], margin="0.15")
    assert quote.price_twd == 960
    assert quote.actual_margin >= Decimal("0.15")


def test_twd_freight(world):
    # 國際運費 0.22 × 230 = 50.60；成本 772.61 + 50.60 = 823.21 ÷ 0.82 = 1003.9 → 1010
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    quote = aq.update_quote(
        world.db, world.seller, quote.id, freight_currency=FreightCurrency.TWD, freight_rate=230
    )
    assert quote.items[0].freight_currency == FreightCurrency.TWD
    assert quote.items[0].intl_freight_twd == Decimal("50.60")
    assert quote.price_twd == 1010

    # 清空就回到分類的韓幣費率
    quote = aq.update_quote(
        world.db, world.seller, quote.id, freight_currency=None, freight_rate=None
    )
    assert quote.items[0].freight_currency == FreightCurrency.KRW
    assert quote.price_twd == 990


def test_settings_default_twd_freight(world):
    settings = pricing_service.get_pricing_settings(world.db)
    settings.admin_freight_twd_per_kg = Decimal(230)
    world.db.commit()
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    assert quote.items[0].freight_currency == FreightCurrency.TWD
    assert quote.price_twd == 1010


def test_freight_currency_and_rate_must_come_together(world):
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    with pytest.raises(ValidationFailed):
        aq.update_quote(world.db, world.seller, quote.id, freight_rate=230)


def test_weight_is_not_rounded_up_per_item(world):
    # 220g 不能被當成 1kg：0.22 × 6,880 ÷ 38.7 = 39.11，而不是 6,880 ÷ 38.7 = 177.78
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    assert quote.items[0].intl_freight_twd == Decimal("39.11")


def test_quantity_uses_unit_price(world):
    quote = aq.create_quote(world.db, world.seller, [_vest(world, qty=2)])
    item = quote.items[0]
    assert item.total_cost_twd == Decimal("1623.44")
    assert item.suggested_unit_price_twd == 990
    assert item.line_price_twd == 1980
    assert quote.price_twd == 1980


def test_multi_item_total_is_sum_of_lines(world):
    lines = [_vest(world), ItemInput(variant_id=world.v[2][0], qty=1)]
    quote = aq.create_quote(world.db, world.seller, lines)
    assert len(quote.items) == 2
    assert quote.price_twd == sum(i.line_price_twd for i in quote.items)
    assert all(i.line_price_twd % 10 == 0 for i in quote.items)
    assert quote.deposit_twd + quote.balance_twd == quote.price_twd


def test_allocate_sums_exactly():
    shares = aq.allocate(Decimal("10.00"), [Decimal(1), Decimal(1), Decimal(1)])
    assert shares == [Decimal("3.34"), Decimal("3.33"), Decimal("3.33")]
    assert aq.allocate(Decimal("5.00"), [Decimal(0), Decimal(0)]) == [
        Decimal("2.50"),
        Decimal("2.50"),
    ]


def test_domestic_shipping_allocated_by_krw_subtotal(world):
    lines = [_vest(world), ItemInput(variant_id=world.v[2][0], qty=1)]
    quote = aq.create_quote(world.db, world.seller, lines)
    quote = aq.update_quote(world.db, world.seller, quote.id, domestic_shipping_krw=3000)
    shares = [i.domestic_share_twd for i in quote.items]
    # 3,000 ÷ 38.7 = 77.52，分攤合計要剛好等於總額
    assert sum(shares) == Decimal("77.52")
    subtotals = [i.unit_price_krw * i.qty for i in quote.items]
    bigger = subtotals.index(max(subtotals))
    assert shares[bigger] == max(shares)


def test_packaging_and_other_allocated_by_qty(world):
    lines = [_vest(world, qty=1), ItemInput(variant_id=world.v[2][0], qty=2)]
    quote = aq.create_quote(world.db, world.seller, lines)
    quote = aq.update_quote(world.db, world.seller, quote.id, packaging_twd=30, other_cost_twd=60)
    assert [i.packaging_share_twd for i in quote.items] == [Decimal("10.00"), Decimal("20.00")]
    assert [i.other_share_twd for i in quote.items] == [Decimal("20.00"), Decimal("40.00")]
    assert quote.total_cost_twd == sum(i.total_cost_twd for i in quote.items)


# ─────────────────────────── 未確認的費用與資料 ───────────────────────────


def test_unknown_costs_are_not_confirmed_zero(world):
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    assert quote.domestic_shipping_krw is None
    assert quote.other_cost_twd is None
    blockers = aq.confirm_blockers(quote)
    assert any("境內運費" in b for b in blockers)
    assert any("其他成本" in b for b in blockers)
    with pytest.raises(CannotQuote):
        aq.confirm_quote(world.db, world.seller, quote.id)

    quote = _ready(world, quote)
    assert aq.confirm_blockers(quote) == []


def test_adhoc_item_without_price_stays_draft(world):
    quote = aq.create_quote(world.db, world.seller, [_adhoc()])
    assert quote.status == AdminQuoteStatus.DRAFT
    assert quote.price_twd == 0
    assert quote.items[0].variant_id is None

    item_id = quote.items[0].id
    quote = aq.update_item(
        world.db,
        world.seller,
        quote.id,
        item_id,
        price_krw=29900,
        weight=WeightInput(weight_g=220, weight_type=WeightType.OFFICIAL, weight_source="官網"),
    )
    assert quote.status == AdminQuoteStatus.ESTIMATED
    assert quote.items[0].price_confirmed
    assert quote.items[0].price_source == "管理者輸入"
    # 官網重量用 15%：811.72 ÷ 0.85 → 960
    assert quote.price_twd == 960


def test_adhoc_item_needs_source_url(world):
    with pytest.raises(ValidationFailed):
        aq.create_quote(world.db, world.seller, [_adhoc(source_url="")])
    with pytest.raises(ValidationFailed):
        aq.create_quote(world.db, world.seller, [_adhoc(shipping_class=None)])


def test_estimated_weight_needs_source(world):
    weight = WeightInput(weight_g=500, weight_type=WeightType.ESTIMATED)
    with pytest.raises(ValidationFailed):
        aq.create_quote(world.db, world.seller, [_adhoc(price_krw=50000, weight=weight)])


def test_weight_from_estimate_table(world):
    estimate = product_service.list_weight_estimates(world.db)[0]
    weight = WeightInput(weight_estimate_id=estimate.id)
    quote = aq.create_quote(world.db, world.seller, [_adhoc(price_krw=50000, weight=weight)])
    item = quote.items[0]
    assert item.unit_weight_g == estimate.weight_g
    assert item.weight_type == WeightType.ESTIMATED
    assert item.weight_source.startswith("備用重量表")
    assert item.target_margin == Decimal("0.18")


def test_unverified_catalog_price_blocks_confirm(world):
    variant = world.db.get(ProductVariant, world.v[0][0])
    variant.price_verified = False
    world.db.commit()
    quote = _ready(world, aq.create_quote(world.db, world.seller, [_vest(world)]))
    assert any("尚未確認" in b for b in aq.confirm_blockers(quote))

    # 管理者輸入價格就算確認
    quote = aq.update_item(world.db, world.seller, quote.id, quote.items[0].id, price_krw=29900)
    assert aq.confirm_blockers(quote) == []


def test_out_of_stock_item_blocks_confirm(world):
    """docs/11 第 7 節第 1 項：缺貨的品項要移除或先更新庫存，才能確認報價。"""
    quote = _ready(world, aq.create_quote(world.db, world.seller, [_vest(world)]))
    assert any("庫存未確認" in w for w in aq.warnings(quote))
    assert aq.confirm_blockers(quote) == []

    product_service.update_variant(
        world.db, world.seller, world.v[0][0], stock_status="out_of_stock"
    )
    world.db.refresh(quote)
    assert any("缺貨" in b for b in aq.confirm_blockers(quote))
    card = aq.build_card(quote)
    assert card.items[0].stock_status == "out_of_stock"

    product_service.update_variant(world.db, world.seller, world.v[0][0], stock_status="in_stock")
    world.db.refresh(quote)
    assert aq.confirm_blockers(quote) == []
    assert not any("庫存" in w for w in aq.warnings(quote))


# ─────────────────────────── 自訂售價 ───────────────────────────


def test_final_price_override_recalculates_everything(world):
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    item_id = quote.items[0].id
    quote = aq.set_final_price(
        world.db, world.seller, quote.id, item_id, unit_price_twd=1200, reason="熱門款"
    )
    item = quote.items[0]
    assert item.suggested_unit_price_twd == 990
    assert item.final_unit_price_twd == 1200
    assert item.gross_profit_twd == Decimal("388.28")
    assert item.actual_margin == Decimal("0.3236")
    assert (quote.price_twd, quote.deposit_twd, quote.balance_twd, quote.cod_twd) == (
        1200,
        600,
        600,
        638,
    )
    change = item.price_changes[0]
    assert (change.old_price_twd, change.new_price_twd, change.reason) == (990, 1200, "熱門款")
    assert change.changed_by == world.seller.id

    # 改回建議售價也留紀錄
    quote = aq.set_final_price(
        world.db, world.seller, quote.id, item_id, unit_price_twd=None, reason="恢復建議價"
    )
    assert quote.price_twd == 990
    assert len(quote.items[0].price_changes) == 2


def test_final_price_needs_reason(world):
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    with pytest.raises(ValidationFailed):
        aq.set_final_price(
            world.db, world.seller, quote.id, quote.items[0].id, unit_price_twd=1200, reason=" "
        )


def test_low_margin_warning(world):
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    quote = aq.set_final_price(
        world.db, world.seller, quote.id, quote.items[0].id, unit_price_twd=900, reason="促銷"
    )
    assert any("低於目標" in w for w in aq.warnings(quote))


def test_below_cost_needs_second_confirmation(world):
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    item_id = quote.items[0].id
    with pytest.raises(BelowCost):
        aq.set_final_price(
            world.db, world.seller, quote.id, item_id, unit_price_twd=500, reason="清庫存"
        )
    quote = aq.get_quote(world.db, world.seller, quote.id)
    assert quote.price_twd == 990
    assert quote.items[0].price_changes == []

    quote = aq.set_final_price(
        world.db,
        world.seller,
        quote.id,
        item_id,
        unit_price_twd=500,
        reason="清庫存",
        allow_below_cost=True,
    )
    assert quote.price_twd == 500
    assert any("低於成本" in w for w in aq.warnings(quote))


# ─────────────────────────── 除數與確認 ───────────────────────────


def test_trial_divisor_cannot_be_confirmed(world):
    quote = _ready(world, aq.create_quote(world.db, world.seller, [_vest(world)]))
    quote = aq.update_quote(world.db, world.seller, quote.id, divisor_value="40")
    assert quote.divisor_id is None
    assert quote.price_twd != 990
    assert any("試算除數" in b for b in aq.confirm_blockers(quote))

    quote = aq.update_quote(world.db, world.seller, quote.id, use_latest_divisor=True)
    assert quote.divisor_id is not None
    assert quote.price_twd == 990
    assert aq.confirm_blockers(quote) == []


def test_stale_divisor_cannot_be_confirmed(world):
    world.make_divisor_stale()
    quote = _ready(world, aq.create_quote(world.db, world.seller, [_vest(world)]))
    assert any("今天確認" in b for b in aq.confirm_blockers(quote))
    with pytest.raises(CannotQuote):
        aq.confirm_quote(world.db, world.seller, quote.id)


def test_confirmed_quote_is_a_snapshot(world):
    quote = _ready(world, aq.create_quote(world.db, world.seller, [_vest(world)]))
    quote = aq.confirm_quote(world.db, world.seller, quote.id)
    assert quote.status == AdminQuoteStatus.CONFIRMED
    assert quote.valid_until == quote.confirmed_at + timedelta(days=3)

    # 之後改設定、運費、除數都不影響
    pricing_service.update_pricing_settings(world.db, world.seller, target_margin="0.25")
    pricing_service.update_shipping_rate(world.db, world.seller, ShippingClass.APPAREL, 9000)
    fx_service.confirm_divisor(world.db, world.seller, value=Decimal("42.0"), source="測試")
    quote = aq.get_quote(world.db, world.seller, quote.id)
    assert quote.price_twd == 990
    assert quote.divisor_value == Decimal("38.7")
    with pytest.raises(InvalidTransition):
        aq.update_quote(world.db, world.seller, quote.id, margin="0.2")
    with pytest.raises(InvalidTransition):
        aq.set_final_price(
            world.db, world.seller, quote.id, quote.items[0].id, unit_price_twd=1000, reason="x"
        )


def test_confirmed_quote_expires(world):
    quote = _ready(world, aq.create_quote(world.db, world.seller, [_vest(world)]))
    now = datetime.now(UTC)
    aq.confirm_quote(world.db, world.seller, quote.id, now=now)
    later = aq.get_quote(world.db, world.seller, quote.id, now=now + timedelta(days=4))
    assert later.status == AdminQuoteStatus.EXPIRED


def test_cancel(world):
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    quote = aq.cancel_quote(world.db, world.seller, quote.id)
    assert quote.status == AdminQuoteStatus.CANCELLED
    with pytest.raises(InvalidTransition):
        aq.cancel_quote(world.db, world.seller, quote.id)


# ─────────────────────────── 權限與商品資料庫 ───────────────────────────


def test_customer_cannot_use_admin_quotes(world):
    with pytest.raises(PermissionDenied):
        aq.create_quote(world.db, world.an, [_vest(world)])
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    with pytest.raises(PermissionDenied):
        aq.get_quote(world.db, world.an, quote.id)
    with pytest.raises(PermissionDenied):
        aq.list_quotes(world.db, world.an)


def test_save_adhoc_item_as_product(world):
    weight = WeightInput(weight_g=220, weight_type=WeightType.OFFICIAL, weight_source="官網")
    quote = aq.create_quote(world.db, world.seller, [_adhoc(price_krw=29900, weight=weight)])
    item_id = quote.items[0].id
    quote = aq.save_item_as_product(world.db, world.seller, quote.id, item_id)
    variant = world.db.get(ProductVariant, quote.items[0].variant_id)
    assert variant.price_verified
    assert variant.price_krw == 29900
    assert variant.weight_g == 220
    assert variant.product.listed is False
    assert variant.product.source_url == "https://example.com/mucent/vest"
    assert quote.price_twd == 960  # 金額不變
    with pytest.raises(ValidationFailed):
        aq.save_item_as_product(world.db, world.seller, quote.id, item_id)


def test_limits(world):
    with pytest.raises(ValidationFailed):
        aq.create_quote(world.db, world.seller, [])
    with pytest.raises(ValidationFailed):
        aq.create_quote(world.db, world.seller, [_vest(world, qty=100)])
    with pytest.raises(ValidationFailed):
        aq.create_quote(world.db, world.seller, [_vest(world)], margin="0.5")
    quote = aq.create_quote(world.db, world.seller, [_vest(world)])
    with pytest.raises(ValidationFailed):
        aq.remove_item(world.db, world.seller, quote.id, quote.items[0].id)
    with pytest.raises(ValidationFailed):
        aq.update_quote(world.db, world.seller, quote.id, domestic_shipping_krw=-1)


def test_adhoc_platform_and_category_default_from_facts(world):
    item = _adhoc(platform="", category="", source_url="https://www.mucent.co.kr/goods/1")
    quote = aq.create_quote(world.db, world.seller, [item])
    assert quote.items[0].platform == "mucent.co.kr"
    assert quote.items[0].category == "服飾鞋包"


def test_create_with_freight_and_costs(world):
    quote = aq.create_quote(
        world.db,
        world.seller,
        [_vest(world)],
        freight_currency=FreightCurrency.TWD,
        freight_rate=230,
        domestic_shipping_krw=0,
        packaging_twd=0,
        other_cost_twd=0,
    )
    assert quote.items[0].freight_currency == FreightCurrency.TWD
    assert quote.price_twd == 1010
    assert aq.confirm_blockers(quote) == []
    with pytest.raises(ValidationFailed):
        aq.create_quote(world.db, world.seller, [_vest(world)], freight_rate=230)
