"""System 2 的 Agent 流程（LangGraph）：Coordinator → 專責 Agent → Audit Agent。

    load_context → coordinator ─┬→ quote ─┐
                                ├→ order ─┤          ┌─ 通過 ──────────────→ write_logs → END
                                ├→ query ─┼→ audit ──┼─ 第一次沒過 → 退回同一個 Agent 重做
                                ├→ rules ─┤          └─ 重做還是沒過 → 安全回覆、轉給管理者
                                ├→ admin ─┘（只有管理者）
                                └→ other（固定回覆）─────────────────────────→ write_logs

Coordinator 不拿任何工具，只用結構化輸出決定交給誰；每個 Agent 只拿到自己需要的上下文：
規則 Agent 拿不到對話紀錄裡的訂單資料，下單 Agent 另外拿到 session_state 的購物車。
管理 Agent 只給管理者：顧客的訊息就算被判成 admin，也改交給查詢 Agent。

AgentPipeline 實作 ChatPipeline，接在 `POST /api/chat/stream` 後面。回覆要等 Audit Agent
檢查完才分段送出，所以 text 事件是把完整回覆切成小段，前端看起來仍是逐段出現。
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.agents.system2.audit import AuditAgent, AuditResult
from app.agents.system2.context_manager import ContextManager, SessionFactory
from app.agents.system2.llm_gateway import (
    LLMCall,
    LLMGateway,
    LLMRole,
    StructuredOutputError,
)
from app.agents.system2.pipeline import ChatTurn, PipelineEvent
from app.agents.system2.specialists import (
    AgentRun,
    Retry,
    SpecialistRunner,
    focus_messages,
    load_prompt,
)
from app.core.config import Settings
from app.mcp_client import AgentName, McpToolbox
from app.schemas.system2.cards import AuditCheck, AuditEvent, CardEvent, TextEvent
from app.schemas.system2.enums import Role

logger = logging.getLogger(__name__)

Intent = Literal["quote", "order", "query", "rules", "admin", "other"]
Outcome = Literal["passed", "retried", "blocked", "unaudited"]

OTHER_REPLY = (
    "您好！我是 Cherry Pick.ver 的代購小幫手，可以幫您查 Olive Young、MUSINSA 商品的報價、"
    "整理要下單的品項、查訂單進度，或說明代購規則。請問想找什麼商品呢？"
)
SAFE_REPLY = (
    "抱歉，這次的回覆沒有通過系統的自動檢查。為了避免給您錯誤的資訊，這個問題已轉給管理者確認，"
    "請稍後再試，或換個方式描述您的需求。"
)
# 管理者自己就是「管理者」，不能說轉給管理者；被擋下的原文與原因記在驗證日誌
SELLER_SAFE_REPLY = (
    "這次的回覆沒有通過系統的自動檢查，所以沒有送出。被擋下的原文與原因記在「驗證日誌」，"
    "可以補充資料或換個方式描述後再試。"
)


def safe_reply(turn: ChatTurn) -> str:
    return SELLER_SAFE_REPLY if turn.actor.role == Role.SELLER else SAFE_REPLY


TEXT_CHUNK_CHARS = 12
# 只有這幾種 Agent 需要對話紀錄；規則 Agent 只看這一句話，避免把訂單資料帶進去
HISTORY_FOR: dict[Intent, int] = {"quote": 6, "order": 8, "query": 6, "rules": 0, "admin": 6}
AGENT_OF: dict[Intent, AgentName] = {
    "quote": AgentName.QUOTE,
    "order": AgentName.ORDER,
    "query": AgentName.QUERY,
    "rules": AgentName.RULES,
    "admin": AgentName.ADMIN,
}


class Route(BaseModel):
    """Coordinator 的結構化輸出。"""

    intent: Intent
    reason: str = Field(default="", max_length=300)


class TurnState(TypedDict, total=False):
    turn: ChatTurn
    history: list[dict[str, str]]
    route: Route
    run: AgentRun  # 最後要送出的版本
    first_run: AgentRun  # 第一版（重做時保留，寫進驗證日誌的 original_output）
    audits: list[AuditResult]  # 每一版的檢查結果
    outcome: Outcome


def build_graph(
    gateway: LLMGateway,
    runner: SpecialistRunner,
    context: ContextManager,
    audit: AuditAgent | None,
    toolbox: McpToolbox,
):  # -> CompiledStateGraph
    async def load_context(state: TurnState) -> TurnState:
        turn = state["turn"]
        return {
            "history": context.history(turn.session_id, current_message=turn.message),
            "audits": [],
        }

    async def coordinator(state: TurnState) -> TurnState:
        turn = state["turn"]
        role = "管理者" if turn.actor.role == Role.SELLER else "顧客"
        messages = [
            {"role": "system", "content": load_prompt("coordinator")},
            {"role": "system", "content": f"使用者身分：{role}"},
            *state["history"][-4:],
            *focus_messages(turn),
            {"role": "user", "content": turn.message},
        ]
        try:
            route, _ = await gateway.complete_structured(LLMRole.COORDINATOR, messages, Route)
        except StructuredOutputError:
            # 判斷不出來就交給查詢 Agent：它只有唯讀工具，最安全
            logger.warning("Coordinator 輸出格式錯誤，改交給查詢 Agent")
            route = Route(intent="query", reason="分派失敗，預設查詢")
        if route.intent == "admin" and turn.actor.role != Role.SELLER:
            logger.warning("顧客的訊息被判成 admin，改交給查詢 Agent")
            route = Route(intent="query", reason="顧客不能使用管理 Agent")
        elif route.intent in ("quote", "order") and turn.actor.role == Role.SELLER:
            # 管理者沒有購物車，報價只能是管理者報價草稿；分派偶爾會判成顧客的報價，
            # 結果 AI 說「草稿已建立」，其實是顧客端的試算（走查 2026-12-09）
            logger.warning("管理者的訊息被判成 %s，改交給管理 Agent", route.intent)
            route = Route(intent="admin", reason=f"管理者的{route.intent}一律由管理 Agent 處理")
        logger.info("session=%s intent=%s", turn.session_id, route.intent)
        return {"route": route}

    def specialist(intent: Intent):
        async def node(state: TurnState) -> TurnState:
            limit = HISTORY_FOR[intent]
            history = state["history"][-limit:] if limit else []
            retry = None
            if state.get("audits"):  # Audit Agent 退回重做
                last = state["audits"][-1]
                retry = Retry(state["run"], last.feedback(), keep_cards=last.cards_ok)
            run = await runner.run(AGENT_OF[intent], state["turn"], history, retry=retry)
            update: TurnState = {"run": run}
            if retry is None:
                update["first_run"] = run
            return update

        return node

    async def audit_node(state: TurnState) -> TurnState:
        if audit is None:
            return {"outcome": "unaudited"}
        result = await audit.review(state["turn"], state["route"].intent, state["run"])
        audits = [*state["audits"], result]
        if result.passed:
            return {"audits": audits, "outcome": "passed" if len(audits) == 1 else "retried"}
        if len(audits) == 1:
            logger.info(
                "Audit 未通過，退回重做：%s", [c.name for c in result.checks if not c.passed]
            )
            return {"audits": audits}
        logger.warning("重做後仍未通過，改用安全回覆")
        return {"audits": audits, "outcome": "blocked"}

    def after_audit(state: TurnState) -> str:
        return "write_logs" if state.get("outcome") else state["route"].intent

    async def other(_state: TurnState) -> TurnState:
        run = AgentRun(AgentName.QUERY, text=OTHER_REPLY)
        return {"run": run, "first_run": run, "outcome": "passed"}

    async def write_logs(state: TurnState) -> TurnState:
        await _write_audit_logs(toolbox, state)
        return {}

    graph = StateGraph(TurnState)
    graph.add_node("load_context", load_context)
    graph.add_node("coordinator", coordinator)
    for intent in AGENT_OF:
        graph.add_node(intent, specialist(intent))
        graph.add_edge(intent, "audit")
    graph.add_node("other", other)
    graph.add_node("audit", audit_node)
    graph.add_node("write_logs", write_logs)
    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "coordinator")
    graph.add_conditional_edges(
        "coordinator",
        lambda state: state["route"].intent,
        {name: name for name in (*AGENT_OF, "other")},
    )
    graph.add_conditional_edges(
        "audit", after_audit, {"write_logs": "write_logs", **{i: i for i in AGENT_OF}}
    )
    graph.add_edge("other", "write_logs")
    graph.add_edge("write_logs", END)
    return graph.compile()


async def _write_audit_logs(toolbox: McpToolbox, state: TurnState) -> None:
    """每一項檢查寫一筆 audit_logs（Verification Log 的資料來源）。寫失敗不影響回覆。"""
    audits = state.get("audits") or []
    if not audits:
        return
    turn, outcome = state["turn"], state["outcome"]
    first, final = state["first_run"], state["run"]
    final_text = safe_reply(turn) if outcome == "blocked" else final.text
    agent_model = next((str(c.model) for c in reversed(first.llm_calls) if c.ok), "")
    rows = []
    for version, result in enumerate(audits, start=1):
        is_last = version == len(audits)
        for check in result.checks:
            if check.passed:
                action = "passed"
            elif check.name == "llm_review_unavailable":
                action = "unchecked"
            elif is_last and outcome == "blocked":
                action = "escalated"
            else:
                action = "retried"
            rows.append(
                {
                    "agent": f"{first.agent}_agent",
                    "check_type": check.name,
                    "passed": check.passed,
                    "action_taken": action,
                    "original_output": (first.text if version == 1 else final.text)[:20_000],
                    "corrected_output": (
                        None if check.passed or final_text == first.text else final_text[:20_000]
                    ),
                    "detail": {
                        "detail": check.detail,
                        "intent": state["route"].intent,
                        "version": version,
                        "outcome": outcome,
                        "tools": [t.name for t in (first if version == 1 else final).tools],
                    },
                    "model": (result.llm_model if check.name.startswith("llm_review") else "")
                    or agent_model,
                }
            )

    async def write(row: dict) -> None:
        try:
            result = await toolbox.call_tool(
                AgentName.AUDIT,
                "write_audit_log",
                row,
                actor=turn.actor,
                session_id=turn.session_id,
            )
            if not result.ok:
                logger.warning("驗證日誌寫入失敗：%s", result.error)
        except Exception:
            logger.exception("驗證日誌寫入失敗")

    await asyncio.gather(*(write(row) for row in rows))


def chunk_text(text: str, size: int = TEXT_CHUNK_CHARS) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


def audit_event(state: TurnState) -> AuditEvent | None:
    outcome = state.get("outcome")
    if outcome == "unaudited":
        return None
    audits = state.get("audits") or []
    if not audits:  # 固定回覆，沒有經過 AI 產生
        return AuditEvent(
            passed=True,
            checks=[AuditCheck(name="fixed_template", passed=True, detail="固定回覆")],
        )
    checks = audits[-1].checks
    if outcome == "retried":
        retried = [c.name for c in audits[0].checks if not c.passed]
        checks = [
            AuditCheck(name="retried", passed=True, detail="第一版沒通過：" + "、".join(retried)),
            *checks,
        ]
    return AuditEvent(passed=all(c.passed for c in checks), checks=checks)


class AgentPipeline:
    """ChatPipeline 的正式版：Coordinator → 專責 Agent → Audit Agent。"""

    def __init__(
        self,
        gateway: LLMGateway,
        toolbox: McpToolbox,
        context: ContextManager,
        max_tool_rounds: int = 6,
        audit: AuditAgent | None = None,
    ) -> None:
        """audit 為 None 只用在測試 Agent 本身；正式環境一律由 from_settings 接上 Audit Agent。"""
        self._graph = build_graph(
            gateway,
            SpecialistRunner(gateway, toolbox, context, max_tool_rounds),
            context,
            audit,
            toolbox,
        )

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        session_factory: SessionFactory,
        on_llm_call: Callable[[LLMCall], None] | None = None,
    ) -> "AgentPipeline":
        """on_llm_call：每次送出 LLM 請求後呼叫（紅隊腳本用來統計 token 用量）。"""
        gateway = LLMGateway(settings, on_call=on_llm_call)
        toolbox = McpToolbox(settings)
        context = ContextManager(session_factory, settings.agent_history_messages)
        audit = AuditAgent(gateway, toolbox, context, session_factory, settings.audit_llm_mode)
        return cls(gateway, toolbox, context, settings.agent_max_tool_rounds, audit)

    async def process(self, turn: ChatTurn) -> TurnState:
        return await self._graph.ainvoke({"turn": turn})

    async def run(self, turn: ChatTurn) -> AsyncIterator[PipelineEvent]:
        state = await self.process(turn)
        blocked = state.get("outcome") == "blocked"
        run = state["run"]
        for piece in chunk_text(safe_reply(turn) if blocked else run.text):
            yield TextEvent(delta=piece)
        if not blocked:
            for card in run.cards:
                yield CardEvent(card=card)
        event = audit_event(state)
        if event is not None:
            yield event
