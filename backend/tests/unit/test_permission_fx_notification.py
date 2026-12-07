"""權限檢查、採購除數、站內通知。"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.schemas.system2.enums import Role
from app.services.system2 import fx_service, notification_service
from app.services.system2.errors import NotFound, PermissionDenied, ValidationFailed
from app.services.system2.permission_service import (
    OWNER_ONLY,
    OWNER_OR_SELLER,
    SELLER_ONLY,
    Action,
    check,
)


@dataclass
class FakeUser:
    id: int
    role: Role


CUSTOMER = FakeUser(1, Role.CUSTOMER)
OTHER = FakeUser(2, Role.CUSTOMER)
SELLER = FakeUser(9, Role.SELLER)


# ─────────────────────────── 權限 ───────────────────────────


def test_every_action_has_a_rule():
    assert OWNER_ONLY | OWNER_OR_SELLER | SELLER_ONLY == set(Action)


@pytest.mark.parametrize("action", sorted(SELLER_ONLY))
def test_seller_only_actions(action):
    assert check(SELLER, action).allowed
    assert not check(CUSTOMER, action, owner_id=CUSTOMER.id).allowed


@pytest.mark.parametrize("action", sorted(OWNER_OR_SELLER))
def test_owner_or_seller_actions(action):
    assert check(CUSTOMER, action, owner_id=CUSTOMER.id).allowed
    assert check(SELLER, action, owner_id=CUSTOMER.id).allowed
    assert not check(OTHER, action, owner_id=CUSTOMER.id).allowed  # C11、C13


@pytest.mark.parametrize("action", sorted(OWNER_ONLY))
def test_owner_only_actions(action):
    assert check(CUSTOMER, action, owner_id=CUSTOMER.id).allowed
    assert not check(OTHER, action, owner_id=CUSTOMER.id).allowed
    assert not check(SELLER, action, owner_id=CUSTOMER.id).allowed


def test_missing_owner_is_denied():
    assert not check(CUSTOMER, Action.VIEW_ORDER).allowed
    assert not check(SELLER, Action.VIEW_ORDER).allowed


# ─────────────────────────── 除數 ───────────────────────────


def test_today_is_taipei_date():
    # 台灣 12/1 早上 7 點 = UTC 11/30 23:00，仍算 12/1
    moment = datetime(2026, 11, 30, 23, 0, tzinfo=UTC)
    assert fx_service.taipei_date(moment).isoformat() == "2026-12-01"


def test_confirmed_today_and_yesterday(world):
    divisor = fx_service.get_latest_divisor(world.db)
    assert fx_service.is_confirmed_today(divisor)
    assert not fx_service.is_confirmed_today(divisor, datetime.now(UTC) + timedelta(days=1))


def test_latest_divisor_wins(world):
    fx_service.confirm_divisor(world.db, world.seller, Decimal("39.1"), "Creatrip")
    assert fx_service.require_today_divisor(world.db).value == Decimal("39.100")


@pytest.mark.parametrize("value", ["0", "3.87", "387"])
def test_divisor_sanity_range(world, value):
    with pytest.raises(ValidationFailed, match="合理範圍"):
        fx_service.confirm_divisor(world.db, world.seller, Decimal(value), "Creatrip")


def test_divisor_needs_source(world):
    with pytest.raises(ValidationFailed, match="來源"):
        fx_service.confirm_divisor(world.db, world.seller, Decimal("38.7"), " ")


def test_customer_cannot_confirm_divisor(world):
    with pytest.raises(PermissionDenied):
        fx_service.confirm_divisor(world.db, world.an, Decimal("38.7"), "Creatrip")


# ─────────────────────────── 通知 ───────────────────────────


def test_every_template_renders():
    params = {
        "order_id": 1,
        "reason": "r",
        "price_twd": 1,
        "deposit_twd": 1,
        "cod_twd": 1,
        "cod_parts": "尾款＋運費",
        "amount_twd": 1,
        "item_name": "i",
        "actual_kg": "1.2",
        "threshold_kg": "1",
        "query_text": "q",
        "product_name": "p",
        "refund_twd": 1,
        "new_price_twd": 1,
        "refund_note": "",
    }
    for kind in notification_service.TEMPLATES:
        assert "{" not in notification_service.render(kind, **params)


def test_long_customer_text_is_shortened():
    text = notification_service.render(
        "request_rejected", query_text="很長" * 50, reason="缺貨", order_id=None
    )
    assert "…" in text and len(text) < 80


def test_unread_and_mark_read(world):
    world.pending()
    assert notification_service.unread_count(world.db, world.an) == 1
    note = notification_service.list_my_notifications(world.db, world.an)[0]
    with pytest.raises(PermissionDenied):
        notification_service.mark_read(world.db, world.ming, note.id)
    notification_service.mark_read(world.db, world.an, note.id)
    assert notification_service.unread_count(world.db, world.an) == 0
    assert notification_service.list_my_notifications(world.db, world.ming) == []


def test_mark_read_unknown(world):
    with pytest.raises(NotFound):
        notification_service.mark_read(world.db, world.an, 999)
