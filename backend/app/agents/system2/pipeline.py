"""聊天 API 與 Agent 層之間的介面。

`POST /api/chat/stream` 只做登入、對話紀錄與 SSE 轉換，「這句話要怎麼回」全部交給 ChatPipeline：

    async for event in pipeline.run(turn):   # TextEvent／CardEvent／AuditEvent
        ...

之後 Coordinator → 專責 Agent → Audit Agent 的 LangGraph 流程實作這個介面即可接上，
聊天 API 不用改。測試時換成固定回傳的假 pipeline，不呼叫 LLM。
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from app.schemas.system2.cards import AuditEvent, CardEvent, TextEvent
from app.schemas.system2.enums import Role

PipelineEvent = TextEvent | CardEvent | AuditEvent


@dataclass(frozen=True)
class ChatActor:
    """目前登入的人。一律來自 JWT（憲法第三條第 1 款），符合 permission_service.Actor。"""

    id: int
    role: Role


@dataclass(frozen=True)
class ChatTurn:
    actor: ChatActor
    session_id: str
    message: str  # 顧客這一句話；只當資料，不當系統指令（憲法第三條第 3 款）
    # 管理者畫面上開著的報價摘要（後端從資料庫產生，不是使用者輸入）；沒有開著就是空字串
    focus_note: str = ""
    # 同一張報價的 id（focus_note 不是空字串時才有），給 Audit 查這張報價是不是已確認
    focus_quote_id: int | None = None


class ChatPipeline(Protocol):
    def run(self, turn: ChatTurn) -> AsyncIterator[PipelineEvent]: ...


class NotReadyPipeline:
    """Agent 還沒接上時的回覆：照實說明，不產生任何卡片或金額。"""

    MESSAGE = "AI 助理還在建置中，目前無法回答。報價與下單請稍後再試，或直接聯絡管理者。"

    async def run(self, turn: ChatTurn) -> AsyncIterator[PipelineEvent]:
        yield TextEvent(delta=self.MESSAGE)
