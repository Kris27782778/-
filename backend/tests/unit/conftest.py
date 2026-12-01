"""System 2 商業規則的單元測試共用資料：每個測試一個全新的 SQLite 檔。

基本資料（設定、備用重量表、除數）與商品直接用 seed_system2 的函式建立，
和 Demo 的資料一致；訂單由各測試自己建立。
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.db_system2 import System2Base, make_engine
from app.models.system2 import FxDivisor, Order, User
from app.seed_system2 import _base_data, _products
from app.services.system2 import order_service, payment_service
from app.services.system2.pricing_service import LineInput


@dataclass
class World:
    db: Session
    seller: User
    an: User  # customer1
    ming: User  # customer2
    mei: User  # customer3
    v: list[list[int]]  # 規格 id：v[商品索引][規格索引]

    # 商品索引（同 app/seed.py）：0 MUCENT 背心、1 MUCENT 外套、2 rom&nd 唇釉、3 Kérastase
    def vest(self, qty: int = 1) -> list[LineInput]:
        return [LineInput(self.v[0][0], qty)]

    def draft(self, customer: User | None = None, lines: list[LineInput] | None = None) -> Order:
        return order_service.create_draft_order(self.db, customer or self.an, lines or self.vest())

    def pending(self, customer: User | None = None, lines: list[LineInput] | None = None) -> Order:
        order = self.draft(customer, lines)
        return order_service.confirm_order(self.db, customer or self.an, order.id)

    def accepted(self, customer: User | None = None) -> Order:
        order = self.pending(customer)
        return order_service.accept_order(self.db, self.seller, order.id)

    def deposit_paid(self, customer: User | None = None) -> Order:
        customer = customer or self.an
        order = self.accepted(customer)
        proof = payment_service.submit_proof(
            self.db,
            customer,
            order.id,
            amount_twd=order.deposit_twd,
            account_last5="12345",
            file_path="x.png",
        )
        payment_service.approve_proof(self.db, self.seller, proof.id)
        return order_service.load_order(self.db, order.id)

    def make_divisor_stale(self) -> None:
        """把所有除數的確認時間改成兩天前，模擬「今天還沒確認除數」。"""
        for d in self.db.query(FxDivisor):
            d.confirmed_at = datetime.now(UTC) - timedelta(days=2)
        self.db.commit()


@pytest.fixture
def world(tmp_path) -> World:
    engine = make_engine(f"sqlite:///{(tmp_path / 'unit.db').as_posix()}")
    System2Base.metadata.create_all(engine)
    db = Session(bind=engine, expire_on_commit=False)
    seller, customers = _base_data(db)
    v = _products(db, seller)
    yield World(db, seller, *customers, v)
    db.close()
    engine.dispose()
