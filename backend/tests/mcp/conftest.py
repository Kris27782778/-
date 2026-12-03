"""MCP Server 測試共用：每個測試一個全新的 SQLite 檔，填入和 Demo 相同的模擬資料。

MCP Server 在同一個行程裡連線（mcp.client.Client 直接接 MCPServer 物件），
不用開 port；正式環境是 streamable HTTP，工具的程式完全相同。
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from mcp.client import Client
from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.mcp_auth import ACTOR_META_KEY, mint_actor_token
from app.db_system2 import System2Base, make_engine
from app.mcp_client import McpToolbox
from app.models.system2 import Order, User
from app.seed_system2 import _base_data, _products
from app.services.system2 import order_service, payment_service
from app.services.system2.pricing_service import LineInput
from mcp_servers import (
    fx_server,
    order_server,
    pricing_server,
    product_server,
    rules_rag_server,
    verify_server,
)
from mcp_servers.common import ToolDeps
from tests.mcp.rules_fakes import fake_rules_index

MCP_TEST_SECRET = "mcp-test-secret-only-for-pytest-0000"

BUILDERS = {
    "product": product_server.build_server,
    "pricing": pricing_server.build_server,
    "fx": fx_server.build_server,
    "order": order_server.build_server,
    # CI 沒有 embedding 模型檔：用假的 embedding，關鍵字檢索是真的
    "rules": lambda deps: rules_rag_server.build_server(deps, index=fake_rules_index()),
    "verify": verify_server.build_server,
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@dataclass
class McpEnv:
    engine: Engine
    seller: User
    an: User  # customer1
    ming: User  # customer2
    v: list[list[int]]  # 規格 id：v[商品索引][規格索引]（0 背心、1 外套、2 唇釉、3 卡詩）
    db: Session = field(init=False)
    settings: Settings = field(init=False)

    def __post_init__(self) -> None:
        self.db = Session(bind=self.engine, expire_on_commit=False)
        self.settings = Settings(_env_file=None, mcp_internal_secret=MCP_TEST_SECRET)

    def deps(self) -> ToolDeps:
        return ToolDeps(
            session_factory=lambda: Session(bind=self.engine, expire_on_commit=False),
            secret=MCP_TEST_SECRET,
        )

    def server(self, name: str) -> MCPServer:
        return BUILDERS[name](self.deps())

    def toolbox(self) -> McpToolbox:
        return McpToolbox(self.settings, servers={n: b(self.deps()) for n, b in BUILDERS.items()})

    # ── 用 services 準備訂單（和 tests/system2/conftest.py 相同） ──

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

    def token(self, user: User, session_id: str | None = None) -> str:
        return mint_actor_token(user.id, MCP_TEST_SECRET, 300, session_id)

    async def call(
        self,
        server: str,
        tool: str,
        arguments: dict[str, Any] | None = None,
        *,
        as_user: User | None = None,
        token: str | None = None,
    ) -> CallToolResult:
        """直接呼叫工具（不經過白名單），用來測試 Server 本身。"""
        if token is None and as_user is not None:
            token = self.token(as_user)
        meta = {ACTOR_META_KEY: token} if token else None
        async with Client(self.server(server)) as client:
            return await client.call_tool(tool, arguments or {}, meta=meta)


def data(result: CallToolResult) -> dict[str, Any]:
    assert not result.is_error, text(result)
    assert isinstance(result.structured_content, dict)
    return result.structured_content


def text(result: CallToolResult) -> str:
    return "\n".join(getattr(block, "text", "") for block in result.content)


def error(result: CallToolResult) -> str:
    assert result.is_error, f"預期失敗，實際成功：{result.structured_content}"
    return text(result)


@pytest.fixture
def env(tmp_path) -> Iterator[McpEnv]:
    engine = make_engine(f"sqlite:///{(tmp_path / 'mcp.db').as_posix()}")
    System2Base.metadata.create_all(engine)
    with Session(bind=engine, expire_on_commit=False) as db:
        seller, customers = _base_data(db)
        v = _products(db, seller)
        db.commit()
    e = McpEnv(engine, seller, customers[0], customers[1], v)
    yield e
    e.db.close()
    engine.dispose()
