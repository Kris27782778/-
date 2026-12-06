"""付款登記（模擬）：訂金匯款證明核對、尾款登記、付款資訊。"""

import pytest

from app.schemas.system2.enums import LogisticsStatus, OrderStatus, PaymentStatus, ProofStatus
from app.services.system2 import order_service, payment_service
from app.services.system2.errors import InvalidTransition, PermissionDenied, ValidationFailed


def _submit(world, order, amount=495, last5="12345", customer=None):
    return payment_service.submit_proof(
        world.db,
        customer or world.an,
        order.id,
        amount_twd=amount,
        account_last5=last5,
        file_path="proofs/1.png",
    )


def test_cannot_upload_before_accept(world):
    with pytest.raises(InvalidTransition, match="接單後"):
        _submit(world, world.pending())


def test_only_one_pending_proof(world):
    order = world.accepted()
    _submit(world, order)
    with pytest.raises(InvalidTransition, match="等待核對"):
        _submit(world, order)


@pytest.mark.parametrize("last5", ["1234", "123456", "abcde", ""])
def test_last5_must_be_five_digits(world, last5):
    with pytest.raises(ValidationFailed, match="末五碼"):
        _submit(world, world.accepted(), last5=last5)


def test_other_customer_cannot_upload(world):
    with pytest.raises(PermissionDenied):
        _submit(world, world.accepted(), customer=world.ming)


def test_underpaid_cannot_be_approved(world):
    proof = _submit(world, world.accepted(), amount=494)
    with pytest.raises(ValidationFailed, match="只能退回"):
        payment_service.approve_proof(world.db, world.seller, proof.id)


def test_overpaid_is_approved_and_reduces_balance(world):
    order = world.accepted()
    proof = _submit(world, order, amount=600)
    payment_service.approve_proof(world.db, world.seller, proof.id)
    order = order_service.load_order(world.db, order.id)
    assert order.payment_status == PaymentStatus.DEPOSIT_PAID
    # 售價 990 − 已收 600 ＋ 運費 38
    assert payment_service.balance_due(world.db, order) == 428


def test_reject_then_reupload_then_approve(world):
    order = world.accepted()
    first = _submit(world, order, amount=400)
    with pytest.raises(ValidationFailed, match="原因"):
        payment_service.reject_proof(world.db, world.seller, first.id, "")
    payment_service.reject_proof(world.db, world.seller, first.id, "金額不足")
    assert first.status == ProofStatus.REJECTED
    second = _submit(world, order)
    payment_service.approve_proof(world.db, world.seller, second.id)
    order = order_service.load_order(world.db, order.id)
    assert order.payment_status == PaymentStatus.DEPOSIT_PAID
    assert [p.proof_id for p in order.payments] == [second.id]
    assert order.payments[0].recorded_by == world.seller.id


def test_proof_handled_once(world):
    proof = _submit(world, world.accepted())
    payment_service.approve_proof(world.db, world.seller, proof.id)
    with pytest.raises(InvalidTransition):
        payment_service.reject_proof(world.db, world.seller, proof.id, "重複")


def test_customer_cannot_review_proof(world):
    proof = _submit(world, world.accepted())
    with pytest.raises(PermissionDenied):
        payment_service.approve_proof(world.db, world.an, proof.id)


def test_proof_visible_only_to_owner_and_seller(world):
    proof = _submit(world, world.accepted())
    assert payment_service.get_proof(world.db, world.an, proof.id)
    assert payment_service.get_proof(world.db, world.seller, proof.id)
    with pytest.raises(PermissionDenied):
        payment_service.get_proof(world.db, world.ming, proof.id)


def test_balance_only_after_store_arrival(world):
    order = world.deposit_paid()
    with pytest.raises(InvalidTransition, match="取貨"):
        payment_service.record_balance(world.db, world.seller, order.id)
    order_service.update_logistics(world.db, world.seller, order.id, LogisticsStatus.AT_STORE)
    record = payment_service.record_balance(world.db, world.seller, order.id)
    assert record.amount_twd == 533
    with pytest.raises(InvalidTransition, match="登記過"):
        payment_service.record_balance(world.db, world.seller, order.id)
    order = order_service.load_order(world.db, order.id)
    assert order.status == OrderStatus.PROCESSING  # 付清了，但還沒取貨，不算完成
    assert order.payment_status == PaymentStatus.PAID


def test_payment_info_comes_from_settings(world):
    # C10：付款資訊只來自設定，不讓 AI 自己編
    info = payment_service.get_payment_info(world.db)
    assert info.account_number == "000-00000-00000"
    assert "賣貨便" in info.balance_instructions
