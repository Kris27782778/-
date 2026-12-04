"""System 2 的 Agent 流程（LangGraph）：Coordinator 判斷意圖 → 分派給專責 Agent。

    load_context → coordinator ─┬→ quote ─┐
                                ├→ order ─┤
                                ├→ query ─┼→ END
                                ├→ rules ─┤
                                └→ other ─┘

（Audit Agent 會接在專責 Agent 與 END 之間，見工作包 D 第 4 步。）

Coordinator 不拿任何工具，只用結構化輸出決定交給誰；每個 Agent 只拿到自己需要的上下文：
規則 Agent 拿不到對話紀錄裡的訂單資料，下單 Agent 另外拿到 session_state 的購物車。

AgentPipeline 實作 ChatPipeline，接在 `POST /api/chat/stream` 後面。回覆要等完整產生後才分段
送出（Audit Agent 要先檢查），所以 text 事件是把完整回覆切成小段，前端看起來仍是逐段出現。
"""

import logging
from collections.abc import AsyncIterator
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.agents.system2.context_manager import ContextManager, SessionFactory
from app.agents.system2.llm_gateway import LLMGateway, LLMRole, StructuredOutputError
from app.agents.system2.pipeline import ChatTurn, PipelineEvent
from app.agents.system2.specialists import AgentRun, SpecialistRunner, load_prompt
from app.core.config import Settings
from app.mcp_client import AgentName, McpToolbox
from app.schemas.system2.cards import CardEvent, TextEvent

logger = logging.getLogger(__name__)

Intent = Literal["quote", "order", "query", "rules", "other"]

OTHER_REPLY = (
    "您好！我是 Cherry Pick.ver 的代購小幫手，可以幫您查 Olive Young、MUSINSA 商品的報價、"
    "整理要下單的品項、查訂單進度，或說明代購規則。請問想找什麼商品呢？"
)
TEXT_CHUNK_CHARS = 12
# 只有這幾種 Agent 需要對話紀錄；規則 Agent 只看這一句話，避免把訂單資料帶進去
HISTORY_FOR: dict[Intent, int] = {"quote": 6, "order": 8, "query": 6, "rules": 0}


class Route(BaseModel):
    """Coordinator 的結構化輸出。"""

    intent: Intent
    reason: str = Field(default="", max_length=300)


class TurnState(TypedDict, total=False):
    turn: ChatTurn
    history: list[dict[str, str]]
    route: Route
    run: AgentRun


def build_graph(
    gateway: LLMGateway, runner: SpecialistRunner, context: ContextManager
):  # -> CompiledStateGraph
    async def load_context(state: TurnState) -> TurnState:
        turn = state["turn"]
        return {"history": context.history(turn.session_id, current_message=turn.message)}

    async def coordinator(state: TurnState) -> TurnState:
        turn = state["turn"]
        messages = [
            {"role": "system", "content": load_prompt("coordinator")},
            *state["history"][-4:],
            {"role": "user", "content": turn.message},
        ]
        try:
            route, _ = await gateway.complete_structured(LLMRole.COORDINATOR, messages, Route)
        except StructuredOutputError:
            # 判斷不出來就交給查詢 Agent：它只有唯讀工具，最安全
            logger.warning("Coordinator 輸出格式錯誤，改交給查詢 Agent")
            route = Route(intent="query", reason="分派失敗，預設查詢")
        logger.info("session=%s intent=%s", turn.session_id, route.intent)
        return {"route": route}

    def specialist(agent: AgentName, intent: Intent):
        async def node(state: TurnState) -> TurnState:
            limit = HISTORY_FOR[intent]
            history = state["history"][-limit:] if limit else []
            return {"run": await runner.run(agent, state["turn"], history)}

        return node

    async def other(_state: TurnState) -> TurnState:
        return {"run": AgentRun(AgentName.QUERY, text=OTHER_REPLY)}

    graph = StateGraph(TurnState)
    graph.add_node("load_context", load_context)
    graph.add_node("coordinator", coordinator)
    graph.add_node("quote", specialist(AgentName.QUOTE, "quote"))
    graph.add_node("order", specialist(AgentName.ORDER, "order"))
    graph.add_node("query", specialist(AgentName.QUERY, "query"))
    graph.add_node("rules", specialist(AgentName.RULES, "rules"))
    graph.add_node("other", other)
    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "coordinator")
    graph.add_conditional_edges(
        "coordinator",
        lambda state: state["route"].intent,
        {name: name for name in ("quote", "order", "query", "rules", "other")},
    )
    for name in ("quote", "order", "query", "rules", "other"):
        graph.add_edge(name, END)
    return graph.compile()


def chunk_text(text: str, size: int = TEXT_CHUNK_CHARS) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


class AgentPipeline:
    """ChatPipeline 的正式版：Coordinator → 專責 Agent。"""

    def __init__(
        self,
        gateway: LLMGateway,
        toolbox: McpToolbox,
        context: ContextManager,
        max_tool_rounds: int = 6,
    ) -> None:
        self._graph = build_graph(
            gateway, SpecialistRunner(gateway, toolbox, context, max_tool_rounds), context
        )

    @classmethod
    def from_settings(cls, settings: Settings, session_factory: SessionFactory) -> "AgentPipeline":
        return cls(
            LLMGateway(settings),
            McpToolbox(settings),
            ContextManager(session_factory, settings.agent_history_messages),
            settings.agent_max_tool_rounds,
        )

    async def process(self, turn: ChatTurn) -> TurnState:
        return await self._graph.ainvoke({"turn": turn})

    async def run(self, turn: ChatTurn) -> AsyncIterator[PipelineEvent]:
        state = await self.process(turn)
        run = state["run"]
        for piece in chunk_text(run.text):
            yield TextEvent(delta=piece)
        for card in run.cards:
            yield CardEvent(card=card)
