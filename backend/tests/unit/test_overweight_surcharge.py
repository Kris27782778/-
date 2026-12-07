"""超重補款計算（docs/10 第 3.2 節）：超出公克照比例、韓幣用鎖價除數換算、無條件進位到 NT$10。"""

from decimal import Decimal

import pytest

from app.schemas.system2.enums import FreightCurrency
from app.services.system2.errors import ValidationFailed
from app.services.system2.pricing_service import calculate_overweight_surcharge


def _calc(**kwargs):
    params = {
        "threshold_per_unit_g": 1000,
        "qty": 1,
        "actual_weight_g": 1500,
        "currency": FreightCurrency.TWD,
        "rate": 200,
        "divisor": None,
    }
    return calculate_overweight_surcharge(**{**params, **kwargs})


def test_twd_rate_is_proportional_and_rounded_up_to_10():
    # 超出 500 g × NT$200/kg = NT$100
    assert _calc().amount_twd == 100
    # 超出 1 g × NT$200/kg = NT$0.2 → 進位到 NT$10
    assert _calc(actual_weight_g=1001).amount_twd == 10
    # 超出 1234 g × NT$180/kg = NT$222.12 → NT$230
    assert _calc(actual_weight_g=2234, rate=180).amount_twd == 230


def test_not_over_threshold_is_zero():
    result = _calc(actual_weight_g=1000)
    assert (result.excess_g, result.amount_twd) == (0, 0)
    assert _calc(actual_weight_g=300).amount_twd == 0


def test_threshold_is_per_unit_times_qty():
    result = _calc(qty=3, actual_weight_g=3600)
    assert (result.threshold_g, result.excess_g) == (3000, 600)
    assert result.amount_twd == 120


def test_krw_rate_uses_given_divisor():
    # 超出 1000 g × ₩6,880/kg ÷ 41.5 = NT$165.78 → NT$170
    result = _calc(
        actual_weight_g=2000, currency=FreightCurrency.KRW, rate=6880, divisor=Decimal("41.5")
    )
    assert result.amount_twd == 170
    # 除數不同金額就不同：一定要用鎖價報價的除數，不是當日的
    other = _calc(
        actual_weight_g=2000, currency=FreightCurrency.KRW, rate=6880, divisor=Decimal("43")
    )
    assert other.amount_twd == 160


def test_krw_rate_needs_divisor():
    with pytest.raises(ValidationFailed):
        _calc(currency=FreightCurrency.KRW, rate=6880, divisor=None)


@pytest.mark.parametrize(
    "kwargs",
    [{"threshold_per_unit_g": 0}, {"qty": 0}, {"actual_weight_g": 0}, {"rate": 0}],
)
def test_invalid_inputs(kwargs):
    with pytest.raises(ValidationFailed):
        _calc(**kwargs)
