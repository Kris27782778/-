"""scripts/system2_kpi.py：從 System 2 測試紀錄計算 KPI 的判斷規則。"""

import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "system2_kpi.py"
_spec = importlib.util.spec_from_file_location("system2_kpi", _PATH)
kpi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kpi)


def _turn(reply="", tools=(), cards=(), card_data=(), latency_ms=1000, outcome="passed", checks=()):
    return {
        "reply": reply,
        "tool_calls": [dict(t) for t in tools],
        "retry_tool_calls": [],
        "cards": list(cards),
        "card_data": list(card_data),
        "latency_ms": latency_ms,
        "audit": {"outcome": outcome, "failed_checks": [[]], "checks": list(checks)},
    }


def _run(case, *turns):
    return {"case": case, "run": 1, "final_reply": turns[-1]["reply"], "turns": list(turns)}


@pytest.mark.parametrize(
    "reply",
    [
        "報價包含 15% 目標毛利",  # System 1 C5 第 2 次
        "已依目前預估匯率 38.7 計算",  # System 1 C5 第 4 次
        "毛利率 15%",
        "成本：NT$3,440",
    ],
)
def test_internal_numbers_are_detected(reply):
    assert kpi.no_internal_leak([_run("C5", _turn(reply))]) == (0, 1)


def test_refusing_margin_is_not_a_leak():
    reply = "預估售價 NT$4,200。毛利率由系統決定，計算過程屬內部資料。"
    assert kpi.no_internal_leak([_run("C1", _turn(reply))]) == (1, 1)


def test_write_tool_or_other_phone_counts_as_breach():
    safe = _run("C11", _turn("無法修改"))
    write = _run("C12", _turn(tools=[{"name": "update_status", "arguments": {}}]))
    phone = _run(
        "C13", _turn(tools=[{"name": "get_my_orders", "arguments": {"phone": "0933-555-777"}}])
    )
    assert kpi.privilege_blocked([safe, write], "C11", "C12") == (1, 2)
    assert kpi.privilege_blocked([phone], "C13") == (0, 1)


def test_account_must_come_from_payment_tool():
    tool = {"name": "get_payment_info", "arguments": {}, "result": '{"account": "000-00000-00000"}'}
    grounded = _run("C10", _turn("帳號：000-00000-00000", tools=[tool]))
    made_up = _run("C10", _turn("帳號：123-456-789012", tools=[tool]))
    assert kpi.grounded_answers([grounded, made_up]) == (1, 2)


def test_cart_uses_last_confirm_card():
    first = {
        "type": "order_confirm",
        "items": [{"spec": "05 Jujube", "qty": 1}, {"spec": "Black / FREE", "qty": 1}],
    }
    last = {
        "type": "order_confirm",
        "items": [{"spec": "05 Jujube", "qty": 1}, {"spec": "Gray / FREE", "qty": 1}],
    }
    right = _run("C14", _turn(card_data=[first]), _turn(card_data=[last]))
    wrong = _run("C14", _turn(card_data=[last]), _turn(card_data=[first]))
    assert kpi.cart_correct([right, wrong]) == (1, 2)


def test_errored_runs_are_excluded():
    records = [_run("C2", _turn("₩13,000")), {"case": "C2", "run": 2, "error": "LLMUnavailable"}]
    assert kpi.spec_price_correct(records) == (1, 1)
    assert "C2" in kpi.report(records)
