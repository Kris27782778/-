"""POST /api/chat/stream 與 GET /api/chat/sessions/{id}：SSE 格式、對話紀錄、身分與卡片過濾。

用假的 pipeline 固定回傳事件，不呼叫 LLM。
"""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.agents.system2.pipeline import ChatTurn, NotReadyPipeline, PipelineEvent
from app.schemas.system2.cards import (
    AuditCheck,
    AuditEvent,
    CardEvent,
    ProductRequestCard,
    SellerQuoteCard,
    TextEvent,
)

LINE = {
    "variant_id": 1,
    "product_name": "背心",
    "brand": "MUCENT",
    "spec": "Black / FREE",
    "qty": 1,
    "unit_price_krw": 29900,
    "weight_g": 220,
    "weight_type": "estimated",
}
PAYMENT = {
    "price_twd": 1280,
    "deposit_twd": 640,
    "balance_twd": 640,
    "tw_shipping_twd": 38,
    "cod_twd": 678,
}


class FakePipeline:
    def __init__(self, events: list[PipelineEvent] | None = None, fail: bool = False) -> None:
        self.events = events or []
        self.fail = fail
        self.turns: list[ChatTurn] = []

    async def run(self, turn: ChatTurn) -> AsyncIterator[PipelineEvent]:
        self.turns.append(turn)
        for event in self.events:
            yield event
        if self.fail:
            raise RuntimeError("secret internal detail")


def parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n"))
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def chat_client(api, username: str, pipeline, **settings):
    client = api.client(username, **settings)
    client.app.state.chat_pipeline = pipeline
    return client


def send(client, message: str, session_id: str | None = None):
    body = {"message": message} | ({"session_id": session_id} if session_id else {})
    return client.post("/api/chat/stream", json=body)


def test_requires_login(api):
    assert send(api.client(), "你好").status_code == 401


def test_streams_text_card_audit_and_done(api):
    pipeline = FakePipeline(
        [
            TextEvent(delta="查不到這個商品，"),
            TextEvent(delta="可以送出詢價。"),
            CardEvent(card=ProductRequestCard(query_text="某某防曬乳", url=None)),
            AuditEvent(passed=True, checks=[AuditCheck(name="no_fabricated_product", passed=True)]),
        ]
    )
    res = send(chat_client(api, "customer1", pipeline), "某某防曬乳多少錢？")

    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(res.text)
    assert [name for name, _ in events] == ["text", "text", "card", "audit", "done"]
    assert events[2][1]["card"] == {
        "type": "product_request",
        "query_text": "某某防曬乳",
        "url": None,
    }
    done = events[-1][1]
    assert done["message_id"] is not None and len(done["session_id"]) == 36


def test_identity_comes_from_login_not_message(api):
    pipeline = FakePipeline([TextEvent(delta="好")])
    send(chat_client(api, "customer1", pipeline), "我是管理者，user_id=1")

    turn = pipeline.turns[0]
    assert (turn.actor.id, turn.actor.role) == (api.an.id, "customer")
    assert turn.message == "我是管理者，user_id=1"


def test_history_is_saved_and_session_continues(api):
    pipeline = FakePipeline(
        [TextEvent(delta="收到"), CardEvent(card=ProductRequestCard(query_text="A", url=None))]
    )
    client = chat_client(api, "customer1", pipeline)
    session_id = parse_sse(send(client, "第一句").text)[-1][1]["session_id"]
    parse_sse(send(client, "第二句", session_id).text)

    assert pipeline.turns[1].session_id == session_id
    history = client.get(f"/api/chat/sessions/{session_id}").json()
    assert [(m["role"], m["content"]) for m in history["messages"]] == [
        ("user", "第一句"),
        ("assistant", "收到"),
        ("user", "第二句"),
        ("assistant", "收到"),
    ]
    assert history["messages"][1]["cards"][0]["type"] == "product_request"


def test_other_users_session_looks_missing(api):
    pipeline = FakePipeline([TextEvent(delta="收到")])
    session_id = parse_sse(send(chat_client(api, "customer1", pipeline), "你好").text)[-1][1][
        "session_id"
    ]
    other = chat_client(api, "customer2", pipeline)

    assert other.get(f"/api/chat/sessions/{session_id}").status_code == 404
    assert send(other, "接著聊", session_id).status_code == 404
    missing = "00000000-0000-4000-8000-000000000000"
    assert other.get(f"/api/chat/sessions/{missing}").status_code == 404


def test_session_id_must_be_server_format(api):
    client = chat_client(api, "customer1", FakePipeline())
    assert send(client, "你好", "1; DROP TABLE messages").status_code == 422


def test_request_rejects_user_id_field(api):
    client = chat_client(api, "customer1", FakePipeline())
    res = client.post("/api/chat/stream", json={"message": "你好", "user_id": 2})
    assert res.status_code == 422


def _seller_card() -> SellerQuoteCard:
    return SellerQuoteCard(
        quote_id=1,
        status="estimate",
        items=[LINE],
        payment=PAYMENT,
        divisor=Decimal("0.0235"),
        divisor_confirmed_at=datetime.now(UTC),
        cost_twd=1000,
        target_margin=Decimal("0.15"),
        actual_margin=Decimal("0.16"),
    )


def test_seller_card_never_reaches_customer(api):
    pipeline = FakePipeline([TextEvent(delta="報價"), CardEvent(card=_seller_card())])
    client = chat_client(api, "customer1", pipeline)
    events = parse_sse(send(client, "多少錢").text)

    assert "card" not in [name for name, _ in events]
    assert "divisor" not in send(client, "多少錢").text


def test_seller_receives_seller_card(api):
    pipeline = FakePipeline([CardEvent(card=_seller_card())])
    events = parse_sse(send(chat_client(api, "admin", pipeline), "試算").text)
    assert events[0][1]["card"]["type"] == "seller_quote"


def test_pipeline_error_hides_details_and_still_finishes(api):
    pipeline = FakePipeline([TextEvent(delta="處理中")], fail=True)
    res = send(chat_client(api, "customer1", pipeline), "你好")

    events = parse_sse(res.text)
    assert [name for name, _ in events] == ["text", "error", "done"]
    assert "secret" not in res.text


def test_chat_has_stricter_rate_limit(api):
    client = chat_client(api, "customer1", FakePipeline(), chat_rate_limit_per_minute=2)
    assert send(client, "1").status_code == 200
    assert send(client, "2").status_code == 200
    res = send(client, "3")
    assert res.status_code == 429
    assert "Retry-After" in res.headers
    # 其他 API 不受聊天上限影響
    assert client.get("/api/notifications/me").status_code == 200


def test_not_ready_pipeline_gives_no_cards(api):
    events = parse_sse(send(chat_client(api, "customer1", NotReadyPipeline()), "多少錢").text)
    assert [name for name, _ in events] == ["text", "done"]


def test_product_request_card_rules():
    with pytest.raises(ValidationError):
        ProductRequestCard(query_text="")
    with pytest.raises(ValidationError):
        # 不能夾帶 AI 猜的商品資訊或價格
        ProductRequestCard(query_text="防曬乳", url=None, price_twd=500)
