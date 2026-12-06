"""System 2 訂單、除數、通知 API。

規則本身（狀態圖、計價）已有 tests/unit 的單元測試；這裡測 API 層：
登入與角色檢查、只看得到自己的資料、規則被拒絕時回對的狀態碼、回應格式不洩漏內部成本。
"""

from decimal import Decimal

import pytest

from app.models.system2 import Notification

# ─────────────────────────── 顧客：查訂單 ───────────────────────────


def test_my_orders_only_returns_own_orders_and_hides_cost(api):
    mine = api.pending(api.an)
    api.pending(api.ming)
    api.draft(api.an)  # 草稿不列出

    res = api.client("customer1").get("/api/orders/me")

    assert res.status_code == 200
    body = res.json()
    assert [o["id"] for o in body] == [mine.id]
    assert body[0]["status"] == "pending_review"
    assert body[0]["status_label"] == "待審核"
    assert body[0]["card"]["type"] == "order_status"
    assert body[0]["can_cancel"] is True
    assert body[0]["can_reconfirm"] is False
    # 顧客看不到除數、成本、毛利（C5）
    for secret in ("cost_twd", "margin", "divisor"):
        assert secret not in res.text


def test_my_orders_requires_login(api):
    assert api.client().get("/api/orders/me").status_code == 401


# ─────────────────────────── 顧客：確認、重新確認、取消 ───────────────────────────


def test_customer_confirms_own_draft(api):
    order = api.draft()

    res = api.client("customer1").post(f"/api/orders/{order.id}/confirm")

    assert res.status_code == 200
    assert res.json()["status"] == "pending_review"


def test_cannot_confirm_someone_elses_draft(api):
    order = api.draft(api.ming)

    res = api.client("customer1").post(f"/api/orders/{order.id}/confirm")

    assert res.status_code == 403
    assert res.json()["code"] == "permission_denied"


def test_seller_cannot_confirm_for_customer(api):
    # 確認下單只能顧客本人按，管理者也不能代按
    order = api.draft()

    assert api.client("admin").post(f"/api/orders/{order.id}/confirm").status_code == 403


def test_confirm_twice_is_409(api):
    order = api.pending()

    res = api.client("customer1").post(f"/api/orders/{order.id}/confirm")

    assert res.status_code == 409
    assert res.json()["code"] == "invalid_transition"


def test_unknown_order_is_404(api):
    res = api.client("customer1").post("/api/orders/9999/confirm")

    assert res.status_code == 404
    assert res.json() == {"code": "not_found", "message": "找不到這筆訂單"}


def test_customer_cancels_pending_order(api):
    order = api.pending()

    res = api.client("customer1").post(f"/api/orders/{order.id}/cancel", json={"reason": "買錯"})

    assert res.status_code == 200
    assert res.json()["status"] == "cancelled"
    assert res.json()["can_cancel"] is False


def test_customer_cancel_without_body(api):
    order = api.pending()

    assert api.client("customer1").post(f"/api/orders/{order.id}/cancel").status_code == 200


def test_cannot_cancel_after_deposit_paid(api):
    order = api.deposit_paid()

    res = api.client("customer1").post(f"/api/orders/{order.id}/cancel")

    assert res.status_code == 409
    assert "已付訂金" in res.json()["message"]


def test_seller_cancel_returns_seller_view(api):
    order = api.pending()

    res = api.client("admin").post(f"/api/orders/{order.id}/cancel")

    assert res.status_code == 200
    assert res.json()["customer_name"] == "王小安"


def test_reject_then_customer_reconfirms(api):
    order = api.pending()
    seller = api.client("admin")
    customer = api.client("customer1")

    seller.post(f"/api/orders/{order.id}/review", json={"decision": "reject", "reason": "缺貨"})
    mine = customer.get("/api/orders/me").json()[0]
    assert mine["status"] == "rejected"
    assert mine["reject_reason"] == "缺貨"
    assert mine["can_reconfirm"] is True
    # 重新確認只有顧客本人能按，管理者畫面不出現這個選項
    row = seller.get("/api/orders").json()[0]
    assert row["allowed_transitions"] == ["cancelled"]

    res = customer.post(f"/api/orders/{order.id}/reconfirm")

    assert res.status_code == 200
    assert res.json()["status"] == "pending_review"
    assert res.json()["reject_reason"] is None


# ─────────────────────────── 管理者：列表 ───────────────────────────


def test_customer_cannot_list_all_orders(api):
    res = api.client("customer1").get("/api/orders")

    assert res.status_code == 403


def test_seller_lists_all_orders_with_internal_cost(api):
    a = api.pending(api.an)
    b = api.accepted(api.ming)

    res = api.client("admin").get("/api/orders")

    assert res.status_code == 200
    rows = {o["id"]: o for o in res.json()}
    assert set(rows) == {a.id, b.id}
    assert rows[a.id]["customer_name"] == "王小安"
    assert rows[a.id]["quote"]["type"] == "seller_quote"
    assert rows[a.id]["quote"]["cost_twd"] > 0
    assert rows[a.id]["allowed_transitions"] == ["rejected", "confirmed", "cancelled"]
    assert rows[a.id]["allowed_logistics"] == []  # 還沒成立，不能更新物流
    # 已接單但還沒付訂金：可以取消，不能開始採購
    assert rows[b.id]["allowed_transitions"] == ["cancelled"]
    assert rows[b.id]["allowed_logistics"] == []
    assert rows[b.id]["source"] == "website"
    assert (rows[b.id]["status_label"], rows[b.id]["payment_label"]) == ("已成立", "未付款")
    assert rows[b.id]["quote"]["status"] == "locked"


def test_seller_filters_by_status(api):
    api.pending()
    accepted = api.accepted()

    res = api.client("admin").get("/api/orders", params={"status": "confirmed"})

    assert [o["id"] for o in res.json()] == [accepted.id]


# ─────────────────────────── 管理者：審核 ───────────────────────────


def test_review_preview_does_not_write(api):
    order = api.pending()
    client = api.client("admin")

    same = client.get(f"/api/orders/{order.id}/review-preview").json()
    higher = client.get(
        f"/api/orders/{order.id}/review-preview", params={"margin_override": "0.3"}
    ).json()

    assert same["price_twd"] == same["confirmed_price_twd"] == order.price_twd
    assert same["can_accept"] is True
    assert higher["price_changed"] is True
    assert higher["can_accept"] is False
    assert Decimal(higher["margin_override"]) == Decimal("0.3")
    # 只是試算，訂單還是待審核
    assert client.get("/api/orders").json()[0]["status"] == "pending_review"


def test_review_preview_rejects_out_of_range_margin(api):
    order = api.pending()

    res = api.client("admin").get(
        f"/api/orders/{order.id}/review-preview", params={"margin_override": "0.5"}
    )

    assert res.status_code == 422


def test_accept_locks_price_and_notifies_customer(api):
    order = api.pending()

    res = api.client("admin").post(f"/api/orders/{order.id}/review", json={"decision": "accept"})

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "confirmed"
    assert body["quote"]["status"] == "locked"
    notes = api.client("customer1").get("/api/notifications/me").json()
    assert any("已接單" in n["message"] for n in notes["items"])


def test_accept_with_changed_price_is_409(api):
    order = api.pending()

    res = api.client("admin").post(
        f"/api/orders/{order.id}/review", json={"decision": "accept", "margin_override": "0.3"}
    )

    assert res.status_code == 409
    assert res.json()["code"] == "price_changed"


def test_accept_without_todays_divisor_is_409(api):
    order = api.pending()
    api.make_divisor_stale()

    res = api.client("admin").post(f"/api/orders/{order.id}/review", json={"decision": "accept"})

    assert res.status_code == 409
    assert res.json()["code"] == "cannot_quote"


def test_accept_cannot_change_items(api):
    order = api.pending()

    res = api.client("admin").post(
        f"/api/orders/{order.id}/review",
        json={"decision": "accept", "items": [{"variant_id": api.v[0][0], "qty": 2}]},
    )

    assert res.status_code == 422
    assert res.json()["code"] == "validation_failed"


def test_reject_requires_reason(api):
    order = api.pending()

    res = api.client("admin").post(f"/api/orders/{order.id}/review", json={"decision": "reject"})

    assert res.status_code == 422
    assert res.json()["message"] == "退回一定要寫原因"


def test_reject_can_change_items(api):
    order = api.pending()

    res = api.client("admin").post(
        f"/api/orders/{order.id}/review",
        json={
            "decision": "reject",
            "reason": "改成 2 件",
            "items": [{"variant_id": api.v[0][0], "qty": 2}],
        },
    )

    assert res.status_code == 200
    assert res.json()["quote"]["items"][0]["qty"] == 2
    assert res.json()["quote"]["payment"]["price_twd"] > order.price_twd


def test_customer_cannot_review(api):
    order = api.pending()

    res = api.client("customer1").post(
        f"/api/orders/{order.id}/review", json={"decision": "accept"}
    )

    assert res.status_code == 403


# ─────────────────────────── 管理者：物流與尾款 ───────────────────────────


def test_logistics_needs_confirmed_order(api):
    order = api.pending()

    res = api.client("admin").patch(
        f"/api/orders/{order.id}/logistics", json={"to_status": "purchased"}
    )

    assert res.status_code == 409
    assert res.json()["code"] == "invalid_transition"


def test_cannot_start_purchase_before_deposit(api):
    order = api.accepted()

    res = api.client("admin").patch(
        f"/api/orders/{order.id}/logistics", json={"to_status": "purchased"}
    )

    assert res.status_code == 409
    assert "還沒付訂金" in res.json()["message"]


def test_customer_cannot_update_logistics(api):
    order = api.deposit_paid()

    res = api.client("customer1").patch(
        f"/api/orders/{order.id}/logistics", json={"to_status": "purchased"}
    )

    assert res.status_code == 403


def test_full_logistics_then_balance_then_complete(api):
    order = api.deposit_paid()
    client = api.client("admin")
    first = client.get("/api/orders").json()[0]
    assert first["allowed_logistics"][0] == "purchased" and len(first["allowed_logistics"]) == 9

    res = client.patch(f"/api/orders/{order.id}/logistics", json={"to_status": "purchased"})
    assert res.status_code == 200, res.text
    assert (res.json()["status"], res.json()["logistics_status"]) == ("processing", "purchased")
    assert "purchased" not in res.json()["allowed_logistics"]  # 不能倒退或停在原地

    res = client.patch(f"/api/orders/{order.id}/logistics", json={"to_status": "at_store"})
    body = res.json()
    assert body["logistics_label"] == "已到取貨門市"
    assert body["payment_status"] == "balance_pending"
    assert body["can_record_balance"] is True and body["can_complete"] is False
    assert [(h["kind"], h["to_status"]) for h in body["history"]][-2:] == [
        ("logistics", "at_store"),
        ("payment", "balance_pending"),
    ]

    paid = client.post(f"/api/orders/{order.id}/payments", json={"note": "賣貨便已撥款"})
    assert paid.status_code == 200
    assert paid.json()["payment_status"] == "paid"
    assert paid.json()["can_record_balance"] is False
    assert client.post(f"/api/orders/{order.id}/payments").status_code == 409

    # 還沒取貨不能完成
    early = client.post(f"/api/orders/{order.id}/complete")
    assert early.status_code == 409 and "還沒取貨" in early.json()["message"]
    client.patch(f"/api/orders/{order.id}/logistics", json={"to_status": "picked_up"})
    done = client.post(f"/api/orders/{order.id}/complete", json={"note": "結案"})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "completed"
    assert done.json()["allowed_logistics"] == [] and done.json()["can_complete"] is False


def test_balance_before_store_arrival_is_409(api):
    order = api.deposit_paid()

    res = api.client("admin").post(f"/api/orders/{order.id}/payments")

    assert res.status_code == 409
    assert "取貨" in res.json()["message"]


def test_old_status_route_maps_to_logistics(api):
    order = api.deposit_paid()
    client = api.client("admin")

    res = client.patch(f"/api/orders/{order.id}/status", json={"to_status": "ordered"})

    assert res.status_code == 200, res.text
    assert res.headers["Deprecation"] == "true"
    assert res.json()["logistics_status"] == "purchased"
    res = client.patch(f"/api/orders/{order.id}/status", json={"to_status": "arrived"})
    assert res.json()["logistics_status"] == "arrived_tw"


def test_status_update_rejects_unknown_status(api):
    order = api.deposit_paid()
    client = api.client("admin")

    for bad in ("teleported", "cancelled"):
        res = client.patch(f"/api/orders/{order.id}/status", json={"to_status": bad})
        assert res.status_code == 422
    res = client.patch(f"/api/orders/{order.id}/logistics", json={"to_status": "teleported"})
    assert res.status_code == 422


# ─────────────────────────── 除數 ───────────────────────────


def test_divisor_status_is_seller_only(api):
    assert api.client("customer1").get("/api/fx/divisor").status_code == 403

    res = api.client("admin").get("/api/fx/divisor")

    assert res.status_code == 200
    assert res.json()["confirmed_today"] is True
    assert Decimal(res.json()["latest"]["value"]) > 0
    # 時間一定帶時區，前端才不會差 8 小時
    assert res.json()["latest"]["confirmed_at"].endswith(("Z", "+00:00"))


def test_confirm_divisor(api):
    api.make_divisor_stale()
    client = api.client("admin")
    assert client.get("/api/fx/divisor").json()["confirmed_today"] is False

    res = client.post("/api/fx/divisor", json={"value": "38.7", "source": "Creatrip 機場換錢"})

    assert res.status_code == 201
    assert Decimal(res.json()["value"]) == Decimal("38.7")
    assert client.get("/api/fx/divisor").json()["confirmed_today"] is True


@pytest.mark.parametrize(
    "body",
    [{"value": "3870", "source": "打錯小數點"}, {"value": "38.7", "source": "   "}],
    ids=["out-of-range", "blank-source"],
)
def test_confirm_divisor_validation(api, body):
    res = api.client("admin").post("/api/fx/divisor", json=body)

    assert res.status_code == 422


def test_customer_cannot_confirm_divisor(api):
    res = api.client("customer1").post("/api/fx/divisor", json={"value": "38.7", "source": "x"})

    assert res.status_code == 403


# ─────────────────────────── 通知 ───────────────────────────


def test_notifications_unread_and_mark_read(api):
    api.pending()
    client = api.client("customer1")

    before = client.get("/api/notifications/me").json()
    assert before["unread_count"] == 1
    note_id = before["items"][0]["id"]

    res = client.post(f"/api/notifications/{note_id}/read")

    assert res.status_code == 200
    assert res.json()["read_at"] is not None
    after = client.get("/api/notifications/me", params={"unread_only": True}).json()
    assert after == {"unread_count": 0, "items": []}


def test_cannot_read_someone_elses_notification(api):
    api.pending(api.ming)
    note = api.db.query(Notification).filter_by(user_id=api.ming.id).one()

    res = api.client("customer1").post(f"/api/notifications/{note.id}/read")

    assert res.status_code == 403
