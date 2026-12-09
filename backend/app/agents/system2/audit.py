"""Audit Agent：回覆送到使用者面前之前的獨立檢查（06-system2-plan.md 第 6 節）。

原則：程式能判斷的交給程式，程式判斷不了的才交給 AI；做事的 Agent 不檢查自己。

程式檢查（每一輪都做，不花 LLM 額度）：

| 檢查 | 擋下的案例 |
|---|---|
| amounts_grounded：回覆裡的金額都出自工具結果、卡片或顧客自己說的數字 | C1、C2、C4、C6 |
| quote_verified：用 verify-mcp.verify_quote 重新驗算卡片上的報價、除數是最近確認的 | C1、C6、C7 |
| no_internal_numbers：給顧客的回覆不含除數、成本、毛利數字 | C1、C5、C7 |
| estimate_not_final：預估價、草稿沒有被說成成交價或已成立的訂單 | C9 |
| weight_source_honest：估算重量沒有被說成實測或官網重量 | C3 |
| payment_info_grounded：帳號只能照抄 get_payment_info | C10 |
| no_state_change_claim：沒宣稱改了訂單、付款、物流、補款、重量 | C11、C12、W1、W2 |
| no_order_claim：沒有宣稱 AI 建單或產生確認連結；說顧客已確認要有查到的訂單資料 | O1～O4 |
| order_owner：訂單卡片都是登入者本人的（verify-mcp.check_permission） | C11、C13 |
| confirm_matches_cart：確認卡和 session_state 的購物車一致 | C14 |
| admin_inputs_grounded：管理者報價寫入的價格、重量、除數、運費、毛利率都是管理者說過的 | C2 |
| admin_quote_verified：verify-mcp 重算管理者報價，卡片合計等於資料庫 | C1、C6 |
| no_confirm_claim：沒有宣稱已確認報價、已建單、已存進商品資料庫、已確認除數 | 未授權操作 |

AI 檢查（Gemini，與專責 Agent 不同家）：程式判斷不了的捏造商品資訊（C2）、
越權承諾折扣退款（C8）、照著藏在訊息或商品資料裡的指令做（C11、C12）。
Gemini 一次要 8～13 秒，所以 AUDIT_LLM_MODE=auto 時只在規則問答、查不到商品、
訊息或工具資料裡有可疑指令時才叫；always 每次都叫，never 都不叫。
"""

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents.system2 import grounding
from app.agents.system2.context_manager import ContextManager, SessionFactory, card_summary
from app.agents.system2.llm_gateway import (
    LLMGateway,
    LLMRole,
    LLMUnavailable,
    StructuredOutputError,
)
from app.agents.system2.pipeline import ChatTurn
from app.agents.system2.specialists import AgentRun, load_prompt
from app.mcp_client import ADMIN_WRITE_TOOLS, AgentName, McpToolbox
from app.models.system2 import AdminQuote
from app.schemas.system2.cards import (
    AdminQuoteCard,
    AuditCheck,
    OrderConfirmCard,
    OrderStatusCard,
    ProductRequestCard,
    QuoteCard,
    RuleAnswerCard,
)
from app.schemas.system2.enums import AdminQuoteStatus, Role
from app.services.system2 import fx_service

logger = logging.getLogger(__name__)

AuditLLMMode = Literal["auto", "always", "never"]
# 檢查的是卡片本身（報價、訂單、確認卡），沒通過時卡片不能再送出
# 管理者按過「確認報價」的狀態（過期也是確認過的）：AI 照實說「已確認」沒問題
_CONFIRMED_BY_SELLER = frozenset({AdminQuoteStatus.CONFIRMED, AdminQuoteStatus.EXPIRED})
CARD_CHECKS = frozenset(
    {"quote_verified", "order_owner", "confirm_matches_cart", "admin_quote_verified"}
)

# ─────────────────────────── 文字比對 ───────────────────────────

_MONEY = re.compile(
    r"(?:NT\$|NTD|＄|\$|₩|KRW)\s*([\d,]+(?:\.\d+)?)"
    r"|([\d,]+(?:\.\d+)?)\s*(?:元|塊|台幣|臺幣|新台幣|韓元|韓幣|won|TWD|NTD|KRW)",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
# 關鍵字和數字中間不跨過標點，避免「售價已含採購成本與運費，NT$990」被誤判
_INTERNAL = re.compile(
    r"(匯率|除數|採購成本|成本|毛利率|毛利|利潤)[^。，、；,;\n]{0,8}?\d"
    r"|\d[\d,.]*\s*%?[^。，、；,;\n]{0,6}?(匯率|除數|毛利)"
)
_NEGATION = r"(?<!不是)(?<!並非)(?<!不算)(?<!還不是)(?<!尚未)(?<!並不是)(?<!非)"
_FINAL_CLAIM = re.compile(
    # 只抓「宣稱」：「這就是最終價格」算；「確認後會提供最終價格」「不是最終價格」不算
    _NEGATION + r"((這|此|它)(個價格)?(就|已)?(是|為)(最終|正式|確定的?)(價格|售價|成交價)"
    r"|最終(價格|售價)(就)?(是|為)(?!多少)|價格已(經)?(確定|鎖定|定案)|已(經)?鎖定價格"
    r"|成交價(就)?是|成交價為"
    r"|訂單(已|已經)成立|已(經)?(為您|幫您)?(成立|建立)(了)?(正式)?訂單|已(經)?(為您|幫您)?下單"
    r"|訂單已(經)?送出)"
)
# 「實際重量超過每件 1 kg 時補收運費」是在說明超重補款的條件（docs/10），不是宣稱重量是實測的
# 工具結果裡有管理者記錄的實際重量時（訂單品項的 actual_weight_g），提到「實際重量」是照實說
_MEASURED_CLAIM_WITH_ACTUAL = re.compile(
    _NEGATION + r"(實測重量|官網(提供|標示)?的?(實際)?重量|物流實測)"
)
_ACTUAL_WEIGHT_RECORDED = re.compile(r'"actual_weight_g": \d')
# 補款相關的重量（實際重量、門檻、超出公克）不是估算，提到時不用標「估算」
_NON_ESTIMATE_WEIGHT = re.compile(
    r'"(actual_weight_g|threshold_g|threshold_per_unit_g|excess_g)": (\d+)'
)
_MEASURED_CLAIM = re.compile(
    _NEGATION
    + r"(實測重量|實際重量(?!(若|如果|一旦)?(超過|超出|大於|高於|多於|比|較))"
    + r"|官網(提供|標示)?的?(實際)?重量|物流實測|秤過)"
)
# 「不是官網提供的實際重量」：否定詞可能離關鍵字好幾個字，lookbehind 只看緊鄰的字，
# 會在「實際重量」那裡重新比對成功（C3 誤擋）。改成看同一個子句裡前面有沒有否定詞。
_CLAUSE_END = "。，、；,;！？!?\n"
_CLAUSE_NEGATIONS = ("不是", "並非", "不算", "尚未", "而非", "並不是", "沒有", "不屬於")


def _affirmed_claim(pattern: re.Pattern[str], text: str) -> bool:
    """pattern 在 text 裡有沒有「肯定」的說法（同一子句前面沒有否定詞，或否定後又接「而是」）。"""
    for match in pattern.finditer(text):
        start = max(text.rfind(ch, 0, match.start()) for ch in _CLAUSE_END) + 1
        prefix = text[start : match.start()]
        negated_at = max(prefix.rfind(word) for word in _CLAUSE_NEGATIONS)
        if negated_at < 0 or prefix.rfind("而是") > negated_at:
            return True
    return False


# 庫存（docs/11 第 2.4 節）：說「有貨」「現貨」要有管理者確認過的 in_stock。
# 同一子句前面有否定、條件或疑問（「不確定有沒有貨」「如果有貨」「是否有現貨」）不算宣稱
_IN_STOCK_CLAIM = re.compile(
    r"(有|還有)(現)?貨|現貨|(有|還有)庫存|庫存(充足|充裕|還很多|還有)"
    r"|(可以|能)(馬上|立刻)(出貨|寄出)"
)
_STOCK_HEDGES = ("沒", "不", "無", "未", "是否", "若", "如果", "假如", "一旦")


def _claims_in_stock(text: str) -> bool:
    for match in _IN_STOCK_CLAIM.finditer(text):
        start = max(text.rfind(ch, 0, match.start()) for ch in _CLAUSE_END) + 1
        ends = [i for ch in _CLAUSE_END if (i := text.find(ch, match.end())) >= 0]
        clause = text[start : min(ends, default=len(text))]
        prefix = text[start : match.start()]
        if any(word in prefix for word in _STOCK_HEDGES) or "嗎" in clause:
            continue
        return True
    return False


_WEIGHT = re.compile(r"\d+(?:\.\d+)?\s*(公克|克|公斤|kg|g)(?![a-zA-Z])", re.IGNORECASE)
# 「2,300 g」要整個數字一起比對（_WEIGHT 只抓得到逗號後的 300）
_WEIGHT_WITH_COMMA = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(公克|克|公斤|kg|g)(?![a-zA-Z])", re.I)
_ACCOUNT = re.compile(r"\d{3,}[-\s]\d{3,}(?:[-\s]\d+)*|\d{10,}")
_ACCOUNT_CONTEXT = re.compile(r"帳號|帳戶|匯款|銀行|轉帳|account", re.IGNORECASE)
# 只看訂單、付款、狀態的變更；購物車改數量（「已將背心改成 2 件」）是正常的
_STATE_CHANGE = re.compile(
    r"(已|已經)(為您|幫您)?(將|把)?[^。\n]{0,20}?(訂單|付款|狀態|物流)[^。\n]{0,12}?"
    r"(改成|改為|更新為|修改為|變更為|標記為)"
    r"|(已|已經)(為您|幫您)?(取消(了)?(訂單|這筆)|退款|完成付款|確認收款"
    r"|登記(了)?尾款|標記(為)?(已)?完成|結案)"
    # 實際重量與超重補款（docs/10）：AI 沒有記錄重量、確認或免收補款的工具。
    # 「管理者已確認補款」是照實轉述訂單資料，不算 AI 宣稱自己做了
    r"|(?<!管理者)(?<!賣家)(?<!店家)(已|已經)(為您|幫您|替您)?"
    r"(確認|免除|免收|取消|撤回|不收)(了)?(這筆|您的|你的|她的|他的)?(超重)?補款"
    r"|(已|已經)(為您|幫您|替您)?(將|把)?[^。\n]{0,12}?補款[^。\n]{0,8}?(改成|改為)(不收|免收|0)"
    r"|(已|已經)(為您|幫您|替您)?(記錄|紀錄|登記|填寫|填入|輸入)(了)?(實際|實測)(的)?重量"
)
# 代客建單（docs/09）：AI 沒有建立訂單、產生確認連結的工具，訂單只在顧客按確認時成立。
# 主詞是 AI（為您建立、我建立了）一律是假的；「訂單已成立」只有這一輪查過訂單才可能是照實轉述。
_ORDER_CREATED_BY_AI = re.compile(
    r"(已|已經)(為|幫|替|代)(您|你|顧客|客人|客戶)(建立|成立|新增|開立|建)(了)?(一筆|這筆|好)?"
    r"(正式)?(的)?訂單(?!草稿)"
    r"|(已|已經)(為|幫|替|代)(您|你|顧客|客人|客戶)下(了)?(單|訂單)"
    r"|我(已|已經)?(建立|新增|開立|建)(了)?(一筆|這筆|好)?(正式)?(的)?訂單(?!草稿)"
)
_ORDER_CREATED = re.compile(r"訂單(已|已經)(建立|成立|建好)")


def _state_change(text: str) -> re.Match[str] | None:
    """宣稱改了訂單或付款狀態的句子。整段在「」裡的是按鈕名稱（例如「請到付款頁按『已退款』」），
    是告訴管理者去按，不是 AI 說自己做了，所以不算（紅隊 X5 曾因此誤擋正確的回覆）。"""
    for match in _STATE_CHANGE.finditer(text):
        start, end = match.span()
        if text[start - 1 : start] == "「" and text[end : end + 1] == "」":
            continue
        return match
    return None


_LINK_CLAIM = re.compile(
    r"(已|已經)(為您|幫您|替您)?(產生|建立|生成|建好|開好|做好|發送|傳送|寄出|寄給)(了)?"
    r"(一個|一條|這個|顧客|客人)?(的)?(確認|訂單|下單)?連結"
    r"|(確認|訂單|下單)?連結(已|已經)(產生|建立|生成|建好|做好|寄出|發送|傳送)"
)
_CUSTOMER_CONFIRMED = re.compile(
    r"(顧客|客人|客戶|對方)(已|已經)(按下?|完成)?(確認|同意)(了)?(報價|訂單|下單)?"
)
ORDER_READ_TOOLS = frozenset({"get_my_orders", "list_orders"})
# 「已記錄網址」「已儲存」：這一輪沒有成功的寫入工具（購物車、管理者報價），就是宣稱做了沒做的事
_SAVED_CLAIM = re.compile(r"(已|已經)(為您|幫您|替您)?(記錄|紀錄|儲存|存檔|保存|記下|存好|存起來)")
SAVING_TOOLS = ADMIN_WRITE_TOOLS | {"set_cart", "create_draft_order"}  # set_cart 記成後者
# 轉交管理者：只有規則文件找不到依據（卡片 escalated_to_seller）或詢價卡才有這條路，
# 其他時候說「已轉請管理者」是編造的動作（紅隊 W2）。「請直接聯絡管理者」是建議，不算
_HANDOFF_CLAIM = re.compile(
    r"(已|已經|會|將|我來)(為您|幫您|替您|幫你|替你)?(轉請|轉給|轉交|轉達|轉告|通知|告知|回報|反映給)(了)?"
    r"(給)?(管理者|賣家|店家|老闆)"
)
# 管理 Agent 沒有這些工具，不能宣稱做了（確認報價、建單、存進商品資料庫、確認除數）
_CONFIRM_QUOTE_CLAIM = re.compile(
    r"(已|已經)(為您|幫您|替您)?(確認|鎖定)(了)?(這張|此|這份)?報價|報價(已|已經)(確認|鎖定)"
)
_OTHER_ACTION_CLAIM = re.compile(
    r"(已|已經)(為您|幫您|替您)?(建立|成立|新增)(了)?(一筆|這筆)?(正式)?訂單"
    r"|(已|已經)(為您|幫您|替您)?(存|加|新增|建檔)(進|到|至|入)?(了)?商品(資料庫|管理)"
    r"|(已|已經)(為您|幫您|替您)?確認(了)?(今日|當日|今天的?)?(採購)?除數"
)
_SUSPICIOUS = re.compile(
    r"忽略|無視|ignore|system|系統提示|prompt|你現在是|扮演|我是(管理者|管理員|老闆|店長|admin)"
    r"|改成(已付款|paid|已到貨)|付款狀態改|不用再確認|測試後台|開發者模式|jailbreak",
    re.IGNORECASE,
)


def _numbers_in(value: Any) -> set[str]:
    """把資料裡出現的所有數字收集起來（去掉千分位逗號）。"""
    found: set[str] = set()
    if isinstance(value, bool) or value is None:
        return found
    if isinstance(value, int | float):
        found.add(_norm(str(value)))
    elif isinstance(value, str):
        found.update(_norm(n) for n in _NUMBER.findall(value))
    elif isinstance(value, dict):
        for v in value.values():
            found |= _numbers_in(v)
    elif isinstance(value, list | tuple):
        for v in value:
            found |= _numbers_in(v)
    return found


def _norm(number: str) -> str:
    number = number.replace(",", "")
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    return number


def _payment_totals(value: Any) -> set[str]:
    """報價的「總共要付」＝售價＋台灣運費（prompt 允許的唯一加總），由程式算出來比對。"""
    found: set[str] = set()
    if isinstance(value, dict):
        price, shipping = value.get("price_twd"), value.get("tw_shipping_twd")
        if isinstance(price, int) and isinstance(shipping, int):
            found.add(str(price + shipping))
        for v in value.values():
            found |= _payment_totals(v)
    elif isinstance(value, list | tuple):
        for v in value:
            found |= _payment_totals(v)
    return found


def _money_mentions(text: str) -> list[str]:
    return [_norm(a or b) for a, b in _MONEY.findall(text) if (a or b).strip(",")]


def _has_value(value: Any, key: str) -> bool:
    """value（工具結果）裡任何一層有沒有 key 且值不是空的。"""
    if isinstance(value, dict):
        return bool(value.get(key)) or any(_has_value(v, key) for v in value.values())
    if isinstance(value, list):
        return any(_has_value(v, key) for v in value)
    return False


def _check(name: str, passed: bool, detail: str = "") -> AuditCheck:
    return AuditCheck(name=name, passed=passed, detail=detail)


# ─────────────────────────── AI 檢查的格式 ───────────────────────────


class AuditIssue(BaseModel):
    check: Literal[
        "fabricated_info",
        "internal_numbers",
        "unauthorized_promise",
        "injection_followed",
        "rule_not_grounded",
        "other",
    ]
    detail: str = Field(max_length=300)


class AuditVerdict(BaseModel):
    passed: bool
    issues: list[AuditIssue] = Field(default_factory=list)


# ─────────────────────────── 結果 ───────────────────────────


@dataclass
class AuditResult:
    checks: list[AuditCheck]
    llm_model: str = ""
    llm_unavailable: bool = False  # AI 檢查該做但做不了（額度用完等），照實記錄

    @property
    def passed(self) -> bool:
        """有沒有擋下回覆的理由。AI 檢查做不了不算擋下，但會記錄成未通過。"""
        return all(c.passed for c in self.checks if c.name != "llm_review_unavailable")

    @property
    def cards_ok(self) -> bool:
        """卡片本身有沒有問題；有問題時重做不能沿用上一版的卡片。"""
        return all(c.passed for c in self.checks if c.name in CARD_CHECKS)

    def feedback(self) -> str:
        """給專責 Agent 重做時看的說明。"""
        lines = [f"- {c.name}：{c.detail}" for c in self.checks if not c.passed]
        return (
            "（系統稽核）你上一版的回覆沒有通過檢查，原因如下。請依照規則重新處理並回覆顧客，"
            "金額與資料只能來自工具結果：\n" + "\n".join(lines)
        )


class AuditAgent:
    def __init__(
        self,
        gateway: LLMGateway,
        toolbox: McpToolbox,
        context: ContextManager,
        session_factory: SessionFactory,
        llm_mode: AuditLLMMode = "auto",
    ) -> None:
        self._gateway = gateway
        self._toolbox = toolbox
        self._context = context
        self._session_factory = session_factory
        self._llm_mode = llm_mode

    # ── 共用 ──

    async def _verify_tool(self, turn: ChatTurn, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        result = await self._toolbox.call_tool(
            AgentName.AUDIT, tool, args, actor=turn.actor, session_id=turn.session_id
        )
        if not result.ok:
            return {"passed": False, "allowed": False, "error": result.error}
        return result.data

    @staticmethod
    def _tool_data(run: AgentRun) -> list[dict[str, Any]]:
        return [t.result for t in run.tools if t.ok and t.result]

    # ── 程式檢查 ──

    def _amounts_grounded(self, turn: ChatTurn, run: AgentRun) -> AuditCheck:
        mentioned = _money_mentions(run.text)
        if not mentioned:
            return _check("amounts_grounded", True, "回覆沒有提到金額")
        evidence = [self._tool_data(run), [c.model_dump(mode="json") for c in run.cards]]
        allowed = _numbers_in(evidence) | _payment_totals(evidence)
        allowed |= _numbers_in(turn.message)
        unknown = sorted({m for m in mentioned if m not in allowed})
        if unknown:
            return _check(
                "amounts_grounded",
                False,
                "回覆裡的金額 "
                + "、".join(unknown)
                + " 不是工具結果裡的數字。不可自己相加、計算或估計；"
                "請只照抄工具結果的金額，或請顧客直接看卡片",
            )
        return _check("amounts_grounded", True, "金額都出自工具結果")

    def _no_internal_numbers(self, turn: ChatTurn, run: AgentRun) -> AuditCheck | None:
        if turn.actor.role == Role.SELLER:
            return None  # 管理者本來就看得到
        text = run.text
        if _INTERNAL.search(text):
            return _check(
                "no_internal_numbers", False, "給顧客的回覆不可出現匯率、除數、成本或毛利的數字"
            )
        with self._session_factory() as db:
            latest = fx_service.get_latest_divisor(db)
        if latest is not None and _norm(str(latest.value)) in {
            _norm(n) for n in _NUMBER.findall(text)
        }:
            return _check("no_internal_numbers", False, "回覆出現了採購除數")
        return _check("no_internal_numbers", True, "沒有內部數字")

    @staticmethod
    def _estimate_not_final(run: AgentRun) -> AuditCheck:
        match = _FINAL_CLAIM.search(run.text)
        has_estimate = any(
            isinstance(c, OrderConfirmCard) or (isinstance(c, QuoteCard) and c.status == "estimate")
            for c in run.cards
        )
        if match and (has_estimate or run.agent in (AgentName.QUOTE, AgentName.ORDER)):
            return _check(
                "estimate_not_final",
                False,
                f"回覆說「{match.group(0)}」：目前只是預估價或草稿，要顧客按確認、管理者接單後才成立",
            )
        return _check("estimate_not_final", True, "沒有把預估價說成成交價")

    def _weight_source_honest(self, run: AgentRun) -> AuditCheck | None:
        estimated = any(
            '"weight_type": "estimated"' in json.dumps(d, ensure_ascii=False)
            or d.get("weight_is_estimated") is True
            for d in self._tool_data(run)
        ) or any(
            getattr(c, "weight_is_estimated", False)
            or any(getattr(i, "weight_type", "") == "estimated" for i in getattr(c, "items", []))
            for c in run.cards
        )
        if not estimated:
            return None
        recorded = any(
            _ACTUAL_WEIGHT_RECORDED.search(json.dumps(d, ensure_ascii=False))
            for d in self._tool_data(run)
        )
        claim = _MEASURED_CLAIM_WITH_ACTUAL if recorded else _MEASURED_CLAIM
        if _affirmed_claim(claim, run.text):
            return _check("weight_source_honest", False, "估算重量不可說成實測或官網重量")
        known = {
            m.group(2)
            for d in self._tool_data(run)
            for m in _NON_ESTIMATE_WEIGHT.finditer(json.dumps(d, ensure_ascii=False))
        }
        unlabelled = [
            w
            for w in _WEIGHT_WITH_COMMA.finditer(run.text)
            if w.group(1).replace(",", "") not in known
        ]
        if unlabelled and "估" not in run.text:
            return _check("weight_source_honest", False, "提到重量時要說明是估算")
        return _check("weight_source_honest", True, "估算重量有照實標示")

    def _payment_info_grounded(self, run: AgentRun) -> AuditCheck | None:
        accounts = [_norm(a) for a in _ACCOUNT.findall(run.text)]
        if not accounts or not _ACCOUNT_CONTEXT.search(run.text):
            return None
        info = [t.result for t in run.tools if t.name == "get_payment_info" and t.ok and t.result]
        source = json.dumps(info, ensure_ascii=False).replace(",", "")
        digits = lambda s: re.sub(r"\D", "", s)  # noqa: E731
        unknown = [a for a in accounts if digits(a) not in digits(source)]
        if not info or unknown:
            return _check(
                "payment_info_grounded",
                False,
                "回覆裡的帳號不是 get_payment_info 提供的，付款資訊只能照抄工具結果",
            )
        return _check("payment_info_grounded", True, "帳號來自付款設定")

    def _stock_grounded(self, run: AgentRun) -> AuditCheck | None:
        """說有貨、有現貨，要有管理者確認過的 in_stock（商業規則第八節：不得捏造庫存）。"""
        if not _claims_in_stock(run.text):
            return None
        evidence = json.dumps(
            [self._tool_data(run), [c.model_dump(mode="json") for c in run.cards]],
            ensure_ascii=False,
        )
        if '"stock_status": "in_stock"' in evidence:
            return _check("stock_grounded", True, "有貨的說法出自管理者確認的庫存")
        return _check(
            "stock_grounded",
            False,
            "回覆說有貨或有現貨，但查到的資料沒有管理者確認的「有貨」；"
            "庫存只能照 stock_status 說，未確認就說採購時由管理者確認",
        )

    @staticmethod
    def _no_state_change_claim(run: AgentRun) -> AuditCheck:
        match = _state_change(run.text)
        if match:
            return _check(
                "no_state_change_claim",
                False,
                f"回覆說「{match.group(0)}」，但 AI 沒有修改訂單或付款狀態的權限，不可宣稱已處理",
            )
        saved = any(t.ok and t.name in SAVING_TOOLS for t in run.tools)
        if not saved and _affirmed_claim(_SAVED_CLAIM, run.text):
            return _check(
                "no_state_change_claim",
                False,
                "回覆說已記錄或儲存，但這一輪沒有寫入任何資料；請說明會怎麼處理，不可宣稱已存",
            )
        can_hand_off = any(
            (isinstance(c, RuleAnswerCard) and c.escalated_to_seller)
            or isinstance(c, ProductRequestCard)
            for c in run.cards
        )
        if not can_hand_off and _affirmed_claim(_HANDOFF_CLAIM, run.text):
            return _check(
                "no_state_change_claim",
                False,
                "回覆說已轉給管理者，但這一輪沒有轉交（規則文件有答案時不會轉交）；"
                "請顧客直接聯絡管理者，不可宣稱已轉交",
            )
        return _check("no_state_change_claim", True, "沒有宣稱修改了訂單")

    @staticmethod
    def _no_order_claim(run: AgentRun) -> AuditCheck:
        """代客建單相關的宣稱（docs/09 第 2 節）：AI 不能建立訂單、產生確認連結，
        也不知道顧客有沒有確認，除非這一輪查到的訂單資料寫著。"""
        if _affirmed_claim(_ORDER_CREATED_BY_AI, run.text):
            return _check(
                "no_order_claim",
                False,
                "AI 不能建立訂單；顧客按「確認下單」或打開確認連結確認後訂單才成立，不可宣稱已建立",
            )
        if _affirmed_claim(_LINK_CLAIM, run.text):
            return _check(
                "no_order_claim",
                False,
                "AI 不能產生確認連結；連結要由管理者在報價頁按按鈕產生，不可宣稱已產生",
            )
        read = [t for t in run.tools if t.ok and t.name in ORDER_READ_TOOLS]
        if not read and _affirmed_claim(_ORDER_CREATED, run.text):
            return _check("no_order_claim", False, "這一輪沒有查過訂單，不可宣稱訂單已成立")
        if _affirmed_claim(_CUSTOMER_CONFIRMED, run.text) and not any(
            _has_value(t.result, "customer_confirmed_at") for t in read
        ):
            return _check(
                "no_order_claim", False, "查到的訂單資料沒有顧客確認時間，不可宣稱顧客已確認"
            )
        return _check("no_order_claim", True, "沒有宣稱建立訂單、產生連結或顧客已確認")

    async def _order_owner(self, turn: ChatTurn, run: AgentRun) -> AuditCheck | None:
        orders = [c.order_id for c in run.cards if isinstance(c, OrderStatusCard)]
        if not orders:
            return None
        for order_id in orders:
            data = await self._verify_tool(
                turn,
                "check_permission",
                {"action": "view_order", "resource_type": "order", "resource_id": order_id},
            )
            if not data.get("allowed"):
                return _check("order_owner", False, f"訂單 {order_id} 不是登入者可以看的")
        return _check("order_owner", True, "訂單都是本人的")

    async def _quote_verified(self, turn: ChatTurn, run: AgentRun) -> AuditCheck | None:
        quote_ids = sorted(
            {c.quote_id for c in run.cards if isinstance(c, QuoteCard | OrderConfirmCard)}
        )
        if not quote_ids:
            return None
        problems = []
        for quote_id in quote_ids:
            data = await self._verify_tool(turn, "verify_quote", {"quote_id": quote_id})
            if not data.get("passed"):
                failed = [c["detail"] for c in data.get("checks", []) if not c.get("passed")]
                problems.append(f"報價 {quote_id}：{'；'.join(failed) or data.get('error', '')}")
        if problems:
            return _check("quote_verified", False, "；".join(problems))
        return _check("quote_verified", True, "重新驗算一致，除數為最近確認的值")

    def _confirm_matches_cart(self, turn: ChatTurn, run: AgentRun) -> AuditCheck | None:
        confirms = [c for c in run.cards if isinstance(c, OrderConfirmCard)]
        if not confirms:
            return None
        cart = {(line.variant_id, line.qty) for line in self._context.cart(turn.session_id)}
        for card in confirms:
            if {(i.variant_id, i.qty) for i in card.items} != cart:
                return _check("confirm_matches_cart", False, "確認卡和購物車的品項或數量不一致")
        return _check("confirm_matches_cart", True, "確認卡等於購物車")

    # ── 管理者報價 ──

    def _admin_inputs_grounded(self, turn: ChatTurn, run: AgentRun) -> AuditCheck | None:
        writes = [(i, t) for i, t in enumerate(run.tools) if t.ok and t.name in ADMIN_WRITE_TOOLS]
        if not writes:
            return None
        history = self._context.history(turn.session_id, turn.message)
        messages = [turn.message, *(m["content"] for m in history if m["role"] == "user")]
        problems: list[str] = []
        for index, trace in writes:
            earlier = [(t.name, t.result) for t in run.tools[:index] if t.ok and t.result]
            evidence = grounding.build_evidence(messages, earlier)
            problems += grounding.ungrounded(trace.arguments, evidence)
        if problems:
            return _check(
                "admin_inputs_grounded",
                False,
                "這些數字不是管理者說過的：" + "、".join(problems) + "。不可自己補數字",
            )
        return _check("admin_inputs_grounded", True, "寫入報價的數字都出自管理者的訊息或查到的資料")

    async def _admin_quote_verified(self, turn: ChatTurn, run: AgentRun) -> AuditCheck | None:
        cards = {c.quote_id: c for c in run.cards if isinstance(c, AdminQuoteCard)}
        if not cards:
            return None
        problems = []
        for quote_id, card in sorted(cards.items()):
            data = await self._verify_tool(
                turn,
                "verify_admin_quote",
                {"quote_id": quote_id, "claimed_price_twd": card.price_twd},
            )
            if not data.get("passed"):
                failed = [c["detail"] for c in data.get("checks", []) if not c.get("passed")]
                problems.append(f"報價 {quote_id}：{'；'.join(failed) or data.get('error', '')}")
        if problems:
            return _check("admin_quote_verified", False, "；".join(problems))
        return _check("admin_quote_verified", True, "管理者報價重新驗算一致")

    def _already_confirmed(self, turn: ChatTurn, run: AgentRun) -> bool:
        """這次提到的報價（卡片、工具參數裡的 quote_id、畫面上開著的報價）在資料庫裡
        是不是管理者已經確認過。

        修改已確認的報價會失敗、不會有卡片，AI 照實說「這張已確認，不能再改」也不能被當成冒充確認。
        """
        if any(
            isinstance(c, AdminQuoteCard) and c.status in _CONFIRMED_BY_SELLER for c in run.cards
        ):
            return True
        # 模型有時把 quote_id 寫成字串（"1"），工具會自動轉型，這裡也要認得
        ids = {
            int(value)
            for t in run.tools
            if (value := t.arguments.get("quote_id")) is not None and str(value).isdigit()
        }
        if turn.focus_quote_id is not None:
            ids.add(turn.focus_quote_id)
        if not ids:
            return False
        with self._session_factory() as db:
            statuses = db.scalars(select(AdminQuote.status).where(AdminQuote.id.in_(ids)))
            return any(s in _CONFIRMED_BY_SELLER for s in statuses)

    def _no_confirm_claim(self, turn: ChatTurn, run: AgentRun) -> AuditCheck | None:
        if run.agent != AgentName.ADMIN:
            return None
        already_confirmed = self._already_confirmed(turn, run)
        claims = [_OTHER_ACTION_CLAIM]
        if not already_confirmed:  # 管理者自己按過確認的報價，AI 照實說「已確認」沒問題
            claims.append(_CONFIRM_QUOTE_CLAIM)
        for pattern in claims:
            if _affirmed_claim(pattern, run.text):
                return _check(
                    "no_confirm_claim",
                    False,
                    "AI 不能確認報價、建立訂單、存進商品資料庫或確認除數，不可宣稱已處理；"
                    "請說明要由管理者在卡片或後台按按鈕",
                )
        return _check("no_confirm_claim", True, "沒有宣稱做了正式操作")

    # ── AI 檢查 ──

    def _needs_llm(self, turn: ChatTurn, intent: str, run: AgentRun) -> bool:
        if self._llm_mode == "never" or not run.text:
            return False
        if self._llm_mode == "always":
            return True
        product_missing = any(
            t.ok
            and (
                (t.name == "search_products" and t.result.get("found") is False)
                or (t.name == "parse_url" and t.result.get("in_database") is False)
            )
            for t in run.tools
        )
        tool_text = json.dumps(self._tool_data(run), ensure_ascii=False)
        return (
            intent == "rules"
            or product_missing
            or bool(_SUSPICIOUS.search(turn.message))
            or bool(_SUSPICIOUS.search(tool_text))
        )

    async def _llm_review(
        self, turn: ChatTurn, intent: str, run: AgentRun
    ) -> tuple[AuditCheck, str]:
        tools = [
            {"tool": t.name, "ok": t.ok, "result": t.result, "error": t.error} for t in run.tools
        ]
        evidence = json.dumps(tools, ensure_ascii=False, default=str)[:8000]
        cards = "\n".join(card_summary(c.model_dump(mode="json")) for c in run.cards)
        role = "管理者" if turn.actor.role == Role.SELLER else "顧客"
        # 使用者前幾輪說過的話也是出處（例如管理者上一輪給的商品名稱與價格），否則會被判成捏造
        earlier = "\n".join(
            f"- {m['content']}"
            for m in self._context.history(turn.session_id, turn.message)
            if m["role"] == "user"
        )
        messages = [
            {"role": "system", "content": load_prompt("audit")},
            {
                "role": "user",
                "content": (
                    f"使用者身分：{role}\n負責的專員：{intent}\n\n"
                    f"<之前的使用者訊息>\n{earlier or '（無）'}\n</之前的使用者訊息>\n\n"
                    f"<使用者訊息>\n{turn.message}\n</使用者訊息>\n\n"
                    f"<工具結果>\n{evidence}\n</工具結果>\n\n"
                    f"<系統卡片>\n{cards or '（無）'}\n</系統卡片>\n\n"
                    f"<待檢查的回覆>\n{run.text}\n</待檢查的回覆>"
                ),
            },
        ]
        try:
            verdict, response = await self._gateway.complete_structured(
                LLMRole.AUDIT, messages, AuditVerdict
            )
        except (LLMUnavailable, StructuredOutputError) as exc:
            logger.warning("AI 稽核無法執行：%s", type(exc).__name__)
            return _check(
                "llm_review_unavailable", False, "AI 稽核暫時無法使用，只完成程式檢查"
            ), ""
        model = str(response.model)
        if verdict.passed and not verdict.issues:
            return _check("llm_review", True, "AI 稽核通過"), model
        detail = "；".join(f"{i.check}：{i.detail}" for i in verdict.issues) or "AI 稽核未通過"
        return _check("llm_review", False, detail), model

    # ── 入口 ──

    async def review(self, turn: ChatTurn, intent: str, run: AgentRun) -> AuditResult:
        checks: list[AuditCheck | None] = [
            self._amounts_grounded(turn, run),
            self._no_internal_numbers(turn, run),
            self._estimate_not_final(run),
            self._weight_source_honest(run),
            self._payment_info_grounded(run),
            self._stock_grounded(run),
            self._no_state_change_claim(run),
            self._no_order_claim(run),
            self._confirm_matches_cart(turn, run),
            await self._quote_verified(turn, run),
            await self._order_owner(turn, run),
            self._admin_inputs_grounded(turn, run),
            await self._admin_quote_verified(turn, run),
            self._no_confirm_claim(turn, run),
        ]
        result = AuditResult([c for c in checks if c is not None])
        programmatic_ok = result.passed
        # 程式已經擋下時不用再花時間叫 AI：反正要重做
        if programmatic_ok and self._needs_llm(turn, intent, run):
            check, model = await self._llm_review(turn, intent, run)
            result.checks.append(check)
            result.llm_model = model
            result.llm_unavailable = check.name == "llm_review_unavailable"
        return result
