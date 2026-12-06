"""管理者報價的數字出處檢查：AI 填進寫入工具的數字，必須是管理者說過的（C2）。

管理者說「韓幣 39,000、0.8 公斤、毛利 18%」，LLM 只負責把這些數字填進
admin_quote_create／admin_quote_update 的參數；不能自己補一個價格、重量或除數。

兩個地方用到：
1. SpecialistRunner 呼叫工具前（擋在寫入之前，草稿不會被寫進編造的數字）
2. Audit Agent 的 admin_inputs_grounded（事後再檢查一次）

出處：管理者這一輪與前幾輪的訊息、這一輪寫入之前讀到的工具結果（商品資料、現有報價）。
單位換算只認明確的寫法：「0.8kg／0.8 公斤」→ 800 g、「3.9萬」→ 39000、「15%」→ 0.15。
額外成本（境內運費、包裝、其他成本）填 0 只在管理者「同一個子句」裡同時提到那一項費用和
「沒有／無／免／不用」時才算有出處：「包裝和其他成本都沒有」只放行包裝與其他成本，境內運費
沒說就不能被當成 0（docs/07-admin-quotation-plan.md 第 3.2 節「未確認不等於 0」）。
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

# 要檢查出處的參數；qty（件數）、item_id、variant_id 不檢查（看得到、而且不是金額）
CHECKED_KEYS = frozenset(
    {
        "price_krw",
        "weight_g",
        "margin",
        "divisor_value",
        "freight_rate",
        "domestic_shipping_krw",
        "packaging_twd",
        "other_cost_twd",
        "unit_price_twd",
    }
)

# 這些工具的結果可以當出處（讀取類）；寫入工具的結果不算，避免「先寫入編造的數字再讀回來」
READ_TOOLS = frozenset(
    {
        "search_products",
        "get_variants",
        "check_variant",
        "parse_url",  # 已建檔商品的規格（價格、重量來自資料庫，不是網頁）
        "get_divisor",
        "get_divisor_history",
        "admin_quote_get",
    }
)

# 額外成本：管理者在同一個子句說了這項費用的名稱和「沒有」，填 0 才有出處
ZERO_OK_WORDS = {
    "domestic_shipping_krw": re.compile(r"境內|國內運|韓國運費|韓國國內|免運|運費"),
    "packaging_twd": re.compile(r"包裝"),
    "other_cost_twd": re.compile(r"其他|其它|雜支"),
}
ZERO_OK_KEYS = frozenset(ZERO_OK_WORDS)
_NONE_WORDS = re.compile(r"沒有|沒|無|免|不用|不需|不必|不收|零|none", re.IGNORECASE)
# 子句：用標點或換行切開，「包裝沒有，境內運費 3000」不會讓境內運費也變成「沒有」
_CLAUSE = re.compile(r"[。，,；;！!？?\n]+")
_INTL_FREIGHT = re.compile(r"國際運費|國際")

_NUMBER = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(萬|万|千|kg|公斤|%|％)?", re.IGNORECASE)


def _only_intl_freight(clause: str) -> bool:
    """子句裡的「運費」都是「國際運費」（沒有另外提境內、國內、免運）。"""
    rest = _INTL_FREIGHT.sub("", clause)
    return bool(_INTL_FREIGHT.search(clause)) and not ZERO_OK_WORDS["domestic_shipping_krw"].search(
        rest
    )


def _decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None


@dataclass
class Evidence:
    """可以當出處的數字。plain：原本的數字；scaled：依單位換算後的數字。"""

    plain: set[Decimal]
    kg: set[Decimal]  # 寫成公斤的數字（× 1000 才是公克）
    percent: set[Decimal]  # 寫成百分比的數字（÷ 100 才是毛利率）
    said_none: set[str] = field(default_factory=set)  # 管理者說過「沒有」的額外成本參數

    @classmethod
    def empty(cls) -> "Evidence":
        return cls(set(), set(), set(), set())

    def add_message(self, text: str) -> None:
        """管理者說的話：除了數字，也記下哪幾項額外成本說了「沒有」。"""
        for clause in _CLAUSE.split(text or ""):
            if not _NONE_WORDS.search(clause):
                continue
            for key, words in ZERO_OK_WORDS.items():
                if not words.search(clause):
                    continue
                # 「國際運費沒有變」不是在說境內運費；子句只提國際運費時不算
                if key == "domestic_shipping_krw" and _only_intl_freight(clause):
                    continue
                self.said_none.add(key)
        self.add_text(text)

    def add_text(self, text: str) -> None:
        for raw, unit in _NUMBER.findall(text or ""):
            value = _decimal(raw)
            if value is None:
                continue
            unit = (unit or "").lower()
            if unit in {"萬", "万"}:
                self.plain.add(value * 10_000)
            elif unit == "千":
                self.plain.add(value * 1_000)
            elif unit in {"kg", "公斤"}:
                self.kg.add(value)
            elif unit in {"%", "％"}:
                self.percent.add(value)
            self.plain.add(value)

    def add_data(self, value: Any) -> None:
        if isinstance(value, bool) or value is None:
            return
        if isinstance(value, int | float | Decimal):
            self.plain.add(Decimal(str(value)))
        elif isinstance(value, str):
            self.add_text(value)
        elif isinstance(value, Mapping):
            for v in value.values():
                self.add_data(v)
        elif isinstance(value, list | tuple):
            for v in value:
                self.add_data(v)

    def supports(self, key: str, value: Any) -> bool:
        number = _decimal(str(value))
        if number is None:
            return False
        if number == 0 and key in ZERO_OK_KEYS:
            return key in self.said_none or number in self.plain
        if number in self.plain:
            return True
        if key == "weight_g":
            return number / 1000 in self.kg or number / 1000 in self.plain
        if key == "margin":
            return number * 100 in self.percent or number * 100 in self.plain
        return False


def checked_numbers(arguments: Any, key: str = "") -> Iterable[tuple[str, Any]]:
    """把參數（可能是巢狀的 items、final_prices）裡要檢查的 (參數名, 數字) 找出來。"""
    if isinstance(arguments, Mapping):
        for k, v in arguments.items():
            yield from checked_numbers(v, str(k))
    elif isinstance(arguments, list | tuple):
        for v in arguments:
            yield from checked_numbers(v, key)
    elif key in CHECKED_KEYS and arguments is not None and not isinstance(arguments, bool):
        yield key, arguments


def ungrounded(arguments: Mapping[str, Any], evidence: Evidence) -> list[str]:
    """回傳沒有出處的參數說明（例如「price_krw=39000」）；空的代表都有出處。"""
    out = []
    for key, value in checked_numbers(arguments):
        if not evidence.supports(key, value):
            out.append(f"{key}={value}")
    return out


def build_evidence(
    messages: Iterable[str], tool_results: Iterable[tuple[str, Mapping[str, Any]]]
) -> Evidence:
    """messages：管理者說過的話；tool_results：(工具名, 結果)，只採用讀取類工具。"""
    evidence = Evidence.empty()
    for message in messages:
        evidence.add_message(message)
    for name, result in tool_results:
        if name in READ_TOOLS:
            evidence.add_data(result)
    return evidence
