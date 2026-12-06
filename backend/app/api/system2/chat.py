"""聊天：`POST /api/chat/stream`（SSE）與 `GET /api/chat/sessions/{id}`。

這裡只做四件事，「怎麼回答」交給 Agent 層（app/agents/system2/pipeline.py）：
1. 身分：user_id 與角色從登入資訊取得，交給 Agent；請求內容裡沒有（憲法第三條第 1 款）。
2. 對話紀錄：顧客的話與回覆（含卡片）存進 messages，對話的擁有者記在 session_state。
3. 卡片過濾：只給管理者的卡片（seller_quote）不會送給顧客，即使 Agent 產生了也一樣（C5）。
4. 轉成 SSE：text、card、audit、error、done（格式在 schemas/system2/cards.py）。

聊天會呼叫 LLM，所以另有較嚴格的速率限制（CHAT_RATE_LIMIT_PER_MINUTE）。
"""

import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.system2.context_manager import card_summary
from app.agents.system2.pipeline import ChatActor, ChatPipeline, ChatTurn
from app.api.system2.deps import AppSettings, CurrentUser, DbSession
from app.api.system2.middleware import RateLimited
from app.models.system2 import Message, SessionState, User
from app.schemas.system2.cards import (
    SELLER_ONLY_CARD_TYPES,
    CardEvent,
    DoneEvent,
    ErrorEvent,
    to_sse,
)
from app.schemas.system2.domain import ChatMessageOut, ChatSessionOut, ChatStreamRequest
from app.schemas.system2.enums import MessageRole, Role
from app.services.system2 import admin_quote_service, cart_service
from app.services.system2.errors import BusinessError, NotFound

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    # 讓 nginx 等反向代理不要整包緩衝，文字才會即時出現
    "X-Accel-Buffering": "no",
}


def _own_session(db: Session, user_id: int, session_id: str) -> SessionState:
    """別人的對話與不存在的對話回覆相同，不透露這段對話是否存在。"""
    state = db.get(SessionState, session_id)
    if state is None or state.user_id != user_id:
        raise NotFound("找不到這段對話")
    return state


def _focus_note(db: Session, user: User, quote_id: int | None) -> str:
    """管理者畫面上開著的報價，轉成一行摘要交給 AI。顧客送的、找不到的報價都不採用。"""
    if quote_id is None or Role(user.role) != Role.SELLER:
        return ""
    try:
        quote = admin_quote_service.get_quote(db, user, quote_id)
    except BusinessError:
        return ""
    return card_summary(admin_quote_service.build_card(quote).model_dump(mode="json"))


def _pipeline(request: Request) -> ChatPipeline:
    return request.app.state.chat_pipeline


@router.post("/stream")
async def chat_stream(
    body: ChatStreamRequest,
    request: Request,
    user: CurrentUser,
    db: DbSession,
    settings: AppSettings,
) -> StreamingResponse:
    wait = request.app.state.rate_limiter.hit(
        f"chat:user:{user.id}", settings.chat_rate_limit_per_minute
    )
    if wait is not None:
        raise RateLimited("對話太頻繁，請稍後再試", retry_after=wait)

    if body.session_id is None:
        # 新對話沿用顧客目前的購物車（和商品牆共用，cart_service）
        session_id = cart_service.new_session(db, user.id).session_id
    else:
        session_id = _own_session(db, user.id, body.session_id).session_id
    db.add(
        Message(
            session_id=session_id,
            user_id=user.id,
            role=MessageRole.USER,
            content=body.message,
            cards=[],
        )
    )
    db.commit()

    focus_note = _focus_note(db, user, body.focus_quote_id)
    turn = ChatTurn(
        actor=ChatActor(id=user.id, role=Role(user.role)),
        session_id=session_id,
        message=body.message,
        focus_note=focus_note,
        focus_quote_id=body.focus_quote_id if focus_note else None,
    )
    pipeline = _pipeline(request)

    async def events() -> AsyncIterator[str]:
        text_parts: list[str] = []
        cards: list[dict] = []
        audit: dict | None = None
        try:
            async for event in pipeline.run(turn):
                if isinstance(event, CardEvent):
                    if event.card.type in SELLER_ONLY_CARD_TYPES and turn.actor.role != Role.SELLER:
                        logger.warning("擋下要送給顧客的管理者卡片：%s", event.card.type)
                        continue
                    cards.append(event.card.model_dump(mode="json"))
                elif event.event == "text":
                    text_parts.append(event.delta)
                elif event.event == "audit":
                    audit = event.model_dump(mode="json", exclude={"event"})
                yield to_sse(event)
        except Exception:
            # 內部錯誤細節只進後端紀錄，不送給使用者
            logger.exception("聊天處理失敗 session=%s", session_id)
            yield to_sse(ErrorEvent(message="系統暫時無法回覆，請稍後再試。"))

        reply = Message(
            session_id=session_id,
            user_id=user.id,
            role=MessageRole.ASSISTANT,
            content="".join(text_parts),
            cards=cards,
            audit=audit,
        )
        db.add(reply)
        db.commit()
        yield to_sse(DoneEvent(session_id=session_id, message_id=reply.id))

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/sessions/{session_id}", response_model=ChatSessionOut)
def get_session(session_id: str, user: CurrentUser, db: DbSession) -> ChatSessionOut:
    """本人的對話紀錄，依時間排序。"""
    _own_session(db, user.id, session_id)
    messages = db.scalars(
        select(Message).where(Message.session_id == session_id).order_by(Message.id)
    ).all()
    return ChatSessionOut(
        session_id=session_id,
        messages=[ChatMessageOut.model_validate(m) for m in messages],
    )
