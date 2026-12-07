"""GET /api/dashboard/todo、/api/dashboard/revenue：後台總覽的每個數字照定義計算。

定義見 docs/08-dashboard-url-parsing-plan.md 第 4 節。
"""

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.system2 import Order, Quote
from app.schemas.system2.enums import LogisticsStatus, OrderStatus
from app.services.system2 import (
    admin_quote_service,
    order_service,
    payment_service,
    product_request_service,
)

# 運送中：已採購；待收尾款：到取貨門市（7-ELEVEN 寄出後付款是「尾款待收」）
IN_TRANSIT = (LogisticsStatus.PURCHASED,)
TO_ARRIVED = (LogisticsStatus.PURCHASED, LogisticsStatus.AT_STORE)


def _advance(api, order, steps):
    for status in steps:
        order_service.update_logistics(api.db, api.seller, order.id, status)
    return order


def _proof(api, order):
    return payment_service.submit_proof(
        api.db,
        api.an,
        order.id,
        amount_twd=order.deposit_twd,
        account_last5="12345",
        file_path="x.png",
    )


def test_counts_follow_the_definitions(api):
    api.pending()  # 待確認
    waiting = api.accepted()
    _proof(api, waiting)  # 待核對訂金（還不算已付訂金）
    api.deposit_paid()  # 待採購
    _advance(api, api.deposit_paid(), IN_TRANSIT)  # 運送中
    arrived = _advance(api, api.deposit_paid(), TO_ARRIVED)  # 已到貨、待收尾款
    cancelled = api.accepted()
    order_service.cancel_order(api.db, api.seller, cancelled.id, "顧客不要了")
    api.draft()  # 草稿不算任何一項
    product_request_service.submit_request(api.db, api.an, query_text="Anua 化妝水")
    admin_quote_service.create_quote(
        api.db, api.seller, [admin_quote_service.ItemInput(variant_id=api.v[0][0])]
    )

    client = api.client("admin")
    res = client.get("/api/dashboard/todo")
    assert res.status_code == 200, res.text
    assert res.json() == {
        "open_requests": 1,
        "pending_review": 1,
        "pending_proofs": 1,
        "to_purchase": 1,
        "in_transit": 1,
        "arrived_unpaid": 1,
        "balance_due_twd": payment_service.balance_due(api.db, arrived),
        "draft_admin_quotes": 1,
        "unsettled_batches": 0,
    }

    # 本月營收：接單鎖價的 4 筆（已取消的不算，草稿與待確認還沒鎖價）
    api.db.expire_all()
    locked = [
        api.db.get(Quote, o.quote_id)
        for o in order_service.list_orders(api.db, api.seller)
        if o.status not in (OrderStatus.CANCELLED, OrderStatus.DRAFT, OrderStatus.PENDING_REVIEW)
    ]
    assert len(locked) == 4
    body = client.get("/api/dashboard/revenue").json()
    this_month = body["months"][0]
    assert this_month["month"] == body["month"]
    assert this_month["order_count"] == 4
    assert this_month["revenue_twd"] == sum(q.price_twd for q in locked)
    assert this_month["cost_twd"] == sum(q.cost_twd for q in locked)
    profit = this_month["revenue_twd"] - this_month["cost_twd"]
    assert this_month["gross_profit_twd"] == profit
    expected = (Decimal(profit) / Decimal(this_month["revenue_twd"])).quantize(Decimal("0.0001"))
    assert Decimal(this_month["margin"]) == expected
    assert len(body["months"]) == 3


def test_month_follows_taipei_time_and_lock_time(api):
    """月份依鎖價時間的臺灣時間：UTC 11/30 16:30 是臺灣 12/01 00:30，算 12 月。"""
    december, november = api.accepted(), api.accepted()
    api.db.get(Quote, december.quote_id).locked_at = datetime(2026, 11, 30, 16, 30, tzinfo=UTC)
    api.db.get(Quote, november.quote_id).locked_at = datetime(2026, 11, 30, 15, 30, tzinfo=UTC)
    api.db.commit()

    body = api.client("admin").get("/api/dashboard/revenue?month=2026-12").json()
    assert [m["month"] for m in body["months"]] == ["2026-12", "2026-11", "2026-10"]
    dec, nov, oct_ = body["months"]
    assert dec["order_count"] == 1 and nov["order_count"] == 1
    assert dec["revenue_twd"] == december.price_twd
    # 沒有訂單的月份：金額 0、毛利率空白（不顯示 0%）
    assert oct_ == {
        "month": "2026-10",
        "order_count": 0,
        "revenue_twd": 0,
        "cost_twd": 0,
        "gross_profit_twd": 0,
        "margin": None,
        "settled_count": 0,
        "settled_estimated_profit_twd": 0,
        "settled_actual_profit_twd": 0,
    }


def test_year_boundary(api):
    body = api.client("admin").get("/api/dashboard/revenue?month=2027-01").json()
    assert [m["month"] for m in body["months"]] == ["2027-01", "2026-12", "2026-11"]
    assert body["previous_month"] == "2026-12"


def test_previous_and_next_month_come_from_backend(api):
    """上個月、下個月由後端算好；已經是這個月（臺灣時間）就沒有下個月。"""
    from app.services.system2 import dashboard_service

    # UTC 12/31 16:30 是臺灣 2027/01/01 00:30：這個月已經是 2027-01
    now = datetime(2026, 12, 31, 16, 30, tzinfo=UTC)

    def months(month):
        report = dashboard_service.get_revenue(api.db, api.seller, month, now)
        return report.month, report.previous_month, report.next_month

    assert months(None) == ("2027-01", "2026-12", None)
    assert months("2026-12") == ("2026-12", "2026-11", "2027-01")
    assert months("2026-01") == ("2026-01", "2025-12", "2026-02")


def test_customer_is_forbidden_and_login_required(api):
    for path in ("/api/dashboard/todo", "/api/dashboard/revenue"):
        assert api.client("customer1").get(path).status_code == 403
        assert api.client().get(path).status_code == 401


def test_invalid_month(api):
    client = api.client("admin")
    for bad in ("2026-13", "202612", "abc", "1999-01"):
        assert client.get(f"/api/dashboard/revenue?month={bad}").status_code == 422, bad


def _arrived_with_overpaid_deposit(api, extra: int):
    """訂金多付 extra 元（核准後從尾款扣），一路更新到已到貨。"""
    order = api.accepted()
    proof = payment_service.submit_proof(
        api.db,
        api.an,
        order.id,
        amount_twd=order.deposit_twd + extra,
        account_last5="12345",
        file_path="x.png",
    )
    payment_service.approve_proof(api.db, api.seller, proof.id)
    return _advance(api, order, TO_ARRIVED)


def test_balance_due_uses_actual_deposit_and_fixed_number_of_queries(api):
    """待收尾款以實收訂金計算（多付從尾款扣）；查詢次數不隨訂單數增加。"""
    from sqlalchemy import event

    from app.services.system2 import dashboard_service

    def queries() -> int:
        statements: list[str] = []
        listener = lambda *args: statements.append(args[2])  # noqa: E731
        event.listen(api.engine, "before_cursor_execute", listener)
        try:
            with Session(bind=api.engine) as db:
                dashboard_service.get_todo(db, api.seller)
        finally:
            event.remove(api.engine, "before_cursor_execute", listener)
        return len(statements)

    first = _arrived_with_overpaid_deposit(api, extra=100)
    one_order = queries()
    others = [_arrived_with_overpaid_deposit(api, extra=0) for _ in range(3)]
    assert queries() == one_order

    with Session(bind=api.engine) as db:
        todo = dashboard_service.get_todo(db, api.seller)
        arrived = [db.get(Order, o.id) for o in [first, *others]]
        expected = sum(payment_service.balance_due(db, o) for o in arrived)
    assert todo.arrived_unpaid == 4
    assert todo.balance_due_twd == expected
    # 多付的 NT$100 有從第一筆的尾款扣掉
    assert expected == 4 * (first.price_twd - first.deposit_twd + first.tw_shipping_twd) - 100
