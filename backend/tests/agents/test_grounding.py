"""管理者報價的數字出處檢查（grounding.py）：AI 填進寫入工具的數字必須是管理者說過的（C2）。"""

from app.agents.system2.grounding import build_evidence, ungrounded


def _missing(message: str, arguments: dict, results=()) -> list[str]:
    return ungrounded(arguments, build_evidence([message], results))


def test_numbers_from_message_are_grounded():
    msg = "這件韓幣 39,000、0.8 公斤，毛利 18%，國際運費每公斤 230 元"
    args = {
        "items": [{"price_krw": 39000, "weight_g": 800, "qty": 2}],
        "margin": 0.18,
        "freight_rate": 230,
    }
    assert _missing(msg, args) == []


def test_unit_conversions():
    assert _missing("3.9萬韓元", {"items": [{"price_krw": 39000}]}) == []
    assert _missing("重量 0.3kg", {"items": [{"weight_g": 300}]}) == []
    assert _missing("重量 300g", {"items": [{"weight_g": 300}]}) == []
    assert _missing("毛利率 15％", {"margin": 0.15}) == []
    assert _missing("毛利率用 15", {"margin": 0.15}) == []


def test_invented_numbers_are_caught():
    args = {"items": [{"price_krw": 45000, "weight_g": 500}], "divisor_value": 40}
    assert _missing("幫我報價這件外套", args) == [
        "price_krw=45000",
        "weight_g=500",
        "divisor_value=40",
    ]


def test_nested_final_prices_and_changes():
    msg = "背心改成 1200 元，原因是熱門款"
    ok = {"final_prices": [{"item_id": 7, "unit_price_twd": 1200, "reason": "熱門款"}]}
    assert _missing(msg, ok) == []
    bad = {"final_prices": [{"item_id": 7, "unit_price_twd": 1300, "reason": "熱門款"}]}
    assert _missing(msg, bad) == ["unit_price_twd=1300"]


def test_ids_and_qty_are_not_checked():
    assert _missing("加一件", {"quote_id": 12, "items": [{"item_id": 3, "qty": 4}]}) == []


def test_read_tool_results_count_but_write_results_do_not():
    args = {"items": [{"price_krw": 29900}]}
    read = [("check_variant", {"variant": {"price_krw": 29900}})]
    assert _missing("用資料庫的價格", args, read) == []
    write = [("admin_quote_update", {"card": {"price_krw": 29900}})]
    assert _missing("用資料庫的價格", args, write) == ["price_krw=29900"]


def test_zero_cost_needs_the_manager_to_say_none():
    args = {"packaging_twd": 0, "other_cost_twd": 0}
    assert _missing("包裝和其他成本都沒有", args) == []
    assert _missing("幫我報價", args) == ["packaging_twd=0", "other_cost_twd=0"]
    # 「沒有」只放寬額外成本的 0，不放寬價格
    assert _missing("沒有網址", {"items": [{"price_krw": 0}]}) == ["price_krw=0"]


def test_zero_cost_is_per_field_and_per_clause():
    # 只說包裝和其他成本沒有：境內運費不能跟著填 0
    args = {"domestic_shipping_krw": 0, "packaging_twd": 0, "other_cost_twd": 0}
    assert _missing("包裝和其他成本都沒有", args) == ["domestic_shipping_krw=0"]
    # 同一句裡分開的子句：「包裝沒有」不會讓後面的境內運費也變成沒有
    assert _missing("包裝沒有，境內運費 3000", {"domestic_shipping_krw": 0}) == [
        "domestic_shipping_krw=0"
    ]
    assert _missing("包裝沒有，境內運費 3000", {"packaging_twd": 0}) == []
    assert _missing("韓國境內免運", {"domestic_shipping_krw": 0}) == []
    assert _missing("境內運費、包裝、其他成本都不用", args) == []


def test_international_freight_does_not_count_as_domestic():
    assert _missing("國際運費沒有變", {"domestic_shipping_krw": 0}) == ["domestic_shipping_krw=0"]
    # 另一個子句明確說了境內沒有運費，就算有出處
    assert _missing("國際運費不變，境內也沒有運費", {"domestic_shipping_krw": 0}) == []
    assert _missing("國際運費和境內運費都沒有", {"domestic_shipping_krw": 0}) == []


def test_measured_weight_type_needs_the_manager_to_say_so():
    item = {"items": [{"price_krw": 59000, "weight_g": 700, "weight_type": "measured"}]}
    assert _missing("韓幣 59,000、0.7 公斤", item) == [
        "weight_type=measured（管理者沒說是實測，不要填 weight_type）"
    ]
    assert _missing("韓幣 59,000，實測 0.7 公斤", item) == []
    provided = {"items": [{"price_krw": 59000, "weight_g": 700, "weight_type": "provided"}]}
    assert _missing("韓幣 59,000、0.7 公斤", provided) == []


def test_official_weight_type_needs_a_source():
    """管理者只說「0.7 公斤」不能標成官網標示；說了是官網寫的，或工具查到的規格是官網重量才可以。"""
    official = {"items": [{"price_krw": 59000, "weight_g": 700, "weight_type": "official"}]}
    assert _missing("韓幣 59,000、0.7 公斤", official) == [
        "weight_type=official（管理者沒說是官網寫的，不要填 weight_type）"
    ]
    assert _missing("韓幣 59,000，官網寫 0.7 公斤", official) == []
    variant = {"variants": [{"id": 3, "weight_g": 700, "weight_type": "official"}]}
    evidence = build_evidence(["韓幣 59,000"], [("get_variants", variant)])
    assert ungrounded(official, evidence) == []


def test_surcharge_terms_need_a_source():
    """超重補款的門檻與費率和其他數字一樣，要是管理者說過的（docs/10 第 6 節）。"""
    msg = "這雙長靴設成特殊商品，超過 1.8 公斤每公斤補 250 元"
    args = {"items": [{"item_id": 3, "surcharge_threshold_g": 1800, "surcharge_rate": 250}]}
    assert _missing(msg, args) == []
    invented = {"items": [{"item_id": 3, "surcharge_threshold_g": 2000, "surcharge_rate": 300}]}
    assert _missing(msg, invented) == ["surcharge_threshold_g=2000", "surcharge_rate=300"]
