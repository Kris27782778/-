"""訂金匯款證明 API：上傳的檔案安全、權限、核准與退回。"""

from pathlib import Path

import pytest

from app.api.system2 import uploads
from app.core.config import BACKEND_DIR
from app.models.system2 import PaymentProof
from app.seed_system2 import FAKE_PROOF
from app.services.system2.errors import NotFound

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


@pytest.fixture
def upload_dir(tmp_path) -> Path:
    return tmp_path / "uploads"


def _client(api, upload_dir, username, **settings):
    return api.client(username, system2_upload_dir=upload_dir, **settings)


def _upload(client, order_id, content=PNG, filename="receipt.png", amount=None, last5="12345"):
    data = {"account_last5": last5}
    if amount is not None:
        data["amount_twd"] = str(amount)
    return client.post(
        f"/api/orders/{order_id}/payment-proofs",
        files={"file": (filename, content, "image/png")},
        data=data,
    )


def _saved_files(upload_dir: Path) -> list[Path]:
    return [p for p in upload_dir.rglob("*") if p.is_file()]


# ─────────────────────────── 上傳 ───────────────────────────


def test_customer_uploads_proof(api, upload_dir):
    order = api.accepted()
    client = _client(api, upload_dir, "customer1")

    res = _upload(client, order.id, amount=order.deposit_twd)

    assert res.status_code == 201
    assert res.json()["status"] == "pending"
    assert "file_path" not in res.json()  # 不透露伺服器上的路徑
    [saved] = _saved_files(upload_dir)
    assert saved.parent.name == "proofs"
    assert saved.read_bytes() == PNG

    mine = client.get("/api/orders/me").json()[0]
    assert mine["has_pending_proof"] is True
    assert mine["latest_proof"]["status"] == "pending"
    assert mine["can_upload_proof"] is False
    assert mine["can_cancel"] is False  # 有待核對的證明不能取消


def test_jpeg_is_accepted(api, upload_dir):
    order = api.accepted()

    res = _upload(
        _client(api, upload_dir, "customer1"), order.id, JPG, "a.jpg", amount=order.deposit_twd
    )

    assert res.status_code == 201
    assert _saved_files(upload_dir)[0].suffix == ".jpg"


@pytest.mark.parametrize(
    ("content", "filename"),
    [(SVG, "receipt.png"), (b"<html><script>alert(1)</script>", "receipt.jpg"), (b"", "x.png")],
    ids=["svg-renamed-png", "html-renamed-jpg", "empty"],
)
def test_rejects_non_images_even_with_image_name(api, upload_dir, content, filename):
    order = api.accepted()

    res = _upload(_client(api, upload_dir, "customer1"), order.id, content, filename, amount=1)

    assert res.status_code == 422
    assert res.json()["message"] == "截圖只接受 JPG 或 PNG 圖片"
    assert _saved_files(upload_dir) == []


def test_rejects_too_large_file(api, upload_dir):
    order = api.accepted()
    big = PNG + b"\x00" * (1024 * 1024)

    res = _upload(
        _client(api, upload_dir, "customer1", payment_proof_max_mb=1), order.id, big, amount=1
    )

    assert res.status_code == 422
    assert "1 MB" in res.json()["message"]
    assert _saved_files(upload_dir) == []


def test_ignores_client_filename(api, upload_dir):
    order = api.accepted()

    res = _upload(
        _client(api, upload_dir, "customer1"),
        order.id,
        filename="../../../etc/evil.png",
        amount=order.deposit_twd,
    )

    assert res.status_code == 201
    [saved] = _saved_files(upload_dir)
    assert saved.is_relative_to(upload_dir / "proofs")
    assert "evil" not in saved.name


def test_cannot_upload_for_someone_elses_order(api, upload_dir):
    order = api.accepted(api.ming)

    res = _upload(_client(api, upload_dir, "customer1"), order.id, amount=order.deposit_twd)

    assert res.status_code == 403
    assert _saved_files(upload_dir) == []  # 規則擋下時，剛存的檔案要刪掉


def test_cannot_upload_before_accepted(api, upload_dir):
    order = api.pending()

    res = _upload(_client(api, upload_dir, "customer1"), order.id, amount=100)

    assert res.status_code == 409
    assert _saved_files(upload_dir) == []


def test_rejects_invalid_last5(api, upload_dir):
    order = api.accepted()

    res = _upload(_client(api, upload_dir, "customer1"), order.id, amount=100, last5="12a45")

    assert res.status_code == 422
    assert _saved_files(upload_dir) == []


def test_upload_requires_amount(api, upload_dir):
    order = api.accepted()

    res = _upload(_client(api, upload_dir, "customer1"), order.id)

    assert res.status_code == 422


def test_upload_requires_login(api, upload_dir):
    order = api.accepted()

    assert _upload(_client(api, upload_dir, None), order.id, amount=1).status_code == 401


# ─────────────────────────── 列表與截圖 ───────────────────────────


def test_seller_lists_proofs_with_deposit_to_compare(api, upload_dir):
    order = api.accepted()
    _upload(_client(api, upload_dir, "customer1"), order.id, amount=order.deposit_twd)
    seller = _client(api, upload_dir, "admin")

    res = seller.get("/api/payment-proofs", params={"status": "pending"})

    assert res.status_code == 200
    [row] = res.json()
    assert row["customer_name"] == "王小安"
    assert row["deposit_twd"] == order.deposit_twd
    assert row["amount_twd"] == order.deposit_twd
    assert seller.get("/api/payment-proofs", params={"status": "approved"}).json() == []


def test_customer_cannot_list_proofs(api, upload_dir):
    assert _client(api, upload_dir, "customer1").get("/api/payment-proofs").status_code == 403


def test_image_visible_to_owner_and_seller_only(api, upload_dir):
    order = api.accepted()
    proof_id = _upload(
        _client(api, upload_dir, "customer1"), order.id, amount=order.deposit_twd
    ).json()["id"]
    url = f"/api/payment-proofs/{proof_id}/image"

    owner = _client(api, upload_dir, "customer1").get(url)
    assert owner.status_code == 200
    assert owner.content == PNG
    assert owner.headers["content-type"] == "image/png"
    assert owner.headers["cache-control"] == "private, no-store"
    assert owner.headers["x-content-type-options"] == "nosniff"

    assert _client(api, upload_dir, "admin").get(url).status_code == 200
    assert _client(api, upload_dir, "customer2").get(url).status_code == 403
    assert _client(api, upload_dir, None).get(url).status_code == 401


def test_image_path_cannot_escape_upload_dir(api, upload_dir):
    # 就算資料庫裡的路徑被改成 ../，也讀不到上傳資料夾外的檔案
    secret = upload_dir.parent / "secret.png"
    secret.write_bytes(PNG)
    order = api.accepted()
    proof = PaymentProof(
        order_id=order.id, user_id=api.an.id, file_path="../secret.png", amount_twd=1,
        account_last5="12345",
    )  # fmt: skip
    api.db.add(proof)
    api.db.commit()

    res = _client(api, upload_dir, "admin").get(f"/api/payment-proofs/{proof.id}/image")

    assert res.status_code == 404


def test_resolve_rejects_traversal(tmp_path):
    with pytest.raises(NotFound):
        uploads.resolve(tmp_path, "../../etc/passwd")


def test_seed_fake_receipt_is_committed_png():
    path = BACKEND_DIR / "data" / "uploads" / FAKE_PROOF
    assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


# ─────────────────────────── 核准與退回 ───────────────────────────


def test_underpaid_proof_cannot_be_approved(api, upload_dir):
    order = api.accepted()
    proof_id = _upload(
        _client(api, upload_dir, "customer1"), order.id, amount=order.deposit_twd - 1
    ).json()["id"]

    res = _client(api, upload_dir, "admin").post(f"/api/payment-proofs/{proof_id}/approve")

    assert res.status_code == 422
    assert "少於應付訂金" in res.json()["message"]


def test_approve_marks_deposit_paid(api, upload_dir):
    order = api.accepted()
    proof_id = _upload(
        _client(api, upload_dir, "customer1"), order.id, amount=order.deposit_twd
    ).json()["id"]
    seller = _client(api, upload_dir, "admin")

    res = seller.post(f"/api/payment-proofs/{proof_id}/approve", json={"note": "已入帳"})

    assert res.status_code == 200
    assert res.json()["status"] == "approved"
    row = seller.get("/api/orders").json()[0]
    assert row["payment_status"] == "deposit_paid"
    assert row["allowed_transitions"] == []  # 處理中由物流帶動，不是按鈕
    assert row["allowed_logistics"][0] == "purchased"
    # 重複核准
    assert seller.post(f"/api/payment-proofs/{proof_id}/approve").status_code == 409


def test_customer_cannot_approve(api, upload_dir):
    order = api.accepted()
    client = _client(api, upload_dir, "customer1")
    proof_id = _upload(client, order.id, amount=order.deposit_twd).json()["id"]

    assert client.post(f"/api/payment-proofs/{proof_id}/approve").status_code == 403


def test_reject_requires_reason(api, upload_dir):
    order = api.accepted()
    proof_id = _upload(_client(api, upload_dir, "customer1"), order.id, amount=1).json()["id"]

    res = _client(api, upload_dir, "admin").post(
        f"/api/payment-proofs/{proof_id}/reject", json={"reason": "   "}
    )

    assert res.status_code == 422


def test_rejected_proof_lets_customer_reupload(api, upload_dir):
    order = api.accepted()
    customer = _client(api, upload_dir, "customer1")
    proof_id = _upload(customer, order.id, amount=order.deposit_twd - 100).json()["id"]

    res = _client(api, upload_dir, "admin").post(
        f"/api/payment-proofs/{proof_id}/reject", json={"reason": "金額少了 NT$100"}
    )

    assert res.status_code == 200
    mine = customer.get("/api/orders/me").json()[0]
    assert mine["latest_proof"]["status"] == "rejected"
    assert mine["latest_proof"]["reject_reason"] == "金額少了 NT$100"
    assert mine["can_upload_proof"] is True
    assert _upload(customer, order.id, amount=order.deposit_twd).status_code == 201


# ─────────────────────────── 匯款資訊 ───────────────────────────


def test_customer_sees_payment_info(api):
    res = api.client("customer1").get("/api/payment-info")

    assert res.status_code == 200
    body = res.json()
    assert "模擬" in body["bank_name"]  # Demo 只放模擬帳號（憲法第三條第 5 款）
    assert body["account_number"]
    assert "賣貨便" in body["balance_instructions"]


def test_payment_info_requires_login(api):
    assert api.client().get("/api/payment-info").status_code == 401


def test_payment_info_not_set_is_404(api):
    from app.models.system2 import PaymentSettings

    api.db.query(PaymentSettings).delete()
    api.db.commit()

    res = api.client("customer1").get("/api/payment-info")

    assert res.status_code == 404
    assert res.json()["message"] == "尚未設定付款資訊，請洽管理者"
