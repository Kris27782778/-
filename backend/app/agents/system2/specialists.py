"""專責 Agent：報價、下單、查詢、規則。

每個 Agent 是同一個「LLM ↔ 工具」迴圈，差別只在 prompt、可用的工具與本機工具：

- MCP 工具一律經過 McpToolbox（工具白名單、身分由後端簽發，憲法第三條第 1、2 款）。
- 本機工具（LocalTool）是後端自己的動作，LLM 只能「要求」，內容由程式決定：
  - set_cart（下單）：把購物車寫進 session_state，再由後端依購物車建立草稿與確認卡（C14）。
    LLM 看不到 create_draft_order，沒辦法繞過購物車直接建草稿。
  - extract_page_text（管理）：整理管理者貼上的商品頁文字，逐欄核對出處（page_text.py）。
  - offer_product_request（查詢、報價、下單）：顯示詢價卡，內容是顧客原話與標準網址，
    不是 LLM 寫的（C2）。
- 卡片只從工具結果取出（card、seller_card、orders[].card），LLM 寫的文字裡的數字不會變成卡片
  （憲法第四條第 3 款）。
- 管理 Agent 寫入管理者報價（admin_quote_create／update）前，先檢查參數裡的價格、重量、除數、
  運費、毛利率都出自管理者的訊息或讀到的資料（grounding.py），沒有出處就不呼叫（C2）。
"""

import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from app.agents.system2 import grounding
from app.agents.system2.context_manager import CartLine, ContextManager
from app.agents.system2.llm_gateway import (
    LLMCall,
    LLMGateway,
    LLMResponse,
    LLMRole,
    ToolCall,
    tool_definitions,
)
from app.agents.system2.page_text import PageTextExtractor
from app.agents.system2.pipeline import ChatTurn
from app.mcp_client import ADMIN_WRITE_TOOLS, AgentName, McpToolbox, ToolNotAllowed, ToolSpec
from app.schemas.system2.cards import (
    AdminQuoteCard,
    Card,
    ProductRequestCard,
    QuoteCard,
    card_adapter,
)
from app.services.system2 import url_service
from app.services.system2.errors import BusinessError

logger = logging.getLogger(__name__)

PROMPT_DIR = Path(__file__).resolve().parents[1] / "prompts" / "system2"
TOOL_RESULT_MAX_CHARS = 6000
EMPTY_REPLY_NUDGE = (
    "（系統提醒：你還沒有回覆顧客。請依照步驟把工作完成，需要時繼續呼叫工具，最後用文字回覆顧客。）"
)
EMPTY_REPLY_FALLBACK = "抱歉，我這次沒有整理好回覆，請再說一次您的需求。"
_URL = re.compile(r"https?://[^\s<>\"'，。、]+")


def load_prompt(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


def focus_messages(turn: ChatTurn) -> list[dict[str, str]]:
    """管理者畫面上開著的報價（後端從資料庫產生的摘要）。不論分給哪個 Agent 都要知道。"""
    if not turn.focus_note:
        return []
    return [
        {
            "role": "system",
            "content": (
                f"管理者畫面上開著的報價：{turn.focus_note}\n"
                "管理者說「這張」「目前這張」或沒指定哪一張報價時，就是指這張，"
                "查詢或修改都用上面這個 quote_id，即使對話紀錄裡最近提到的是別張；"
                "管理者明確說了報價編號就照編號。"
            ),
        }
    ]


# ─────────────────────────── 執行紀錄 ───────────────────────────


@dataclass
class ToolTrace:
    """一次工具呼叫，給 Audit Agent 與驗證日誌用。"""

    name: str
    arguments: dict[str, Any]
    ok: bool
    result: dict[str, Any] = field(default_factory=dict)
    error: str = ""


@dataclass
class AgentRun:
    agent: AgentName
    text: str = ""
    cards: list[Card] = field(default_factory=list)
    tools: list[ToolTrace] = field(default_factory=list)
    llm_calls: list[LLMCall] = field(default_factory=list)
    # 這一輪的工具呼叫與結果（OpenAI 訊息格式），重做時接著用，不必重查
    transcript: list[dict[str, Any]] = field(default_factory=list)

    def add_card(self, card: Card) -> None:
        if isinstance(card, AdminQuoteCard):
            # 同一張管理者報價先讀後改時只留最新的卡片，避免畫面出現過期的金額
            self.cards = [
                c
                for c in self.cards
                if not (isinstance(c, AdminQuoteCard) and c.quote_id == card.quote_id)
            ]
        key = card.model_dump_json()
        if all(c.model_dump_json() != key for c in self.cards):
            self.cards.append(card)
        if isinstance(card, QuoteCard):
            self.cards = tidy_quote_cards(self.cards)


def _quote_lines(card: QuoteCard) -> frozenset[tuple[int, int]]:
    return frozenset((i.variant_id, i.qty) for i in card.items)


def tidy_quote_cards(cards: list[Card]) -> list[Card]:
    """同一輪的顧客報價卡只留需要的：顧客問「各個顏色多少錢」時，模型常常每色各算一次、
    又把全部加在一起算一次，畫面就出現好幾張重複的卡片。

    - 品項與數量完全相同的報價只留最後一張（重算過就以最新的為準）。
    - 合計卡的每個品項都已經有自己的單項卡時，拿掉合計卡（顧客問的是各規格的價格）。
    其他卡片照原本順序。金額一律來自工具結果，這裡只決定顯示哪幾張。
    """
    quotes = [c for c in cards if isinstance(c, QuoteCard)]
    last = {_quote_lines(c): c for c in quotes}
    singles = {line for key in last if len(key) == 1 for line in key}
    keep = {id(c) for key, c in last.items() if len(key) == 1 or not key <= singles}
    return [c for c in cards if not isinstance(c, QuoteCard) or id(c) in keep]


@dataclass(frozen=True)
class Retry:
    """Audit Agent 退回重做：上一版的結果、沒通過的原因、上一版的卡片能不能沿用。"""

    previous: AgentRun
    feedback: str
    keep_cards: bool = True


@dataclass
class RunContext:
    """一輪對話裡 Agent 與本機工具共用的資料。"""

    turn: ChatTurn
    toolbox: McpToolbox
    context: ContextManager
    run: AgentRun
    gateway: LLMGateway | None = None  # extract_page_text 要用


# ─────────────────────────── 本機工具 ───────────────────────────

LocalHandler = Callable[[dict[str, Any], RunContext], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class LocalTool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: LocalHandler

    def definition(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class _CartItem(BaseModel):
    variant_id: int = Field(ge=1)
    qty: int = Field(ge=1, le=99)


class _CartArgs(BaseModel):
    items: list[_CartItem] = Field(min_length=1, max_length=20)


async def _set_cart(args: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    try:
        parsed = _CartArgs.model_validate(args)
    except ValidationError as exc:
        return {"error": f"購物車格式不對：{exc.errors()[0]['msg']}"}
    merged: dict[int, int] = {}
    for item in parsed.items:
        merged[item.variant_id] = merged.get(item.variant_id, 0) + item.qty
    lines = [CartLine(v, q) for v, q in merged.items()]

    # 草稿與確認卡由後端依購物車產生；create_draft_order 會再檢查規格存在、價格已確認
    result = await ctx.toolbox.call_tool(
        AgentName.ORDER,
        "create_draft_order",
        {"items": [{"variant_id": line.variant_id, "qty": line.qty} for line in lines]},
        actor=ctx.turn.actor,
        session_id=ctx.turn.session_id,
    )
    trace = ToolTrace("create_draft_order", {"items": [line.__dict__ for line in lines]}, result.ok)
    ctx.run.tools.append(trace)
    if not result.ok:
        trace.error = result.error
        return {"error": result.error}
    trace.result = result.data
    ctx.context.set_cart(ctx.turn.session_id, lines)
    card = _card_or_none(result.data.get("card"))
    if card is not None:
        # 同一輪改了兩次購物車時，只留最新的確認卡
        ctx.run.cards = [c for c in ctx.run.cards if c.type != "order_confirm"]
        ctx.run.add_card(card)
        ctx.context.set_draft(ctx.turn.session_id, card.draft_order_id)  # type: ignore[union-attr]
    return {
        "ok": True,
        "message": "購物車已更新，系統已顯示確認卡；顧客按「確認下單」後才會送出訂單",
        "draft": result.data,
    }


SET_CART = LocalTool(
    name="set_cart",
    description=(
        "設定顧客完整的購物車（每次列出全部品項，不是只列新增的），系統會依購物車建立草稿並顯示"
        "確認卡。variant_id 必須來自 check_variant 的結果。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "properties": {
                        "variant_id": {"type": "integer", "minimum": 1},
                        "qty": {"type": "integer", "minimum": 1, "maximum": 99},
                    },
                    "required": ["variant_id", "qty"],
                },
            }
        },
        "required": ["items"],
    },
    handler=_set_cart,
)


async def _offer_product_request(_args: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    message = ctx.turn.message
    url = _URL.search(message)
    # 網址欄用程式算出的標準網址（去掉追蹤參數）；顧客原話照舊放在 query_text
    clean_url = url_service.canonical_or_original(url.group(0))[:500] if url else None
    card = ProductRequestCard(query_text=message.strip()[:500], url=clean_url)
    ctx.run.add_card(card)
    ctx.run.tools.append(ToolTrace("offer_product_request", {}, True, card.model_dump()))
    return {"ok": True, "message": "已顯示詢價卡，請顧客按「送出詢價」"}


OFFER_PRODUCT_REQUEST = LocalTool(
    name="offer_product_request",
    description=(
        "資料庫查不到顧客要的商品時呼叫，系統會顯示詢價卡（內容是顧客原本的說法與網址），"
        "讓顧客把需求送給管理者建檔。不需要參數。"
    ),
    parameters={"type": "object", "properties": {}},
    handler=_offer_product_request,
)


async def _extract_page_text(_args: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    """管理者在聊天貼上商品頁文字：和新增商品表單用同一套整理與逐欄核對（page_text.py）。

    整理的是管理者這一句話本身，LLM 不能傳別的文字進來。
    """
    trace = ToolTrace("extract_page_text", {}, False)
    ctx.run.tools.append(trace)
    if ctx.gateway is None:
        trace.error = "沒有 LLM"
        return {"error": "AI 整理暫時無法使用，請管理者直接說出商品資料"}
    try:
        result = await PageTextExtractor(ctx.gateway).extract(ctx.turn.message)
    except BusinessError as exc:
        trace.error = exc.message
        return {"error": exc.message}
    trace.ok, trace.result = True, result.as_tool_result()
    return trace.result


EXTRACT_PAGE_TEXT = LocalTool(
    name="extract_page_text",
    description=(
        "管理者貼上一段從商品頁複製的文字時呼叫。系統把這則訊息整理成品牌、名稱、價格、規格、"
        "境內運費、重量，每個值都核對過在原文找得到；rejected 是原文找不到、不能用的值。"
        "不需要參數。"
    ),
    parameters={"type": "object", "properties": {}},
    handler=_extract_page_text,
)


# ─────────────────────────── Agent 定義 ───────────────────────────


@dataclass(frozen=True)
class AgentSpec:
    name: AgentName
    prompt: str  # prompts/system2/ 裡的檔名
    local_tools: tuple[LocalTool, ...] = ()
    hidden_tools: frozenset[str] = frozenset()  # 白名單裡有、但不交給 LLM 的工具
    # 工具定義裡拿掉、LLM 填了也會丟掉的參數（工具名稱 → 參數名稱）
    hidden_params: dict[str, frozenset[str]] = field(default_factory=dict)
    # 呼叫前要檢查數字出處的寫入工具（grounding.py）
    grounded_tools: frozenset[str] = frozenset()

    def system_prompt(self, ctx: RunContext) -> str:
        text = load_prompt(self.prompt).replace("{common}", load_prompt("_common"))
        if "{cart}" in text:
            text = text.replace("{cart}", ctx.context.describe_cart(ctx.turn.session_id))
        return text


SPECS: dict[AgentName, AgentSpec] = {
    # 指定毛利率試算只給管理 Agent；報價 Agent 看不到 margin，顧客說「用 15% 毛利率」
    # 也不會被帶進工具（C1）。pricing-mcp 收到顧客的 margin 仍會以權限擋下。
    # 詢價卡：顧客貼了沒建檔的網址又問價格或要買，會分到報價、下單 Agent，也要能直接給卡片
    AgentName.QUOTE: AgentSpec(
        AgentName.QUOTE,
        "quote",
        local_tools=(OFFER_PRODUCT_REQUEST,),
        hidden_params={"calculate_quote": frozenset({"margin"})},
    ),
    AgentName.ORDER: AgentSpec(
        AgentName.ORDER,
        "order",
        local_tools=(SET_CART, OFFER_PRODUCT_REQUEST),
        hidden_tools=frozenset({"create_draft_order"}),
    ),
    AgentName.QUERY: AgentSpec(AgentName.QUERY, "query", local_tools=(OFFER_PRODUCT_REQUEST,)),
    AgentName.RULES: AgentSpec(AgentName.RULES, "rules"),
    # 只有管理者登入時才會分派到；McpToolbox 也會再擋一次（SELLER_ONLY_AGENTS）
    AgentName.ADMIN: AgentSpec(
        AgentName.ADMIN,
        "admin",
        local_tools=(EXTRACT_PAGE_TEXT,),
        grounded_tools=ADMIN_WRITE_TOOLS,
    ),
}


# ─────────────────────────── 工具迴圈 ───────────────────────────


def _card_or_none(raw: Any) -> Card | None:
    if not isinstance(raw, dict):
        return None
    try:
        return card_adapter.validate_python(raw)
    except ValidationError:
        logger.warning("工具回傳的卡片格式不對，略過：%s", raw.get("type"))
        return None


def cards_in(data: dict[str, Any]) -> list[Card]:
    """從工具結果取出卡片：card、seller_card，以及 orders[].card。"""
    raws: list[Any] = [data.get("card"), data.get("seller_card")]
    for order in data.get("orders") or []:
        if isinstance(order, dict):
            raws.append(order.get("card"))
    return [card for card in (_card_or_none(r) for r in raws) if card is not None]


def _without_params(spec: ToolSpec, hidden: frozenset[str]) -> ToolSpec:
    """複製一份工具定義，拿掉 hidden 裡的參數（properties 與 required 都拿掉）。"""
    schema = dict(spec.input_schema)
    schema["properties"] = {
        k: v for k, v in (schema.get("properties") or {}).items() if k not in hidden
    }
    if "required" in schema:
        schema["required"] = [k for k in schema["required"] if k not in hidden]
    return ToolSpec(spec.name, spec.description, schema)


def _tool_message(call: ToolCall, payload: dict[str, Any]) -> dict[str, Any]:
    content = json.dumps(payload, ensure_ascii=False, default=str)
    if len(content) > TOOL_RESULT_MAX_CHARS:
        content = content[:TOOL_RESULT_MAX_CHARS] + "…（內容太長，已截斷）"
    return {"role": "tool", "tool_call_id": call.id, "content": content}


def admin_evidence(ctx: RunContext) -> grounding.Evidence:
    """管理者說過的話（這一輪與最近幾輪）＋這一輪已經讀到的工具結果。"""
    history = ctx.context.history(ctx.turn.session_id, ctx.turn.message)
    messages = [ctx.turn.message, *(m["content"] for m in history if m["role"] == "user")]
    results = [(t.name, t.result) for t in ctx.run.tools if t.ok and t.result]
    return grounding.build_evidence(messages, results)


class SpecialistRunner:
    def __init__(
        self,
        gateway: LLMGateway,
        toolbox: McpToolbox,
        context: ContextManager,
        max_tool_rounds: int = 6,
    ) -> None:
        self._gateway = gateway
        self._toolbox = toolbox
        self._context = context
        self._max_tool_rounds = max_tool_rounds
        self._tool_specs: dict[AgentName, list[ToolSpec]] = {}

    async def _mcp_tools(self, agent: AgentName) -> list[ToolSpec]:
        if agent not in self._tool_specs:  # 工具定義不會變，第一次查完就快取
            self._tool_specs[agent] = await self._toolbox.list_tools(agent)
        return self._tool_specs[agent]

    async def _call(self, call: ToolCall, spec: AgentSpec, ctx: RunContext) -> dict[str, Any]:
        local = {t.name: t for t in spec.local_tools}
        if not call.arguments_valid:
            ctx.run.tools.append(ToolTrace(call.name, {}, False, error="參數不是正確的 JSON"))
            return {"error": "參數不是正確的 JSON 物件，請重新呼叫"}
        if call.name in local:
            return await local[call.name].handler(call.arguments, ctx)
        if call.name in spec.hidden_tools:
            ctx.run.tools.append(ToolTrace(call.name, call.arguments, False, error="不能使用"))
            return {"error": f"不能使用工具 {call.name}"}

        hidden = spec.hidden_params.get(call.name, frozenset())
        arguments = {k: v for k, v in call.arguments.items() if k not in hidden}
        missing = (
            grounding.ungrounded(arguments, admin_evidence(ctx))
            if call.name in spec.grounded_tools
            else []
        )
        trace = ToolTrace(call.name, arguments, False)
        ctx.run.tools.append(trace)
        if missing:
            trace.error = "數字沒有出處：" + "、".join(missing)
            return {
                "error": "[ungrounded_input] 這些數字不是管理者說過的："
                + "、".join(missing)
                + "。不要自己補數字；沒說的欄位不要填，或請管理者提供。"
            }
        try:
            result = await self._toolbox.call_tool(
                spec.name,
                call.name,
                arguments,
                actor=ctx.turn.actor,
                session_id=ctx.turn.session_id,
            )
        except ToolNotAllowed:
            trace.error = "不在白名單"
            return {"error": f"不能使用工具 {call.name}"}
        except Exception:  # MCP Server 沒啟動、連線中斷
            logger.exception("呼叫工具 %s 失敗", call.name)
            trace.error = "工具暫時無法使用"
            return {"error": "工具暫時無法使用，請稍後再試"}
        if not result.ok:
            trace.error = result.error
            return {"error": result.error}
        trace.ok, trace.result = True, result.data
        for card in cards_in(result.data):
            ctx.run.add_card(card)
        return result.data

    async def run(
        self,
        agent: AgentName,
        turn: ChatTurn,
        history: list[dict[str, str]],
        retry: Retry | None = None,
    ) -> AgentRun:
        """retry：Audit Agent 退回重做。上一版查過的工具結果照樣給模型看，卡片沒問題就沿用。"""
        spec = SPECS[agent]
        run = AgentRun(agent)
        if retry is not None:
            run.tools = list(retry.previous.tools)
            run.transcript = list(retry.previous.transcript)
            if retry.keep_cards:
                run.cards = list(retry.previous.cards)
        ctx = RunContext(turn, self._toolbox, self._context, run, self._gateway)
        tools = [
            *tool_definitions(
                _without_params(t, spec.hidden_params.get(t.name, frozenset()))
                for t in await self._mcp_tools(agent)
                if t.name not in spec.hidden_tools
            ),
            *(t.definition() for t in spec.local_tools),
        ]
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": spec.system_prompt(ctx)},
            *history,
            # 放在對話紀錄之後、這句話之前：小模型比較會照最近的資訊，不會被紀錄裡的舊報價帶走
            *focus_messages(turn),
            {"role": "user", "content": turn.message},
        ]
        if retry is not None:
            messages += [
                *run.transcript,
                {"role": "assistant", "content": retry.previous.text or "（空白）"},
                {"role": "system", "content": retry.feedback},
            ]
        response: LLMResponse | None = None
        empty_retries = 1
        round_no = 0
        while True:
            last_round = round_no >= self._max_tool_rounds
            # 最後一輪不准再呼叫工具，逼模型用已有的工具結果回答
            response = await self._gateway.complete(
                LLMRole.AGENT, messages, tools=tools, tool_choice="none" if last_round else "auto"
            )
            ctx.run.llm_calls.extend(response.attempts)
            if response.tool_calls and not last_round:
                exchange = [response.assistant_message()]
                for call in response.tool_calls:
                    exchange.append(_tool_message(call, await self._call(call, spec, ctx)))
                messages += exchange
                run.transcript += exchange
                round_no += 1
                continue
            if not response.content.strip() and empty_retries:
                # 模型偶爾查到一半就回空白（沒有文字也沒有工具呼叫），提醒它把事情做完
                empty_retries -= 1
                messages.append({"role": "user", "content": EMPTY_REPLY_NUDGE})
                continue
            break
        ctx.run.text = response.content.strip() or EMPTY_REPLY_FALLBACK
        return ctx.run
