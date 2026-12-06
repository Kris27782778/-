"""端對端流程（docs/06 第 9 節）：全部透過 REST API，不經 LLM。

下單 → 管理者退回 → 顧客重新確認 → 接單、鎖價 → 顧客上傳匯款證明
→ 管理者退回一次、顧客重傳、管理者核准 → 依序更新狀態到到貨 → 登記尾款。
每一步檢查狀態、付款、通知是否正確。

只有「建立草稿」直接呼叫 service：正式系統裡草稿是 AI 在聊天中建立的（order-mcp）。
"""

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

LOGISTICS = (
    "purchased",
    "kr_received",
    "awaiting_consolidation",
    "shipped_tw",
    "arrived_tw",
    "packing",
    "shipped_711",
    "at_store",
    "picked_up",
)


def test_order_lifecycle_through_api(api, tmp_path):
    settings = {"system2_upload_dir": tmp_path / "uploads"}
    customer = api.client("customer1", **settings)
    seller = api.client("admin", **settings)
    order_id = api.draft().id

    def mine() -> dict:
        [row] = customer.get("/api/orders/me").json()
        return row

    def seller_row() -> dict:
        [row] = seller.get("/api/orders").json()
        return row

    def latest_notice() -> str:
        return customer.get("/api/notifications/me").json()["items"][0]["message"]

    def upload(amount: int) -> int:
        res = customer.post(
            f"/api/orders/{order_id}/payment-proofs",
            files={"file": ("r.png", PNG, "image/png")},
            data={"amount_twd": str(amount), "account_last5": "54321"},
        )
        assert res.status_code == 201, res.text
        return res.json()["id"]

    # 1. 顧客確認下單
    assert customer.post(f"/api/orders/{order_id}/confirm").json()["status"] == "pending_review"
    assert "等待管理者確認報價" in latest_notice()

    # 2. 管理者退回（改成 2 件）
    res = seller.post(
        f"/api/orders/{order_id}/review",
        json={
            "decision": "reject",
            "reason": "這款限購 2 件，幫您改成 2 件",
            "items": [{"variant_id": api.v[0][0], "qty": 2}],
        },
    )
    assert res.status_code == 200
    assert mine()["status"] == "rejected"
    assert mine()["can_reconfirm"] is True
    assert "需要您重新確認" in latest_notice()

    # 3. 顧客看過修正後的內容，重新確認
    assert customer.post(f"/api/orders/{order_id}/reconfirm").json()["status"] == "pending_review"

    # 4. 管理者接單（鎖價）
    preview = seller.get(f"/api/orders/{order_id}/review-preview").json()
    assert preview["can_accept"] is True
    accepted = seller.post(f"/api/orders/{order_id}/review", json={"decision": "accept"}).json()
    assert accepted["status"] == "confirmed"
    assert accepted["quote"]["status"] == "locked"
    deposit = accepted["payment"]["deposit_twd"]
    assert f"請匯訂金 NT${deposit}" in latest_notice()
    assert mine()["can_upload_proof"] is True

    # 5. 顧客上傳匯款證明，但金額少了
    first = upload(deposit - 50)
    assert mine()["has_pending_proof"] is True
    assert seller_row()["allowed_transitions"] == []  # 待核對時不能採購也不能取消

    # 6. 管理者退回匯款證明
    res = seller.post(f"/api/payment-proofs/{first}/reject", json={"reason": "金額少了 NT$50"})
    assert res.status_code == 200
    assert mine()["latest_proof"]["reject_reason"] == "金額少了 NT$50"
    assert "匯款證明被退回" in latest_notice()

    # 7. 顧客重傳，管理者核准
    second = upload(deposit)
    assert seller.post(f"/api/payment-proofs/{second}/approve").status_code == 200
    assert mine()["payment_status"] == "deposit_paid"
    assert "已確認收款" in latest_notice()

    # 8. 依序更新物流狀態到取貨門市
    for step in LOGISTICS[:-1]:
        res = seller.patch(f"/api/orders/{order_id}/logistics", json={"to_status": step})
        assert res.status_code == 200, res.text
        assert mine()["logistics_status"] == step
    assert mine()["status"] == "processing"
    assert mine()["payment_status"] == "balance_pending"
    cod = mine()["card"]["payment"]["cod_twd"]
    assert f"取貨時請付 NT${cod}" in latest_notice()

    # 9. 取貨不等於付清：登記尾款入帳後才能完成
    seller.patch(f"/api/orders/{order_id}/logistics", json={"to_status": "picked_up"})
    assert mine()["payment_status"] == "balance_pending"
    paid = seller.post(f"/api/orders/{order_id}/payments").json()
    assert paid["payment_status"] == "paid"
    assert "訂單已付清" in latest_notice()
    done = seller.post(f"/api/orders/{order_id}/complete").json()
    assert mine()["status"] == "completed"
    assert "已完成" in latest_notice()

    # 狀態歷程完整、沒有跳關
    assert (
        [(h["kind"], h["to_status"]) for h in done["history"]]
        == [
            ("order", "pending_review"),
            ("order", "rejected"),
            ("order", "pending_review"),
            ("order", "confirmed"),
            ("payment", "deposit_pending"),
            ("payment", "unpaid"),  # 第一次匯款證明被退回
            ("payment", "deposit_pending"),
            ("payment", "deposit_paid"),
            ("order", "processing"),
            *[("logistics", s) for s in LOGISTICS[:7]],
            ("payment", "balance_pending"),
            *[("logistics", s) for s in LOGISTICS[7:]],
            ("payment", "paid"),
            ("order", "completed"),
        ]
    )
