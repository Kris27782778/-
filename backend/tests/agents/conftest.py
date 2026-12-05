"""Agent 測試共用：假的 LLM（照劇本回覆）＋同一行程內的真 MCP Server 與資料庫。

LLM 的回覆是寫好的劇本，所以測的是「Agent 流程與防線」：工具白名單、身分、
卡片只從工具結果來、購物車存在 session_state，而不是模型聰不聰明。
"""

import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.agents.system2.audit import AuditAgent, AuditLLMMode
from app.agents.system2.context_manager import ContextManager
from app.agents.system2.graph import AgentPipeline
from app.agents.system2.llm_gateway import LLMGateway
from app.agents.system2.pipeline import ChatActor, ChatTurn
from app.core.config import Settings
from app.models.system2 import Message, SessionState, User
from app.schemas.system2.enums import MessageRole, Role
from tests.mcp.conftest import McpEnv, anyio_backend, env  # noqa: F401  （pytest fixture）


def reply(content: str = "", *calls: tuple[str, Any]) -> Any:
    """一則 LLM 回覆。calls 是 (工具名稱, 參數)；參數是字串時原樣當成 JSON 文字。"""
    tool_calls = [
        SimpleNamespace(
            id=f"call_{i}",
            function=SimpleNamespace(
                name=name, arguments=args if isinstance(args, str) else json.dumps(args)
            ),
        )
        for i, (name, args) in enumerate(calls)
    ]
    message = SimpleNamespace(content=content, tool_calls=tool_calls or None)
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def route(intent: str) -> Any:
    return reply(json.dumps({"intent": intent, "reason": "測試"}))


class ScriptedLLM:
    """依序回傳劇本裡的回覆，並記下每次收到的請求。"""

    def __init__(self) -> None:
        self.script: list[Any] = []
        self.requests: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=self)

    async def create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        assert self.script, "LLM 劇本用完了"
        return self.script.pop(0)


class AgentEnv:
    """audit_mode 為 None 時不接 Audit Agent（只測專責 Agent 本身）。"""

    def __init__(self, mcp: McpEnv, audit_mode: AuditLLMMode | None = None) -> None:
        self.mcp = mcp
        self.llm = ScriptedLLM()
        settings = Settings(
            _env_file=None,
            atp_api_key="test",
            groq_api_key="",
            gemini_api_key="",
            mcp_internal_secret=mcp.settings.mcp_internal_secret,
        )
        gateway = LLMGateway(settings, client_factory=lambda *_: self.llm)
        self.context = ContextManager(self.session, history_messages=8)
        toolbox = mcp.toolbox()
        self.audit = (
            AuditAgent(gateway, toolbox, self.context, self.session, audit_mode)
            if audit_mode
            else None
        )
        self.pipeline = AgentPipeline(gateway, toolbox, self.context, 3, self.audit)

    def session(self) -> Session:
        return Session(bind=self.mcp.engine, expire_on_commit=False)

    def start(self, user: User) -> str:
        """模擬聊天 API：建立對話狀態。"""
        session_id = str(uuid.uuid4())
        with self.session() as db:
            db.add(SessionState(session_id=session_id, user_id=user.id, cart=[]))
            db.commit()
        return session_id

    def turn(self, user: User, message: str, session_id: str) -> ChatTurn:
        """模擬聊天 API：先存顧客的話，再交給 pipeline。"""
        with self.session() as db:
            db.add(
                Message(
                    session_id=session_id,
                    user_id=user.id,
                    role=MessageRole.USER,
                    content=message,
                    cards=[],
                )
            )
            db.commit()
        return ChatTurn(ChatActor(user.id, Role(user.role)), session_id, message)

    def save_reply(self, user: User, session_id: str, text: str, cards: list[Any]) -> None:
        with self.session() as db:
            db.add(
                Message(
                    session_id=session_id,
                    user_id=user.id,
                    role=MessageRole.ASSISTANT,
                    content=text,
                    cards=[c.model_dump(mode="json") for c in cards],
                )
            )
            db.commit()

    def state(self, session_id: str) -> SessionState:
        with self.session() as db:
            return db.get(SessionState, session_id)


@pytest.fixture
def agents(env: McpEnv) -> AgentEnv:  # noqa: F811
    return AgentEnv(env)


@pytest.fixture
def audited(env: McpEnv) -> AgentEnv:  # noqa: F811
    """接上 Audit Agent，但不叫 AI 檢查（測試要 AI 檢查時自己設 audit_mode）。"""
    return AgentEnv(env, audit_mode="never")
