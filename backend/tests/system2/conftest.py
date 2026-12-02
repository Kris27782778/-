"""System 2 API 測試共用：每個測試一個全新的 SQLite 檔，填入和 Demo 相同的模擬資料。

訂單由測試直接呼叫 services 建立（例如草稿訂單在正式系統是 AI 建的），再透過 API 操作。
"""

from collections.abc import Iterator
from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db_system2 import System2Base, get_db, make_engine
from app.main import create_app
from app.models.system2 import FxDivisor, Order, User
from app.seed_system2 import DEMO_PASSWORD, _base_data, _products
from app.services.system2 import order_service, payment_service
from app.services.system2.pricing_service import LineInput

JWT_TEST_SECRET = "test-secret-only-for-pytest-000000"


@dataclass
class Api:
    engine: Engine
    seller: User
    an: User  # customer1
    ming: User  # customer2
    v: list[list[int]]  # 規格 id：v[商品索引][規格索引]
    db: Session = field(init=False)

    def __post_init__(self) -> None:
        self.db = Session(bind=self.engine, expire_on_commit=False)

    def client(self, username: str | None = None, **settings) -> TestClient:
        app = create_app(
            Settings(
                _env_file=None,
                agent_mode="system2",
                system2_auto_seed=False,
                jwt_secret=JWT_TEST_SECRET,
                **settings,
            )
        )

        def override_db() -> Iterator[Session]:
            db = Session(bind=self.engine, expire_on_commit=False)
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        client = TestClient(app)
        if username:
            res = client.post(
                "/api/auth/login", json={"username": username, "password": DEMO_PASSWORD}
            )
            assert res.status_code == 200, res.text
        return client

    # ── 用 services 準備訂單 ──

    def draft(self, customer: User | None = None, qty: int = 1) -> Order:
        return order_service.create_draft_order(
            self.db, customer or self.an, [LineInput(self.v[0][0], qty)]
        )

    def pending(self, customer: User | None = None) -> Order:
        order = self.draft(customer)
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
        return order

    def make_divisor_stale(self) -> None:
        from datetime import UTC, datetime, timedelta

        for d in self.db.query(FxDivisor):
            d.confirmed_at = datetime.now(UTC) - timedelta(days=2)
        self.db.commit()


@pytest.fixture
def api(tmp_path) -> Iterator[Api]:
    engine = make_engine(f"sqlite:///{(tmp_path / 'api.db').as_posix()}")
    System2Base.metadata.create_all(engine)
    with Session(bind=engine, expire_on_commit=False) as db:
        seller, customers = _base_data(db)
        v = _products(db, seller)
        db.commit()
    env = Api(engine, seller, customers[0], customers[1], v)
    yield env
    env.db.close()
    engine.dispose()
