"""報價計算（憲法第六條第 1 款：計價公式必須有單元測試）。

手算基準：MUCENT 背心 Black ₩29,900、估算重量 220g、服飾運費 ₩6,880/kg、除數 38.7
  成本 = (29,900 + 0.22 × 6,880) ÷ 38.7 = 811.72
  估算重量用 18%：811.72 ÷ 0.82 = 989.9 → NT$990
  官網重量用 15%：811.72 ÷ 0.85 = 954.97 → NT$960
"""

from decimal import Decimal

import pytest

from app.schemas.system2.enums import ShippingClass, WeightType
from app.services.system2 import fx_service, pricing_service, product_service
from app.services.system2.errors import CannotQuote, NotFound, PermissionDenied, ValidationFailed
from app.services.system2.pricing_service import LineInput, calculate_payment


def _calc(world, lines, **kwargs):
    divisor = fx_service.require_latest_divisor(world.db)
    return pricing_service.calculate_quote(world.db, lines, divisor=divisor, **kwargs)


def test_estimated_weight_uses_high_risk_margin(world):
    calc = _calc(world, world.vest())
    assert calc.price_twd == 990
    assert calc.lines[0].target_margin == Decimal("0.18")
    assert calc.cost_twd == 812
    assert calc.weight_is_estimated
    assert (calc.payment.deposit_twd, calc.payment.balance_twd, calc.payment.cod_twd) == (
        495,
        495,
        533,
    )


def test_official_weight_uses_default_margin(world):
    product_service.update_variant(
        world.db, world.seller, world.v[0][0], weight_g=220, weight_type=WeightType.OFFICIAL
    )
    calc = _calc(world, world.vest())
    assert calc.lines[0].target_margin == Decimal("0.15")
    assert calc.price_twd == 960


def test_margin_formula_is_not_cost_times_markup(world):
    # C1：15% 毛利率是 成本 ÷ 0.85，不是 成本 × 1.15（後者會得到 NT$940）
    calc = _calc(world, world.vest(), margin_override="0.15")
    assert calc.price_twd == 960
    assert calc.actual_margin >= Decimal("0.15")


def test_high_risk_product_uses_high_risk_margin(world):
    product_service.update_variant(
        world.db, world.seller, world.v[0][0], weight_g=220, weight_type=WeightType.OFFICIAL
    )
    product = product_service.get_product(world.db, 1)
    product_service.update_product(world.db, world.seller, product.id, high_risk=True)
    assert _calc(world, world.vest()).price_twd == 990


def test_shipping_rate_depends_on_category(world):
    lip = _calc(world, [LineInput(world.v[2][4], 1)])  # rom&nd 唇釉：美妝
    vest = _calc(world, world.vest())  # MUCENT 背心：服飾
    assert lip.lines[0].shipping_krw_per_kg == 7180
    assert vest.lines[0].shipping_krw_per_kg == 6880


def test_price_rounded_up_to_ten_and_margin_not_below_target(world):
    for qty in range(1, 8):
        calc = _calc(world, [LineInput(world.v[2][4], qty)])
        assert calc.price_twd % 10 == 0
        assert calc.actual_margin >= calc.target_margin


def test_mixed_margins_are_weighted(world):
    product_service.update_variant(
        world.db, world.seller, world.v[0][0], weight_g=220, weight_type=WeightType.OFFICIAL
    )
    calc = _calc(world, [LineInput(world.v[0][0], 1), LineInput(world.v[2][4], 1)])
    margins = {line.target_margin for line in calc.lines}
    assert margins == {Decimal("0.15"), Decimal("0.18")}
    assert Decimal("0.15") < calc.target_margin < Decimal("0.18")


def test_same_variant_twice_is_merged(world):
    calc = _calc(world, [LineInput(world.v[0][0], 1), LineInput(world.v[0][0], 2)])
    assert len(calc.lines) == 1 and calc.lines[0].qty == 3


@pytest.mark.parametrize("qty", [0, 100])
def test_qty_out_of_range_rejected(world, qty):
    with pytest.raises(ValidationFailed):
        _calc(world, [LineInput(world.v[0][0], qty)])


@pytest.mark.parametrize("margin", ["0.10", "0.3", "0.18"])
def test_margin_override_within_range(world, margin):
    assert _calc(world, world.vest(), margin_override=margin).margin_override == Decimal(margin)


@pytest.mark.parametrize("margin", ["0.09", "0.31", "0", "-0.1"])
def test_margin_override_out_of_range_rejected(world, margin):
    with pytest.raises(ValidationFailed, match="10%～30%"):
        _calc(world, world.vest(), margin_override=margin)


def test_unverified_price_cannot_be_quoted(world):
    # 憲法第三條第 6 款：未經人工確認的價格不能當正式報價
    with pytest.raises(CannotQuote, match="尚待管理者確認"):
        _calc(world, [LineInput(world.v[3][3], 1)])  # Kérastase Ciment：價格未確認


def test_variant_without_weight_cannot_be_quoted(world):
    product_service.update_variant(world.db, world.seller, world.v[3][4], price_verified=True)
    with pytest.raises(CannotQuote, match="重量"):
        _calc(world, [LineInput(world.v[3][4], 1)])  # 組合包重量不明


def test_unknown_variant(world):
    with pytest.raises(NotFound):
        _calc(world, [LineInput(9999, 1)])


def test_no_divisor_at_all_cannot_quote(world):
    from app.models.system2 import FxDivisor

    world.db.query(FxDivisor).delete()
    world.db.commit()
    with pytest.raises(CannotQuote, match="除數"):
        pricing_service.create_quote(world.db, world.an, world.vest())


# ─────────────────────────── 付款明細 ───────────────────────────


def test_deposit_rounds_up_on_odd_price():
    pay = calculate_payment(1285, deposit_rate=Decimal("0.5"), tw_shipping_twd=38)
    assert (pay.deposit_twd, pay.balance_twd, pay.cod_twd) == (643, 642, 680)


def test_business_rule_document_example():
    # 商業規則文件：成交價 NT$1,280 → 訂金 640、尾款 640、貨到付款 678
    pay = calculate_payment(1280, deposit_rate=Decimal("0.5"), tw_shipping_twd=38)
    assert (pay.deposit_twd, pay.balance_twd, pay.cod_twd) == (640, 640, 678)
    pay.to_card()  # 卡片會再檢查一次「訂金＋尾款＝售價」


def test_overpaid_deposit_reduces_balance():
    pay = calculate_payment(
        1280, deposit_rate=Decimal("0.5"), tw_shipping_twd=38, deposit_received=700
    )
    assert (pay.deposit_twd, pay.balance_twd, pay.cod_twd) == (700, 580, 618)


# ─────────────────────────── 設定與卡片 ───────────────────────────


def test_seller_moves_default_margin_slider(world):
    pricing_service.update_pricing_settings(
        world.db, world.seller, high_risk_margin=Decimal("0.20")
    )
    assert _calc(world, world.vest()).lines[0].target_margin == Decimal("0.20")


def test_settings_slider_range_and_permission(world):
    with pytest.raises(ValidationFailed):
        pricing_service.update_pricing_settings(world.db, world.seller, target_margin="0.5")
    with pytest.raises(PermissionDenied):
        pricing_service.update_pricing_settings(world.db, world.an, target_margin="0.2")
    with pytest.raises(PermissionDenied):
        pricing_service.update_shipping_rate(world.db, world.an, ShippingClass.APPAREL, 1)


def test_customer_card_hides_internal_numbers(world):
    quote, _ = pricing_service.create_quote(world.db, world.an, world.vest())
    card = pricing_service.build_quote_card(world.db, quote).model_dump()
    assert not {"divisor", "cost_twd", "target_margin", "actual_margin"} & card.keys()
    assert card["status"] == "estimate"
    assert card["weight_is_estimated"] is True


def test_seller_card_only_for_seller(world):
    quote, _ = pricing_service.create_quote(world.db, world.an, world.vest())
    assert pricing_service.build_seller_quote_card(world.db, world.seller, quote).cost_twd == 812
    with pytest.raises(PermissionDenied):
        pricing_service.build_seller_quote_card(world.db, world.an, quote)
